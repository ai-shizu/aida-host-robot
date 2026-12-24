"""Tests for the operator PC -> body speaker TTS sink (Sprint 11)."""

from __future__ import annotations

import json
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import aida_audio_pipeline as ap  # noqa: E402
from scripts import aida_body_speaker_sink as bs  # noqa: E402

BODY = ROOT / "firmware" / "body"
CXX = shutil.which("g++") or shutil.which("c++")

GOLDEN_START_HEX = "4154545301010000020100000d0c0b0a803e0000011000002cdc"


def tone_samples(count: int, amplitude: int = 6000, period: int = 40) -> list[int]:
    return [amplitude if (i // (period // 2)) % 2 == 0 else -amplitude for i in range(count)]


def write_wav(path: Path, samples: list[int], rate: int = 16000, channels: int = 1, width: int = 2) -> None:
    import array

    values = array.array("h", samples)
    if sys.byteorder != "little":
        values.byteswap()
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(width)
        handle.setframerate(rate)
        handle.writeframes(values.tobytes())


class UdpCollector:
    def __init__(self) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.05)
        self.port = self.sock.getsockname()[1]
        self.datagrams: list[bytes] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                data, _ = self.sock.recvfrom(2048)
            except TimeoutError:
                continue
            except OSError:
                break
            self.datagrams.append(data)

    def frames(self) -> list[bs.BodyTtsFrame]:
        return [bs.decode_frame(d) for d in list(self.datagrams)]

    def wait_for(self, predicate, timeout: float = 5.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate(self.frames()):
                return True
            time.sleep(0.01)
        return False

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=1.0)
        self.sock.close()


@pytest.fixture
def collector():
    c = UdpCollector()
    yield c
    c.close()


# ------------------------------------------------------------------ codec


def test_crc16_check_value():
    assert bs.crc16_ccitt_false(b"123456789") == 0x29B1


def test_golden_start_frame_bytes():
    frame = bs.encode_frame(bs.BodyTtsFrame(bs.TYPE_START, 0x0102, 0, timestamp_ms=0x0A0B0C0D))
    assert frame.hex() == GOLDEN_START_HEX
    assert len(frame) == bs.HEADER_SIZE + bs.CRC_SIZE == 26


def test_round_trip_all_frame_types():
    pcm = bs.samples_to_pcm_bytes(tone_samples(320))
    cases = [
        bs.BodyTtsFrame(bs.TYPE_START, 7, 0, timestamp_ms=10),
        bs.BodyTtsFrame(bs.TYPE_PCM, 7, 3, bs.FLAG_LAST_PCM, 70, pcm),
        bs.BodyTtsFrame(bs.TYPE_PCM, 7, 4, 0, 90, pcm[:100]),
        bs.BodyTtsFrame(bs.TYPE_END, 7, 5, timestamp_ms=110),
        bs.BodyTtsFrame(bs.TYPE_STOP, 7, 0, bs.FLAG_BARGE_IN, 120),
    ]
    for case in cases:
        decoded = bs.decode_frame(bs.encode_frame(case))
        assert decoded == case


@pytest.mark.parametrize(
    ("mutate", "reason"),
    [
        (lambda d: d[:10], "too_short"),
        (lambda d: b"X" + d[1:], "bad_magic"),
        (lambda d: d[:4] + b"\x02" + d[5:], "bad_version"),
        (lambda d: d[:5] + b"\x09" + d[6:], "bad_type"),
        (lambda d: d[:6] + b"\x02" + d[7:], "reserved_bits"),
        (lambda d: d[:7] + b"\x01" + d[8:], "reserved_bits"),
        (lambda d: d[:-1], "length_mismatch"),
        (lambda d: d + b"\x00", "length_mismatch"),
        (lambda d: d[:30] + bytes([d[30] ^ 1]) + d[31:], "crc_mismatch"),
    ],
)
def test_decode_rejects_invalid_datagrams(mutate, reason):
    good = bs.encode_frame(bs.BodyTtsFrame(bs.TYPE_PCM, 1, 0, payload=bs.samples_to_pcm_bytes([1] * 320)))
    with pytest.raises(bs.BodyTtsProtocolError) as info:
        bs.decode_frame(mutate(good))
    assert info.value.reason == reason


def _recrc(data: bytearray) -> bytes:
    body = bytes(data[:-2])
    return body + struct.pack("<H", bs.crc16_ccitt_false(body))


def test_decode_rejects_bad_format_and_payload():
    good = bytearray(bs.encode_frame(bs.BodyTtsFrame(bs.TYPE_PCM, 1, 0, payload=bs.samples_to_pcm_bytes([1] * 320))))
    bad = bytearray(good)
    bad[16:18] = struct.pack("<I", 8000)[:2]
    with pytest.raises(bs.BodyTtsProtocolError, match="bad_format"):
        bs.decode_frame(_recrc(bad))
    bad = bytearray(good)
    bad[20] = 2
    with pytest.raises(bs.BodyTtsProtocolError, match="bad_format"):
        bs.decode_frame(_recrc(bad))
    with pytest.raises(bs.BodyTtsProtocolError, match="bad_payload"):
        bs.decode_frame(bs.encode_frame(bs.BodyTtsFrame(bs.TYPE_PCM, 1, 0, payload=b"\x01\x02\x03")))
    with pytest.raises(bs.BodyTtsProtocolError, match="bad_payload"):
        bs.encode_frame(bs.BodyTtsFrame(bs.TYPE_END, 1, 0, payload=b"\x00\x00"))
    with pytest.raises(bs.BodyTtsProtocolError, match="payload_too_large"):
        bs.encode_frame(bs.BodyTtsFrame(bs.TYPE_PCM, 1, 0, payload=b"\x00" * 642))
    start_with_flag = bytearray(bs.encode_frame(bs.BodyTtsFrame(bs.TYPE_START, 1)))
    start_with_flag[6] = 1
    with pytest.raises(bs.BodyTtsProtocolError, match="reserved_bits"):
        bs.decode_frame(_recrc(start_with_flag))


def test_build_utterance_frames_structure():
    pcm = bs.samples_to_pcm_bytes(tone_samples(320 * 3 + 100))
    frames = [bs.decode_frame(d) for d in bs.build_utterance_frames(5, pcm)]
    assert [f.type for f in frames] == [bs.TYPE_START] + [bs.TYPE_PCM] * 4 + [bs.TYPE_END]
    assert [f.seq for f in frames[1:5]] == [0, 1, 2, 3]
    assert frames[4].flags == bs.FLAG_LAST_PCM
    assert len(frames[4].payload) == 200
    assert frames[5].seq == 4
    stops = bs.build_stop_frames(5)
    assert len(stops) == 3 and all(bs.decode_frame(s).type == bs.TYPE_STOP for s in stops)
    assert bs.decode_frame(stops[0]).flags == bs.FLAG_BARGE_IN


def test_wav_reader_validates_format(tmp_path):
    ok = tmp_path / "ok.wav"
    write_wav(ok, tone_samples(160))
    assert len(bs.read_wav_pcm16_mono_16k(ok)) == 320
    bad = tmp_path / "bad.wav"
    write_wav(bad, tone_samples(160), rate=8000)
    with pytest.raises(bs.BodyTtsProtocolError):
        bs.read_wav_pcm16_mono_16k(bad)


# ------------------------------------------------------------------ sink streaming


def test_sink_streams_wav_paced_and_completes(collector, tmp_path):
    samples = tone_samples(320 * 10)
    write_wav(tmp_path / "d1.wav", samples)
    sink = bs.BodySpeakerTtsSink("127.0.0.1", collector.port, wav_dir=tmp_path, frame_ms=5.0)
    try:
        sink.speak("こんにちは", language="ja", duration_s=0.2, decision_id="d1")
        assert sink.is_active()
        assert collector.wait_for(lambda fs: any(f.type == bs.TYPE_END for f in fs))
        sink.wait(timeout_s=5.0)
        assert not sink.is_active()
    finally:
        sink.close()
    frames = collector.frames()
    assert frames[0].type == bs.TYPE_START and frames[-1].type == bs.TYPE_END
    pcm_frames = [f for f in frames if f.type == bs.TYPE_PCM]
    assert [f.seq for f in pcm_frames] == list(range(10))
    assert b"".join(f.payload for f in pcm_frames) == bs.samples_to_pcm_bytes(samples)
    assert {f.utterance_id for f in frames} == {1}
    assert sink.stats.utterances_completed == 1
    assert sink.events[0]["source"] == "wav:d1.wav"
    assert [e["kind"] for e in sink.events] == ["speak", "complete"]


def test_sink_pacing_respects_frame_interval(collector):
    sink = bs.BodySpeakerTtsSink("127.0.0.1", collector.port, frame_ms=10.0, lead_frames=0)
    started = time.monotonic()
    try:
        sink.speak("x", language="ja", duration_s=0.2, decision_id=None)  # 10 frames = 200 ms
        sink.wait(timeout_s=5.0)
        elapsed = time.monotonic() - started
    finally:
        sink.close()
    # 10 frames at 10 ms cannot finish streaming in well under 100 ms.
    assert elapsed >= 0.09
    assert sink.events[0]["source"] == "tone-fallback"


def test_sink_barge_in_stop_interrupts_stream(collector):
    sink = bs.BodySpeakerTtsSink("127.0.0.1", collector.port, frame_ms=10.0)
    try:
        sink.speak("長い発話", language="ja", duration_s=3.0, decision_id=None)
        assert collector.wait_for(lambda fs: sum(f.type == bs.TYPE_PCM for f in fs) >= 5)
        cancelled_at = time.monotonic()
        assert sink.cancel("barge-in")
        assert time.monotonic() - cancelled_at < 0.5
        assert not sink.is_active()
        assert collector.wait_for(lambda fs: sum(f.type == bs.TYPE_STOP for f in fs) >= 3)
        time.sleep(0.1)
    finally:
        sink.close()
    frames = collector.frames()
    stop_index = next(i for i, f in enumerate(frames) if f.type == bs.TYPE_STOP)
    after = frames[stop_index:]
    assert all(f.type == bs.TYPE_STOP for f in after), "no PCM or END after STOP"
    assert sum(f.type == bs.TYPE_PCM for f in frames) < 150
    assert sink.stats.utterances_cancelled == 1
    assert sink.events[-1]["kind"] == "cancel"


def test_new_speak_replaces_active_utterance_with_stop(collector):
    sink = bs.BodySpeakerTtsSink("127.0.0.1", collector.port, frame_ms=10.0)
    try:
        sink.speak("one", language="ja", duration_s=3.0, decision_id=None)
        assert collector.wait_for(lambda fs: sum(f.type == bs.TYPE_PCM for f in fs) >= 4)
        sink.speak("two", language="ja", duration_s=0.1, decision_id=None)
        sink.wait(timeout_s=5.0)
        assert collector.wait_for(lambda fs: any(f.type == bs.TYPE_END and f.utterance_id == 2 for f in fs))
    finally:
        sink.close()
    frames = collector.frames()
    assert any(f.type == bs.TYPE_STOP and f.utterance_id == 1 for f in frames)
    assert not any(f.type == bs.TYPE_END and f.utterance_id == 1 for f in frames)
    assert [f.utterance_id for f in frames if f.type == bs.TYPE_START] == [1, 2]


def test_sink_uses_synth_command_output(collector, tmp_path):
    source = tmp_path / "synth.wav"
    samples = tone_samples(320 * 4, amplitude=3000)
    write_wav(source, samples)
    script = tmp_path / "fake_synth.py"
    script.write_text(
        "import shutil, sys\nshutil.copyfile(sys.argv[1], sys.argv[2])\n",
        encoding="utf-8",
    )
    sink = bs.BodySpeakerTtsSink(
        "127.0.0.1",
        collector.port,
        synth_command=[sys.executable, str(script), str(source), "{output}"],
        frame_ms=2.0,
    )
    try:
        sink.speak("合成", language="ja", duration_s=1.0, decision_id=None)
        sink.wait(timeout_s=5.0)
        assert collector.wait_for(lambda fs: any(f.type == bs.TYPE_END for f in fs))
    finally:
        sink.close()
    pcm = b"".join(f.payload for f in collector.frames() if f.type == bs.TYPE_PCM)
    assert pcm == bs.samples_to_pcm_bytes(samples)
    assert sink.events[0]["source"] == "synth-command"


def test_sink_falls_back_to_tone_when_synth_missing(collector):
    sink = bs.BodySpeakerTtsSink(
        "127.0.0.1", collector.port, synth_command=["definitely-not-a-real-tts-binary-xyz"], frame_ms=2.0
    )
    try:
        sink.speak("fallback", language="ja", duration_s=0.1, decision_id=None)
        sink.wait(timeout_s=5.0)
    finally:
        sink.close()
    assert sink.events[0]["source"] == "tone-fallback"
    assert sink.stats.synthesis_fallbacks == 1


def test_cli_self_test():
    completed = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "aida_body_speaker_sink.py"), "--self-test"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert json.loads(completed.stdout)["ok"] is True


# ------------------------------------------------------------------ Python <-> C++ interop


def build_cpp_tool(tmp_path: Path) -> Path:
    binary = tmp_path / "tts_audio_decode"
    subprocess.run(
        [
            CXX,
            "-std=c++17",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            f"-I{BODY / 'core'}",
            str(BODY / "core" / "tts_audio_player.cpp"),
            str(BODY / "tools" / "tts_audio_decode.cpp"),
            "-o",
            str(binary),
        ],
        check=True,
        capture_output=True,
    )
    return binary


def records(datagrams: list[bytes], step_ms: int = 20) -> bytes:
    out = bytearray()
    for index, datagram in enumerate(datagrams):
        out += struct.pack("<IH", index * step_ms, len(datagram)) + datagram
    return out


def run_tool(binary: Path, data: bytes, *args: str) -> tuple[list[int], dict]:
    completed = subprocess.run([str(binary), *args], input=data, capture_output=True, check=True, timeout=60)
    pcm = completed.stdout
    count = len(pcm) // 2
    samples = list(struct.unpack(f"<{count}h", pcm[: count * 2]))
    summary = json.loads(completed.stderr.decode().strip().splitlines()[-1])
    return samples, summary


def trim_silence(samples: list[int]) -> list[int]:
    start = 0
    while start < len(samples) and samples[start] == 0:
        start += 1
    end = len(samples)
    while end > start and samples[end - 1] == 0:
        end -= 1
    return samples[start:end]


@pytest.mark.skipif(CXX is None, reason="no C++ compiler available")
def test_cpp_decoder_plays_python_encoded_utterance(tmp_path):
    binary = build_cpp_tool(tmp_path)
    samples = tone_samples(320 * 12 + 50, amplitude=5000)
    datagrams = bs.build_utterance_frames(42, bs.samples_to_pcm_bytes(samples))
    rendered, summary = run_tool(binary, records(datagrams))
    assert trim_silence(rendered) == samples
    assert summary["utterances_started"] == 1
    assert summary["utterances_completed"] == 1
    assert summary["decode_errors"] == 0
    assert summary["state"] == "IDLE"
    assert summary["utterance_id"] == 42


@pytest.mark.skipif(CXX is None, reason="no C++ compiler available")
def test_cpp_decoder_matches_python_decoder_rejections(tmp_path):
    binary = build_cpp_tool(tmp_path)
    good = bs.encode_frame(bs.BodyTtsFrame(bs.TYPE_PCM, 1, 0, payload=bs.samples_to_pcm_bytes([100] * 320)))
    bad_crc = good[:30] + bytes([good[30] ^ 0x55]) + good[31:]
    bad_magic = b"AIDA" + good[4:]
    bad_version = good[:4] + b"\x02" + good[5:]
    truncated = good[:-3]
    start = bs.encode_frame(bs.BodyTtsFrame(bs.TYPE_START, 1))
    end = bs.encode_frame(bs.BodyTtsFrame(bs.TYPE_END, 1, 1))
    datagrams = [bad_crc, bad_magic, bad_version, truncated, start, good, end]
    python_ok = 0
    for d in datagrams:
        try:
            bs.decode_frame(d)
            python_ok += 1
        except bs.BodyTtsProtocolError:
            pass
    _, summary = run_tool(binary, records(datagrams))
    assert summary["frames_received"] == len(datagrams)
    assert summary["decode_errors"] == len(datagrams) - python_ok == 4
    assert summary["crc_errors"] == 1
    assert summary["utterances_completed"] == 1


@pytest.mark.skipif(CXX is None, reason="no C++ compiler available")
def test_cpp_player_honours_python_barge_in_stop(tmp_path):
    binary = build_cpp_tool(tmp_path)
    samples = tone_samples(320 * 20, amplitude=8000)
    datagrams = bs.build_utterance_frames(3, bs.samples_to_pcm_bytes(samples))
    # START + 6 PCM, then STOP, then late PCM frames and END of the cancelled utterance.
    stream = datagrams[:7] + bs.build_stop_frames(3, repeats=1) + datagrams[7:10] + datagrams[-1:]
    rendered, summary = run_tool(binary, records(stream))
    assert summary["utterances_interrupted"] == 1
    assert summary["utterances_completed"] == 0
    assert summary["stale_frames"] >= 3
    audio = trim_silence(rendered)
    # Only the frames that were played before STOP, plus at most the 80-sample ramp.
    assert 0 < len(audio) <= 320 * 6 + 80
    tail = rendered[len(rendered) - 320 :]
    assert all(v == 0 for v in tail)


@pytest.mark.skipif(CXX is None, reason="no C++ compiler available")
def test_cpp_player_reorders_python_frames_and_gain(tmp_path):
    binary = build_cpp_tool(tmp_path)
    frames = [tone_samples(320, amplitude=1000 * (i + 1)) for i in range(5)]
    pcm = bs.samples_to_pcm_bytes([s for f in frames for s in f])
    datagrams = bs.build_utterance_frames(9, pcm)
    order = [datagrams[0], datagrams[2], datagrams[1], datagrams[4], datagrams[3], datagrams[5], datagrams[6]]
    rendered, summary = run_tool(binary, records(order), "--gain-q15", "16384")
    expected = [int(s / 2) for f in frames for s in f]
    got = trim_silence(rendered)
    assert len(got) == len(expected)
    assert all(abs(a - b) <= 1 for a, b in zip(got, expected, strict=True))
    assert summary["out_of_order"] == 2


# ------------------------------------------------------------------ pipeline integration


def _decision(text: str, decision_id: str) -> dict:
    return {"type": "decision", "decision": {"decision_id": decision_id, "tts": {"type": "tts.speak", "text": text}}}


def test_make_tts_sink_body_udp_and_backwards_compatible_modes():
    sink = ap.make_tts_sink("body-udp", body_tts={"port": 47010})
    try:
        assert isinstance(sink, bs.BodySpeakerTtsSink)
        assert sink.name == "body-udp"
    finally:
        sink.close()
    assert isinstance(ap.make_tts_sink("mock"), ap.MockTtsSink)
    assert isinstance(ap.make_tts_sink("none"), ap.NullTtsSink)
    assert isinstance(ap.make_tts_sink("command", command=["espeak-ng"]), ap.CommandTtsSink)
    with pytest.raises(ap.AudioInputError):
        ap.make_tts_sink("bogus")


def test_controller_with_body_udp_sink_streams_and_cancels_on_safety_stop(collector):
    sink = ap.make_tts_sink("body-udp", body_tts={"host": "127.0.0.1", "port": collector.port, "frame_ms": 5.0})
    logs: list[str] = []
    controller = ap.TtsController(sink, lambda kind, message, **_: logs.append(message))
    try:
        assert controller.on_decision(_decision("はじめまして、AIDAです。よろしくお願いします。", "dec-1"))
        assert collector.wait_for(lambda fs: sum(f.type == bs.TYPE_PCM for f in fs) >= 3)
        controller.on_safety_stop("test")
        assert collector.wait_for(lambda fs: any(f.type == bs.TYPE_STOP for f in fs))
    finally:
        controller.finish()
    frames = collector.frames()
    assert frames[0].type == bs.TYPE_START
    assert any(f.type == bs.TYPE_STOP for f in frames)
    assert any("tts speak [body-udp]" in m for m in logs)
    assert any("tts cancel" in m for m in logs)
    assert sink.stats.utterances_cancelled == 1


def test_pipeline_cli_body_udp_mode(collector, tmp_path):
    wav_dir = tmp_path / "tts"
    wav_dir.mkdir()
    samples = tone_samples(320 * 5, amplitude=2000)
    write_wav(wav_dir / "1.wav", samples)
    completed = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "aida_audio_pipeline.py"),
            "--turn",
            "a:写真が好きです",
            "--decide",
            "--tts-mode",
            "body-udp",
            "--body-tts-host",
            "127.0.0.1",
            "--body-tts-port",
            str(collector.port),
            "--body-tts-wav-dir",
            str(wav_dir),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        cwd=ROOT,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "sink=body-udp" in completed.stdout
    assert collector.wait_for(lambda fs: any(f.type in (bs.TYPE_END, bs.TYPE_STOP) for f in fs))
    frames = collector.frames()
    assert frames[0].type == bs.TYPE_START
    pcm = b"".join(f.payload for f in frames if f.type == bs.TYPE_PCM)
    # Pipeline close cancels speech still playing; accept either full audio or a prefix.
    expected = bs.samples_to_pcm_bytes(samples)
    assert pcm and expected.startswith(pcm)


def test_pipeline_cli_mock_mode_unchanged():
    completed = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "aida_audio_pipeline.py"), "--turn", "a:こんにちは", "--decide"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        cwd=ROOT,
    )
    assert completed.returncode == 0, completed.stderr
    assert "sink=mock" in completed.stdout
