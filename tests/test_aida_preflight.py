"""Offline tests for scripts/aida_preflight.py (Sprint 6)."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import aida_preflight as preflight  # noqa: E402

SCRIPT = ROOT / "scripts" / "aida_preflight.py"
PYTHON = sys.executable
TOKEN = "preflight-test-secret-token-4f9c"
TOKEN_ENV = "AIDA_PREFLIGHT_TEST_TOKEN"


def run_cli(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    child_env = dict(os.environ)
    child_env.pop("AIDA_API_TOKEN", None)
    child_env.pop(TOKEN_ENV, None)
    if env:
        child_env.update(env)
    return subprocess.run(
        [PYTHON, str(SCRIPT), *args], cwd=ROOT, capture_output=True, text=True, env=child_env, timeout=180, check=False
    )


def assert_no_token(*texts: str) -> None:
    for text in texts:
        assert TOKEN not in text


# ---------------------------------------------------------------- mock HTTP server


class _Handler(BaseHTTPRequestHandler):
    sessions = {"demo-session"}
    expected_token = TOKEN

    def log_message(self, *_args: Any) -> None:
        return

    def _send(self, status: int, payload: dict[str, Any] | None = None) -> None:
        body = json.dumps(payload or {}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._send(200, {"status": "ok", "version": "test", "llm_configured": False, "latency_target_ms": 2000})
            return
        if self.headers.get("Authorization") != f"Bearer {self.expected_token}":
            self._send(401, {"detail": "missing or invalid bearer token"})
            return
        if self.path == "/v1/metrics/latency":
            self._send(200, {"count": 0})
            return
        if self.path.startswith("/v1/sessions/"):
            session_id = self.path.rsplit("/", 1)[-1]
            if session_id in self.sessions:
                self._send(200, {"session_id": session_id})
            else:
                self._send(404, {"detail": "session not found"})
            return
        self._send(404)


@contextmanager
def mock_http_server() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def closed_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


# ---------------------------------------------------------------- basic CLI


def test_mock_mode_all_pass_with_real_repo_checks() -> None:
    result = run_cli("--mode", "mock")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "[PASS] repo_sync_body_control_constants" in result.stdout
    assert "[PASS] repo_validate_electrical_design" in result.stdout
    assert "[FAIL]" not in result.stdout


def test_mock_mode_json_output() -> None:
    result = run_cli("--mode", "mock", "--json")
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["mode"] == "mock"
    assert payload["exit_code"] == 0
    names = {check["name"] for check in payload["checks"]}
    assert {"python_version", "python_imports", "live_dependencies", "serial_port"} <= names
    assert all(check["status"] in {"PASS", "WARN", "FAIL"} for check in payload["checks"])
    assert payload["summary"]["FAIL"] == 0


def test_default_mode_is_mock() -> None:
    result = run_cli("--skip-repo-checks")
    assert result.returncode == 0
    assert "mode=mock" in result.stdout


def test_usage_errors_exit_2() -> None:
    assert run_cli("--mode", "bogus").returncode == 2
    assert run_cli("--server-url", "ftp://example").returncode == 2
    assert run_cli("--ws-url", "ws://127.0.0.1:1").returncode == 2  # needs --session-id
    assert run_cli("--timeout", "0").returncode == 2
    credential_url = run_cli("--server-url", "http://user:pw@127.0.0.1:1")
    assert credential_url.returncode == 2
    assert "pw@" not in credential_url.stderr


def test_skip_repo_checks() -> None:
    result = run_cli("--mode", "mock", "--skip-repo-checks", "--json")
    payload = json.loads(result.stdout)
    repo = [c for c in payload["checks"] if c["name"].startswith("repo_")]
    assert len(repo) == 2 and all("skipped" in c["detail"] for c in repo)


# ---------------------------------------------------------------- serial port


def test_missing_serial_port_live_fails_mock_warns() -> None:
    missing = "/dev/aida-preflight-no-such-port"
    live = run_cli("--mode", "live", "--skip-repo-checks", "--serial-port", missing)
    assert live.returncode == 1
    assert "[FAIL] serial_port" in live.stdout
    mock = run_cli("--mode", "mock", "--skip-repo-checks", "--serial-port", missing)
    assert mock.returncode == 0
    assert "[WARN] serial_port" in mock.stdout


def test_serial_discovery_live_vs_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(preflight, "discover_serial_ports", lambda: [])
    assert preflight.check_serial("live", None).status == "FAIL"
    assert preflight.check_serial("mock", None).status == "PASS"
    monkeypatch.setattr(preflight, "discover_serial_ports", lambda: ["/dev/ttyACM0"])
    live = preflight.check_serial("live", None)
    assert live.status == "WARN" and "/dev/ttyACM0" in live.detail
    assert preflight.check_serial("mock", None).status == "PASS"


def test_existing_serial_port_opens_without_writing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = tmp_path / "ttyFAKE"
    fake.write_text("")
    opened: list[str] = []
    monkeypatch.setattr(preflight, "open_serial_readonly", lambda port: opened.append(port))
    assert preflight.check_serial("live", str(fake)).status == "PASS"
    assert opened == [str(fake)]

    def denied(_port: str) -> None:
        raise PermissionError("denied")

    monkeypatch.setattr(preflight, "open_serial_readonly", denied)
    assert preflight.check_serial("live", str(fake)).status == "FAIL"
    assert preflight.check_serial("mock", str(fake)).status == "WARN"


def test_missing_live_dependency_is_fail_in_live_warn_in_mock() -> None:
    def importer(name: str) -> object:
        if name in {"serial", "websockets"}:
            raise ImportError(name)
        return object()

    live = {r.name: r for r in preflight.check_python("live", importer)}
    mock = {r.name: r for r in preflight.check_python("mock", importer)}
    assert live["live_dependencies"].status == "FAIL"
    assert mock["live_dependencies"].status == "WARN"
    assert live["python_imports"].status == "PASS"


# ---------------------------------------------------------------- HTTP server checks


def test_server_health_and_token_present() -> None:
    with mock_http_server() as base:
        result = run_cli("--mode", "mock", "--server-url", base, "--token-env", TOKEN_ENV, env={TOKEN_ENV: TOKEN})
    assert result.returncode == 0, result.stdout + result.stderr
    assert "[PASS] server_health" in result.stdout
    assert "[PASS] server_token" in result.stdout
    assert "[PASS] server_auth" in result.stdout
    assert_no_token(result.stdout, result.stderr)


def test_server_token_missing_fails_without_leak() -> None:
    with mock_http_server() as base:
        result = run_cli("--mode", "mock", "--server-url", base, "--token-env", TOKEN_ENV, "--json")
    assert result.returncode == 1
    payload = json.loads(result.stdout)
    token_check = next(c for c in payload["checks"] if c["name"] == "server_token")
    assert token_check["status"] == "FAIL" and TOKEN_ENV in token_check["detail"]


def test_server_wrong_token_fails_and_is_redacted() -> None:
    with mock_http_server() as base:
        result = run_cli(
            "--mode", "mock", "--server-url", base, "--token-env", TOKEN_ENV, "--json", env={TOKEN_ENV: TOKEN + "-wrong"}
        )
        text = run_cli("--mode", "mock", "--server-url", base, "--token-env", TOKEN_ENV, env={TOKEN_ENV: TOKEN + "-wrong"})
    assert result.returncode == 1
    payload = json.loads(result.stdout)
    assert next(c for c in payload["checks"] if c["name"] == "server_auth")["status"] == "FAIL"
    assert "[FAIL] server_auth" in text.stdout
    assert_no_token(result.stdout, result.stderr, text.stdout, text.stderr)


def test_server_session_ok_and_unknown() -> None:
    with mock_http_server() as base:
        ok = run_cli(
            "--mode", "mock", "--server-url", base, "--session-id", "demo-session", "--token-env", TOKEN_ENV,
            env={TOKEN_ENV: TOKEN},
        )
        unknown = run_cli(
            "--mode", "mock", "--server-url", base, "--session-id", "missing", "--token-env", TOKEN_ENV,
            env={TOKEN_ENV: TOKEN},
        )
    assert ok.returncode == 0 and "[PASS] server_session" in ok.stdout
    assert unknown.returncode == 0 and "[WARN] server_session" in unknown.stdout
    assert_no_token(ok.stdout, ok.stderr, unknown.stdout, unknown.stderr)


def test_server_unreachable_fails() -> None:
    result = run_cli(
        "--mode", "mock", "--server-url", f"http://127.0.0.1:{closed_port()}", "--token-env", TOKEN_ENV,
        "--timeout", "2", env={TOKEN_ENV: TOKEN},
    )
    assert result.returncode == 1
    assert "[FAIL] server_health" in result.stdout
    assert_no_token(result.stdout, result.stderr)


def test_real_aida_server_health_auth_and_session() -> None:
    uvicorn = pytest.importorskip("uvicorn")
    from aida_server.api import create_app

    app = create_app(api_token=TOKEN)
    port = closed_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        import urllib.request

        for _ in range(100):
            try:
                urllib.request.urlopen(f"{base}/health", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        good = run_cli("--mode", "mock", "--server-url", base, "--token-env", TOKEN_ENV, env={TOKEN_ENV: TOKEN})
        bad = run_cli("--mode", "mock", "--server-url", base, "--token-env", TOKEN_ENV, env={TOKEN_ENV: "nope"})
        missing_session = run_cli(
            "--mode", "mock", "--server-url", base, "--session-id", "nope", "--token-env", TOKEN_ENV,
            env={TOKEN_ENV: TOKEN},
        )
        ws_unknown = run_cli(
            "--mode", "mock", "--ws-url", f"ws://127.0.0.1:{port}", "--session-id", "nope", "--token-env", TOKEN_ENV,
            env={TOKEN_ENV: TOKEN},
        )
    finally:
        server.should_exit = True
        thread.join(timeout=10)
    assert good.returncode == 0, good.stdout + good.stderr
    assert "[PASS] server_auth" in good.stdout
    assert bad.returncode == 1 and "[FAIL] server_auth" in bad.stdout
    assert missing_session.returncode == 0 and "[WARN] server_session" in missing_session.stdout
    assert ws_unknown.returncode == 1 and "[FAIL] websocket" in ws_unknown.stdout
    assert_no_token(good.stdout, good.stderr, bad.stdout, bad.stderr, ws_unknown.stdout, ws_unknown.stderr)


# ---------------------------------------------------------------- WebSocket handshake


def run_with_mock_ws(expected_token: str | None, *args: str, env: dict[str, str] | None = None) -> Any:
    import asyncio

    from scripts.aida_mock_ws_server import MockDecisionServer, MockWsBehavior, load_groups

    groups = load_groups(ROOT / "scripts" / "demo" / "recorded_ws_decisions.json")

    async def scenario() -> Any:
        async with MockDecisionServer(groups, MockWsBehavior(expected_token=expected_token)) as server:
            full_args = [*args[:0], "--ws-url", server.url, *args]
            return await asyncio.to_thread(run_cli, *full_args, env=env)

    return asyncio.run(scenario())


def test_ws_handshake_ok_with_token() -> None:
    result = run_with_mock_ws(
        TOKEN, "--mode", "mock", "--session-id", "demo", "--token-env", TOKEN_ENV, env={TOKEN_ENV: TOKEN}
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "[PASS] websocket" in result.stdout
    assert_no_token(result.stdout, result.stderr)


def test_ws_handshake_auth_failure_4401() -> None:
    result = run_with_mock_ws(
        TOKEN, "--mode", "mock", "--session-id", "demo", "--token-env", TOKEN_ENV, "--json", env={TOKEN_ENV: "bad-token"}
    )
    assert result.returncode == 1
    payload = json.loads(result.stdout)
    ws = next(c for c in payload["checks"] if c["name"] == "websocket")
    assert ws["status"] == "FAIL"
    assert "4401" in ws["detail"] or "401" in ws["detail"] or "403" in ws["detail"]
    assert_no_token(result.stdout, result.stderr)


def test_ws_token_missing_fails() -> None:
    result = run_with_mock_ws(None, "--mode", "mock", "--session-id", "demo", "--token-env", TOKEN_ENV)
    assert result.returncode == 1
    assert "[FAIL] websocket" in result.stdout
    assert TOKEN_ENV in result.stdout


def test_ws_unreachable_fails() -> None:
    result = run_cli(
        "--mode", "mock", "--ws-url", f"ws://127.0.0.1:{closed_port()}/v1/ws/demo", "--token-env", TOKEN_ENV,
        "--timeout", "2", env={TOKEN_ENV: TOKEN},
    )
    assert result.returncode == 1
    assert "[FAIL] websocket" in result.stdout
    assert_no_token(result.stdout, result.stderr)


def test_redactor_removes_secret() -> None:
    redactor = preflight.Redactor()
    redactor.add(TOKEN)
    redactor.add("")
    assert redactor(f"x {TOKEN} y") == "x *** y"
