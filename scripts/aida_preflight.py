#!/usr/bin/env python3
"""Operator PC preflight diagnostic for AIDA hardware bring-up and the 2027-01-18 tabletop demo.

Runs read-only checks and reports each as PASS / WARN / FAIL with a next-step hint:

- python: Python version and required runtime imports (websockets, pyserial).
- repo_sync_body_control_constants / repo_validate_electrical_design: repository integrity.
- serial_port: --serial-port validation or discovery of candidate USB serial ports.
- body_udp_status: one read-only STATUS query when --transport udp is selected.
- server_health / server_token / server_session: HTTP checks when --server-url is given.
- websocket: handshake smoke check (connect + auth + clean close) when --ws-url is given.

The serial check never sends serial commands. UDP mode sends one read-only STATUS query. Secret values are never printed.
Exit codes: 0 = no FAIL, 1 = one or more FAIL, 2 = CLI usage error.
"""

from __future__ import annotations

import argparse
import asyncio
import glob
import importlib
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TOKEN_ENV = "AIDA_API_TOKEN"
MIN_PYTHON = (3, 10)
REQUIRED_IMPORTS = ("fastapi", "pydantic", "httpx")
LIVE_IMPORTS = (("websockets", "websockets"), ("serial", "pyserial"))
SERIAL_GLOB_PATTERNS = ("/dev/ttyACM*", "/dev/ttyUSB*", "/dev/cu.usb*", "/dev/tty.usb*")
REPO_CHECK_TIMEOUT_S = 120.0


@dataclass
class CheckResult:
    name: str
    status: str  # PASS / WARN / FAIL
    detail: str
    hint: str = ""


class Redactor:
    """Replace secret values in any text before it is printed."""

    def __init__(self) -> None:
        self._secrets: list[str] = []

    def add(self, value: str | None) -> None:
        if value and value not in self._secrets:
            self._secrets.append(value)

    def __call__(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, "***")
        return text


def inside_repo(root: Path = REPO_ROOT) -> bool:
    return (root / "scripts" / "sync_body_control_constants.py").is_file() and (
        root / "scripts" / "validate_electrical_design.py"
    ).is_file()


def check_python(mode: str, importer: Callable[[str], object] = importlib.import_module) -> list[CheckResult]:
    results: list[CheckResult] = []
    version = ".".join(str(part) for part in sys.version_info[:3])
    if sys.version_info[:2] >= MIN_PYTHON:
        results.append(CheckResult("python_version", "PASS", f"Python {version}"))
    else:
        results.append(
            CheckResult(
                "python_version",
                "FAIL",
                f"Python {version} is older than {MIN_PYTHON[0]}.{MIN_PYTHON[1]}",
                "Python 3.10 以上の interpreter（例 /workspace/aida-venvs/pr76/bin/python）を使ってください。",
            )
        )
    missing_required: list[str] = []
    for module in REQUIRED_IMPORTS:
        try:
            importer(module)
        except Exception:  # noqa: BLE001 - any import failure counts as missing
            missing_required.append(module)
    if missing_required:
        results.append(
            CheckResult(
                "python_imports",
                "FAIL",
                "missing required modules: " + ", ".join(missing_required),
                "pip install -e . で server 依存を入れてください。",
            )
        )
    else:
        results.append(CheckResult("python_imports", "PASS", "required modules import: " + ", ".join(REQUIRED_IMPORTS)))

    missing_live: list[str] = []
    present_live: list[str] = []
    for module, package in LIVE_IMPORTS:
        try:
            importer(module)
            present_live.append(package)
        except Exception:  # noqa: BLE001
            missing_live.append(package)
    if not missing_live:
        results.append(CheckResult("live_dependencies", "PASS", "live modules import: " + ", ".join(present_live)))
    else:
        status = "FAIL" if mode == "live" else "WARN"
        results.append(
            CheckResult(
                "live_dependencies",
                status,
                "missing live-hardware modules: " + ", ".join(missing_live),
                "pip install '.[dev]' で websockets / pyserial を入れてください（mock では任意）。",
            )
        )
    return results


def run_repo_script(script: str, extra_args: Sequence[str], root: Path = REPO_ROOT) -> tuple[int, str]:
    try:
        completed = subprocess.run(
            [sys.executable, str(root / "scripts" / script), *extra_args],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=REPO_CHECK_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return 1, f"{script} could not run: {type(error).__name__}"
    output = (completed.stdout + completed.stderr).strip().splitlines()
    return completed.returncode, output[-1] if output else ""


def check_repo(skip: bool, root: Path = REPO_ROOT) -> list[CheckResult]:
    specs = (
        ("repo_sync_body_control_constants", "sync_body_control_constants.py", ("--check",)),
        ("repo_validate_electrical_design", "validate_electrical_design.py", ()),
    )
    if skip:
        return [CheckResult(name, "PASS", "skipped by --skip-repo-checks") for name, _, _ in specs]
    if not inside_repo(root):
        return [
            CheckResult(name, "WARN", "repository scripts not found; check skipped", "--skip-repo-checks で明示的に省略できます。")
            for name, _, _ in specs
        ]
    results = []
    for name, script, extra in specs:
        code, last_line = run_repo_script(script, extra, root)
        if code == 0:
            results.append(CheckResult(name, "PASS", last_line or f"{script} exit 0"))
        else:
            results.append(
                CheckResult(
                    name,
                    "FAIL",
                    f"{script} exit {code}: {last_line}",
                    f"python scripts/{script} {' '.join(extra)} を単体で実行し、差分や設計不整合を直してください。".replace("  ", " "),
                )
            )
    return results


def discover_serial_ports() -> list[str]:
    try:
        from serial.tools import list_ports

        ports = sorted(
            port.device
            for port in list_ports.comports()
            # Ignore legacy motherboard UARTs such as /dev/ttyS0; keep USB adapters only.
            if port.vid is not None or any(tag in port.device for tag in ("ttyACM", "ttyUSB", "usb"))
        )
        if ports:
            return ports
    except Exception:  # noqa: BLE001 - pyserial optional; fall back to glob
        pass
    found: set[str] = set()
    for pattern in SERIAL_GLOB_PATTERNS:
        found.update(glob.glob(pattern))
    return sorted(found)


def open_serial_readonly(port: str) -> None:
    import serial

    handle = serial.Serial(port, 115200, timeout=0)
    handle.close()


def check_serial(mode: str, serial_port: str | None) -> CheckResult:
    live = mode == "live"
    if serial_port:
        if not os.path.exists(serial_port):
            return CheckResult(
                "serial_port",
                "FAIL" if live else "WARN",
                f"{serial_port} does not exist",
                "USB ケーブルと本体電源を確認し、ls /dev/ttyACM* /dev/ttyUSB* で候補を確認してください。",
            )
        try:
            open_serial_readonly(serial_port)
        except ImportError:
            return CheckResult(
                "serial_port",
                "FAIL" if live else "WARN",
                f"{serial_port} exists but pyserial is not installed",
                "pip install pyserial を入れてから再実行してください。",
            )
        except Exception as error:  # noqa: BLE001 - pyserial raises several OS-level errors
            return CheckResult(
                "serial_port",
                "FAIL" if live else "WARN",
                f"{serial_port} exists but could not be opened: {type(error).__name__}",
                "他の serial monitor がポートを掴んでいないか、dialout 権限があるか確認してください。",
            )
        return CheckResult("serial_port", "PASS", f"{serial_port} opened and closed (no command sent)")

    candidates = discover_serial_ports()
    if candidates:
        return CheckResult(
            "serial_port",
            "PASS" if not live else "WARN",
            "candidate USB serial ports: " + ", ".join(candidates),
            "" if not live else "--serial-port <候補> を指定して開けることを確認してください。",
        )
    if live:
        return CheckResult(
            "serial_port",
            "FAIL",
            "no USB serial port found",
            "本体 ESP32-S3 を USB で接続し、ケーブル（充電専用でないもの）を確認してください。",
        )
    return CheckResult("serial_port", "PASS", "mock mode: no serial port required (none detected)")


def check_udp_body(mode: str, host: str, port: int, timeout_s: float, redactor: Redactor) -> CheckResult:
    """Send one live STATUS query over the Sprint 14 UDP control bridge."""
    failure_status = "FAIL" if mode == "live" else "WARN"
    try:
        try:
            from scripts.body_serial_bridge import parse_body_status
            from scripts.body_udp_transport import DEFAULT_TOKEN_ENV, UdpBodyTransport
        except ImportError:
            from body_serial_bridge import parse_body_status
            from body_udp_transport import DEFAULT_TOKEN_ENV, UdpBodyTransport
    except ImportError as error:
        return CheckResult("body_udp_status", failure_status, f"UDP transport module unavailable: {type(error).__name__}")

    token = os.environ.get(DEFAULT_TOKEN_ENV, "").strip()
    redactor.add(token)
    try:
        with UdpBodyTransport(host, port, token=token, keepalive_interval_s=None) as transport:
            reply = transport.request("STATUS", timeout_s=min(timeout_s, 1.0), retries=1, idempotent=True)
    except (ValueError, OSError, RuntimeError, TimeoutError) as error:
        return CheckResult(
            "body_udp_status",
            failure_status,
            f"STATUS over UDP failed at {host}:{port}: {type(error).__name__}",
            "本体の Wi-Fi 制御 firmware、IP アドレス、UDP 47030 番ポート、token を確認してください。",
        )
    lines = list(reply.lines)
    status = next((parse_body_status(line) for line in lines if parse_body_status(line) is not None), None)
    if status is None:
        detail = lines[0] if lines else "empty reply"
        return CheckResult(
            "body_udp_status",
            failure_status,
            f"STATUS reply was not production telemetry: {detail}",
            "token が一致し、firmware が Sprint 14 の制御ブリッジか確認してください。",
        )
    problems = []
    if status.tof_enabled is not False:
        problems.append(f"tof_en={status.tof_enabled}")
    if status.servo_ready is not True:
        problems.append(f"servo_ready={status.servo_ready}")
    if status.bound_latched is not False:
        problems.append(f"bound={status.bound_latched}")
    if problems:
        return CheckResult(
            "body_udp_status",
            "FAIL",
            "production status mismatch: " + ", ".join(problems),
            "no-ToF production firmwareを書き込み、servo 初期化と RESET 手順を確認してください。",
        )
    return CheckResult("body_udp_status", "PASS", f"UDP STATUS ok at {host}:{port} (tof_en=0 servo_ready=1 bound=0)")


def normalize_http_base(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme in {"ws", "wss"}:
        scheme = "https" if parts.scheme == "wss" else "http"
    elif parts.scheme in {"http", "https"}:
        scheme = parts.scheme
    else:
        raise ValueError("URL must start with http://, https://, ws:// or wss://")
    if not parts.netloc:
        raise ValueError("URL must include a host")
    if parts.username or parts.password:
        raise ValueError("URL must not contain credentials; use the token environment variable")
    return urlunsplit((scheme, parts.netloc, parts.path.rstrip("/"), "", ""))


def http_get(url: str, token: str | None, timeout_s: float) -> tuple[int | None, bytes, str]:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            return response.status, response.read(), ""
    except urllib.error.HTTPError as error:
        return error.code, b"", ""
    except (urllib.error.URLError, OSError, ValueError) as error:
        reason = getattr(error, "reason", error)
        return None, b"", type(reason).__name__ if not isinstance(reason, str) else type(error).__name__


def check_server(
    server_url: str, session_id: str | None, token_env: str, timeout_s: float, redactor: Redactor
) -> list[CheckResult]:
    results: list[CheckResult] = []
    base = normalize_http_base(server_url)
    status, body, error = http_get(f"{base}/health", None, timeout_s)
    if status == 200:
        try:
            payload = json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            payload = None
        if isinstance(payload, dict) and payload.get("status") == "ok":
            results.append(
                CheckResult(
                    "server_health",
                    "PASS",
                    f"GET /health ok (version={payload.get('version')}, llm_configured={payload.get('llm_configured')})",
                )
            )
        else:
            results.append(
                CheckResult("server_health", "FAIL", "GET /health returned 200 without status ok", "URL が AIDA サーバーか確認してください。")
            )
    elif status is None:
        results.append(
            CheckResult(
                "server_health",
                "FAIL",
                f"GET /health failed: {error}",
                "サーバー起動（uvicorn aida_server.api:app）と --server-url の host/port を確認してください。",
            )
        )
    else:
        results.append(
            CheckResult("server_health", "FAIL", f"GET /health returned HTTP {status}", "サーバーのログを確認してください。")
        )

    token = os.environ.get(token_env, "").strip()
    redactor.add(token)
    if token:
        results.append(CheckResult("server_token", "PASS", f"operator token present in environment variable {token_env}"))
    else:
        results.append(
            CheckResult(
                "server_token",
                "FAIL",
                f"environment variable {token_env} is not set",
                f"export {token_env}=<operator token> を同じシェルで実行してください（値は表示されません）。",
            )
        )

    if session_id:
        if not token:
            results.append(CheckResult("server_session", "FAIL", "session check skipped: no operator token"))
        else:
            status, _, error = http_get(f"{base}/v1/sessions/{session_id}", token, timeout_s)
            if status == 200:
                results.append(CheckResult("server_session", "PASS", f"GET /v1/sessions/{session_id} ok (authenticated)"))
            elif status in {401, 403}:
                results.append(
                    CheckResult(
                        "server_session",
                        "FAIL",
                        f"GET /v1/sessions/{session_id} returned HTTP {status} (auth rejected)",
                        f"{token_env} の値がサーバーの operator token と一致するか確認してください。",
                    )
                )
            elif status == 404:
                results.append(
                    CheckResult(
                        "server_session",
                        "WARN",
                        f"session {session_id} not found (HTTP 404); token accepted",
                        "--session-id を外すと実行時に POST /v1/sessions で新規作成されます。",
                    )
                )
            elif status is None:
                results.append(CheckResult("server_session", "FAIL", f"session request failed: {error}"))
            else:
                results.append(CheckResult("server_session", "FAIL", f"session request returned HTTP {status}"))
    elif token and results[0].status == "PASS":
        status, _, error = http_get(f"{base}/v1/metrics/latency", token, timeout_s)
        if status == 200:
            results.append(CheckResult("server_auth", "PASS", "GET /v1/metrics/latency ok (operator token accepted)"))
        elif status in {401, 403}:
            results.append(
                CheckResult(
                    "server_auth",
                    "FAIL",
                    f"GET /v1/metrics/latency returned HTTP {status} (auth rejected)",
                    f"{token_env} の値がサーバーの operator token と一致するか確認してください。",
                )
            )
        elif status is None:
            results.append(CheckResult("server_auth", "FAIL", f"auth probe failed: {error}"))
        else:
            results.append(CheckResult("server_auth", "WARN", f"auth probe returned HTTP {status}"))
    return results


def build_ws_uri(ws_url: str, session_id: str | None) -> str:
    parts = urlsplit(ws_url)
    if parts.scheme not in {"ws", "wss"} or not parts.netloc:
        raise ValueError("--ws-url must start with ws:// or wss:// and include a host")
    if parts.username or parts.password:
        raise ValueError("--ws-url must not contain credentials; use the token environment variable")
    path = parts.path.rstrip("/")
    if "/v1/ws/" in path + "/":
        return urlunsplit((parts.scheme, parts.netloc, path, "", ""))
    if not session_id:
        raise ValueError("--ws-url without /v1/ws/<session_id> requires --session-id")
    return urlunsplit((parts.scheme, parts.netloc, f"{path}/v1/ws/{session_id}", "", ""))


async def _ws_handshake(uri: str, token: str, timeout_s: float) -> tuple[str, str]:
    from websockets.asyncio.client import connect
    from websockets.exceptions import ConnectionClosed, InvalidStatus

    try:
        websocket = await connect(
            uri,
            additional_headers={"Authorization": f"Bearer {token}"},
            open_timeout=timeout_s,
            proxy=None,
        )
    except InvalidStatus as error:
        return "rejected", f"HTTP {error.response.status_code}"
    except (asyncio.TimeoutError, TimeoutError, OSError) as error:
        return "unreachable", type(error).__name__
    except ConnectionClosed as error:
        code = getattr(getattr(error, "rcvd", None), "code", None)
        return "closed", str(code)
    try:
        # The server may accept and then close with 4401/4404; wait briefly for that close.
        try:
            await asyncio.wait_for(websocket.recv(), timeout=min(1.0, timeout_s))
        except (asyncio.TimeoutError, TimeoutError):
            pass
        except ConnectionClosed as error:
            code = getattr(getattr(error, "rcvd", None), "code", None)
            return "closed", str(code)
        await websocket.close()
        return "ok", ""
    finally:
        try:
            await websocket.close()
        except Exception:  # noqa: BLE001
            pass


def check_websocket(ws_url: str, session_id: str | None, token_env: str, timeout_s: float, redactor: Redactor) -> CheckResult:
    uri = build_ws_uri(ws_url, session_id)
    safe_uri = redactor(uri)
    token = os.environ.get(token_env, "").strip()
    redactor.add(token)
    if not token:
        return CheckResult(
            "websocket",
            "FAIL",
            f"environment variable {token_env} is not set",
            f"export {token_env}=<operator token> を実行してください。",
        )
    try:
        importlib.import_module("websockets")
    except ImportError:
        return CheckResult("websocket", "FAIL", "websockets is not installed", "pip install '.[dev]' を実行してください。")
    try:
        outcome, info = asyncio.run(_ws_handshake(uri, token, timeout_s))
    except Exception as error:  # noqa: BLE001
        outcome, info = "unreachable", type(error).__name__
    if outcome == "ok":
        return CheckResult("websocket", "PASS", f"handshake accepted and closed cleanly: {safe_uri}")
    if outcome == "closed":
        if info == "4401":
            return CheckResult("websocket", "FAIL", "server closed with 4401 (auth rejected)", f"{token_env} を確認してください。")
        if info == "4404":
            return CheckResult("websocket", "FAIL", "server closed with 4404 (unknown session)", "--session-id を確認してください。")
        if info == "4403":
            return CheckResult("websocket", "FAIL", "server closed with 4403 (forbidden)", "operator token を使ってください。")
        return CheckResult("websocket", "FAIL", f"server closed the connection (code {info})")
    if outcome == "rejected":
        status = "FAIL"
        hint = "token と session を確認してください。" if info in {"HTTP 401", "HTTP 403", "HTTP 404"} else ""
        return CheckResult("websocket", status, f"handshake rejected with {info}", hint)
    return CheckResult(
        "websocket",
        "FAIL",
        f"could not connect to {safe_uri}: {info}",
        "サーバー起動と --ws-url の host/port を確認してください。",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mode", choices=("mock", "live"), default="mock")
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    parser.add_argument("--skip-repo-checks", action="store_true", help="skip repository integrity checks")
    parser.add_argument("--transport", choices=("serial", "udp"), default="serial", help="body control transport")
    parser.add_argument("--serial-port", help="serial port to validate, such as /dev/ttyACM0")
    parser.add_argument("--body-host", default="127.0.0.1", help="body host for --transport udp")
    parser.add_argument("--body-port", type=int, default=47030, help="body UDP control port")
    parser.add_argument("--server-url", help="HTTP base URL of the decision server, such as http://127.0.0.1:8000")
    parser.add_argument("--ws-url", help="ws://host:port or ws://host:port/v1/ws/<session_id>")
    parser.add_argument("--session-id", help="existing session id for server session and WebSocket checks")
    parser.add_argument("--token-env", default=DEFAULT_TOKEN_ENV, help="environment variable holding the operator token")
    parser.add_argument("--timeout", type=float, default=5.0, help="network timeout in seconds")
    return parser


def run_checks(args: argparse.Namespace, redactor: Redactor) -> list[CheckResult]:
    results = check_python(args.mode)
    results.extend(check_repo(args.skip_repo_checks))
    if args.transport == "udp":
        results.append(check_udp_body(args.mode, args.body_host, args.body_port, args.timeout, redactor))
    else:
        results.append(check_serial(args.mode, args.serial_port))
    if args.server_url:
        results.extend(check_server(args.server_url, args.session_id, args.token_env, args.timeout, redactor))
    if args.ws_url:
        results.append(check_websocket(args.ws_url, args.session_id, args.token_env, args.timeout, redactor))
    return results


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    redactor = Redactor()
    redactor.add(os.environ.get(args.token_env, "").strip())
    try:
        if args.server_url:
            normalize_http_base(args.server_url)
        if args.ws_url:
            build_ws_uri(args.ws_url, args.session_id)
    except ValueError as error:
        print(redactor(f"usage error: {error}"), file=sys.stderr)
        return 2

    results = run_checks(args, redactor)
    exit_code = 1 if any(result.status == "FAIL" for result in results) else 0
    if args.json:
        payload = {
            "mode": args.mode,
            "checks": [asdict(result) for result in results],
            "summary": {status: sum(1 for r in results if r.status == status) for status in ("PASS", "WARN", "FAIL")},
            "exit_code": exit_code,
        }
        print(redactor(json.dumps(payload, ensure_ascii=False, indent=2)))
    else:
        print(f"AIDA preflight (mode={args.mode})")
        for result in results:
            line = f"[{result.status}] {result.name}: {result.detail}"
            if result.hint and result.status != "PASS":
                line += f" -> {result.hint}"
            print(redactor(line))
        counts = {status: sum(1 for r in results if r.status == status) for status in ("PASS", "WARN", "FAIL")}
        verdict = "FAIL" if exit_code else ("WARN" if counts["WARN"] else "PASS")
        print(f"result: {verdict} (PASS={counts['PASS']} WARN={counts['WARN']} FAIL={counts['FAIL']}) exit={exit_code}")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
