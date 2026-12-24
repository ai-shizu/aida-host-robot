"""Cross-language check: frames encoded by the head firmware C++ encoder are decoded by
Python's ``scripts/aida_head_audio_receiver.py`` with exact field and PCM fidelity.

The C++ host emitter ``firmware/head/tools/head_audio_emit.cpp`` links the same
``aida::head_audio`` encoder and streaming state machine that the XIAO firmware uses.
It is built here with g++ (skipped when no C++ compiler is available) and sends real
UDP datagrams to 127.0.0.1.
"""

from __future__ import annotations

import json
import shutil
import socket
import struct
import subprocess
import sys
import threading
import wave
import zlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import aida_head_audio_receiver as hr  # noqa: E402

HEAD = ROOT / "firmware" / "head"
CORE_SOURCES = [
    HEAD / "lib" / "aida_core" / "src" / "crc.cpp",
    HEAD / "lib" / "aida_core" / "src" / "head_audio_protocol.cpp",
]
EMITTER_SOURCE = HEAD / "tools" / "head_audio_emit.cpp"
FRAME_SAMPLES = 320

CXX = shutil.which("g++") or shutil.which("c++")
pytestmark = pytest.mark.skipif(CXX is None, reason="no C++ compiler available")


def pattern_pcm(sample_count: int) -> bytes:
    """Same deterministic pattern as tools/head_audio_emit.cpp."""
    values = [((i * 7919 + 104729) % 65536) - 32768 for i in range(sample_count)]
    return struct.pack(f"<{sample_count}h", *values)


def pattern_frames(frames: int, frame_samples: int = FRAME_SAMPLES) -> list[bytes]:
    pcm = pattern_pcm(frames * frame_samples)
    step = frame_samples * 2
    return [pcm[i : i + step] for i in range(0, len(pcm), step)]


@pytest.fixture(scope="module")
def emitter(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("head_audio_emit") / "head_audio_emit"
    cmd = [
        str(CXX),
        "-std=c++17",
        "-O2",
        "-Wall",
        "-Wextra",
        "-Werror",
        f"-I{HEAD / 'lib' / 'aida_core' / 'include'}",
        *[str(p) for p in CORE_SOURCES],
        str(EMITTER_SOURCE),
        "-o",
        str(out),
    ]
    build = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    assert build.returncode == 0, build.stderr
    return out


def receive_from_emitter(emitter: Path, *args: str) -> tuple[hr.HeadAudioReceiver, hr.ListenResult, dict]:
    receiver = hr.HeadAudioReceiver()
    ready = threading.Event()
    ports: list[int] = []
    holder: dict[str, hr.ListenResult] = {}

    def on_bound(port: int) -> None:
        ports.append(port)
        ready.set()

    def run_listener() -> None:
        holder["result"] = hr.listen_udp(
            receiver, host="127.0.0.1", port=0, idle_timeout_s=3.0, overall_timeout_s=20.0, on_bound=on_bound
        )

    thread = threading.Thread(target=run_listener, daemon=True)
    thread.start()
    assert ready.wait(5.0), "listener did not bind"
    proc = subprocess.run(
        [str(emitter), "--port", str(ports[0]), *args], capture_output=True, text=True, timeout=60
    )
    assert proc.returncode == 0, proc.stderr
    thread.join(25.0)
    assert "result" in holder, "listener did not finish"
    return receiver, holder["result"], json.loads(proc.stdout)


def capture_raw_datagrams(emitter: Path, *args: str) -> list[bytes]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    sock.settimeout(5.0)
    port = sock.getsockname()[1]
    try:
        proc = subprocess.run(
            [str(emitter), "--port", str(port), *args], capture_output=True, text=True, timeout=60
        )
        assert proc.returncode == 0, proc.stderr
        count = json.loads(proc.stdout)["frames_sent"]
        datagrams = []
        for _ in range(count):
            data, _addr = sock.recvfrom(65535)
            datagrams.append(data)
        return datagrams
    finally:
        sock.close()


def test_cpp_emitter_frames_decode_exactly_in_python(emitter: Path, tmp_path: Path) -> None:
    frames = 50
    receiver, result, report = receive_from_emitter(emitter, "--frames", str(frames))
    assert report["frames_sent"] == frames + 1  # audio frames + end-of-stream frame
    assert report["stop_reason"] == "explicit_stop"
    assert result.stop_reason == "end_of_stream"

    summary = receiver.summary()
    assert summary["frames_received"] == frames + 1
    for key in ("frames_dropped", "frames_duplicate", "frames_out_of_order", "crc_errors", "bad_magic",
                "bad_version", "format_errors", "malformed"):
        assert summary[key] == 0, key
    assert summary["end_of_stream"] is True
    assert summary["sample_rate"] == 16000
    expected = pattern_pcm(frames * FRAME_SAMPLES)
    assert receiver.pcm_bytes() == expected
    assert summary["samples"] == frames * FRAME_SAMPLES
    assert summary["duration_sec"] == pytest.approx(1.0)

    wav = receiver.write_wav(tmp_path / "cpp.wav")
    with wave.open(str(wav), "rb") as handle:
        assert (handle.getframerate(), handle.getnchannels(), handle.getsampwidth()) == (16000, 1, 2)
        assert handle.readframes(handle.getnframes()) == expected


def test_cpp_datagram_layout_matches_protocol_byte_for_byte(emitter: Path) -> None:
    datagrams = capture_raw_datagrams(
        emitter, "--frames", "3", "--start-seq", "10", "--timestamp-start", "1000"
    )
    assert len(datagrams) == 4
    payloads = pattern_frames(3)
    for index, datagram in enumerate(datagrams):
        assert datagram[:4] == b"AIDA"
        assert datagram[4] == 1
        seq, ts, rate = struct.unpack_from("<III", datagram, 6)
        assert seq == 10 + index
        assert ts == 1000 + 20 * index
        assert rate == 16000
        assert datagram[18] == 1 and datagram[19] == 16
        payload_len = struct.unpack_from("<H", datagram, 20)[0]
        assert struct.unpack_from("<H", datagram, 22)[0] == 0
        assert len(datagram) == 24 + payload_len + 4
        (crc,) = struct.unpack_from("<I", datagram, 24 + payload_len)
        assert crc == zlib.crc32(datagram[: 24 + payload_len]) & 0xFFFFFFFF
        frame = hr.decode_frame(datagram)
        assert frame.seq == 10 + index
        assert frame.timestamp_ms == 1000 + 20 * index
        assert frame.sample_rate == 16000
        if index < 3:
            assert datagram[5] == 0
            assert payload_len == 640
            assert len(datagram) == 668
            assert frame.payload == payloads[index]
            # Identical to the Python reference encoder for the same fields.
            assert datagram == hr.encode_frame(10 + index, payloads[index], timestamp_ms=1000 + 20 * index)
        else:
            assert datagram[5] == hr.FLAG_END_OF_STREAM
            assert payload_len == 0
            assert frame.end_of_stream


def test_cpp_sequence_wraparound_is_tracked_by_python(emitter: Path) -> None:
    frames = 5
    start = (1 << 32) - 3  # seq: 2^32-3, 2^32-2, 2^32-1, 0, 1, then EOS at 2
    receiver, result, _report = receive_from_emitter(
        emitter, "--frames", str(frames), "--start-seq", str(start), "--timestamp-start", str((1 << 32) - 40)
    )
    summary = receiver.summary()
    assert result.stop_reason == "end_of_stream"
    assert summary["frames_received"] == frames + 1
    assert summary["frames_dropped"] == 0
    assert summary["frames_out_of_order"] == 0
    assert receiver.pcm_bytes() == pattern_pcm(frames * FRAME_SAMPLES)

    datagrams = capture_raw_datagrams(emitter, "--frames", str(frames), "--start-seq", str(start))
    seqs = [hr.decode_frame(d).seq for d in datagrams]
    assert seqs == [start, start + 1, start + 2, 0, 1, 2]
    timestamps = [hr.decode_frame(d).timestamp_ms for d in datagrams]
    assert timestamps == [20 * i for i in range(frames + 1)]


def test_cpp_timestamp_wraparound_decodes(emitter: Path) -> None:
    ts_start = (1 << 32) - 40
    datagrams = capture_raw_datagrams(emitter, "--frames", "4", "--timestamp-start", str(ts_start))
    timestamps = [hr.decode_frame(d).timestamp_ms for d in datagrams]
    assert timestamps == [ts_start, ts_start + 20, 0, 20, 40]




@pytest.mark.parametrize(
    ("mode", "reason"),
    [
        ("timeout", "safety_timeout"),
        ("capture_error", "capture_error"),
    ],
)
def test_cpp_stop_modes_send_end_of_stream(emitter: Path, mode: str, reason: str) -> None:
    receiver, result, report = receive_from_emitter(emitter, "--frames", "10", "--stop", mode)
    assert report["stop_reason"] == reason
    assert result.stop_reason == "end_of_stream"
    assert receiver.summary()["frames_received"] == 11
    assert receiver.pcm_bytes() == pattern_pcm(10 * FRAME_SAMPLES)


def test_cpp_non_default_frame_size(emitter: Path) -> None:
    datagrams = capture_raw_datagrams(emitter, "--frames", "4", "--frame-samples", "160")
    assert [len(d) for d in datagrams] == [24 + 320 + 4] * 4 + [28]
    assert b"".join(hr.decode_frame(d).payload for d in datagrams) == pattern_pcm(4 * 160)


def test_cpp_emitter_rejects_invalid_options(emitter: Path) -> None:
    for args in (["--port", "0"], ["--port", "47000", "--frame-samples", "5000"], ["--port", "47000", "--stop", "x"]):
        proc = subprocess.run([str(emitter), *args], capture_output=True, text=True, timeout=30)
        assert proc.returncode == 2, args
