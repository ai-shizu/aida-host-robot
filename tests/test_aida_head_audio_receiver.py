from __future__ import annotations

import json
import math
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

from scripts import aida_audio_pipeline as ap  # noqa: E402
from scripts import aida_head_audio_receiver as hr  # noqa: E402

RECEIVER = ROOT / "scripts" / "aida_head_audio_receiver.py"
FRAME_SAMPLES = 320  # 20 ms at 16 kHz


def tone_pcm(duration_s: float = 2.0, *, silence_s: float = 0.3, amplitude: float = 0.4) -> bytes:
    count = int(duration_s * hr.SAMPLE_RATE)
    silence = int(silence_s * hr.SAMPLE_RATE)
    samples = []
    for i in range(count):
        if silence <= i < count - silence:
            samples.append(int(amplitude * 32767 * math.sin(2 * math.pi * 440.0 * i / hr.SAMPLE_RATE)))
        else:
            samples.append(0)
    return hr.pcm_from_samples(samples)


def ramp_pcm(frames: int) -> bytes:
    """Each 20 ms frame is filled with its own index so placement can be checked."""
    out = bytearray()
    for index in range(frames):
        out += struct.pack("<h", index + 1) * FRAME_SAMPLES
    return bytes(out)


def frame_values(pcm: bytes) -> list[int]:
    values = struct.unpack(f"<{len(pcm) // 2}h", pcm)
    return [values[i] for i in range(0, len(values), FRAME_SAMPLES)]


def wav_pcm(path: Path) -> bytes:
    with wave.open(str(path), "rb") as handle:
        assert (handle.getframerate(), handle.getnchannels(), handle.getsampwidth()) == (16000, 1, 2)
        return handle.readframes(handle.getnframes())


# --------------------------------------------------------------------------- encode / decode


def test_header_layout_is_24_bytes_little_endian() -> None:
    payload = hr.pcm_from_samples([1, -2, 3])
    packet = hr.encode_frame(7, payload, timestamp_ms=140, flags=hr.FLAG_END_OF_STREAM)
    assert hr.HEADER_LEN == 24
    assert len(packet) == 24 + len(payload) + 4
    assert packet[:4] == b"AIDA"
    assert packet[4] == 1
    assert packet[5] == 1
    assert struct.unpack_from("<I", packet, 6)[0] == 7
    assert struct.unpack_from("<I", packet, 10)[0] == 140
    assert struct.unpack_from("<I", packet, 14)[0] == 16000
    assert packet[18] == 1 and packet[19] == 16
    assert struct.unpack_from("<H", packet, 20)[0] == len(payload)
    assert struct.unpack_from("<H", packet, 22)[0] == 0
    assert struct.unpack_from("<I", packet, len(packet) - 4)[0] == zlib.crc32(packet[:-4])


def test_round_trip() -> None:
    payload = tone_pcm(0.02, silence_s=0.0)
    frame = hr.decode_frame(hr.encode_frame(42, payload, timestamp_ms=840))
    assert frame.seq == 42
    assert frame.timestamp_ms == 840
    assert frame.payload == payload
    assert frame.sample_count == 320
    assert not frame.end_of_stream
    assert hr.decode_frame(hr.encode_frame(43, b"", flags=hr.FLAG_END_OF_STREAM)).end_of_stream


def test_crc32_matches_ieee_check_value() -> None:
    assert zlib.crc32(b"123456789") == 0xCBF43926


@pytest.mark.parametrize(
    ("mutate", "reason"),
    [
        ("bad_magic", "bad_magic"),
        ("bad_version", "bad_version"),
        ("crc", "crc_mismatch"),
        ("truncate", "length_mismatch"),
        ("short", "short"),
    ],
)
def _corrupt(packet: bytes, kind: str) -> bytes:
    if kind == "bad_magic":
        return b"XIDA" + packet[4:]
    if kind == "bad_version":
        return packet[:4] + b"\x02" + packet[5:]
    if kind == "crc":
        return packet[:-1] + bytes([packet[-1] ^ 0x01])
    if kind == "truncate":
        return packet[:30]
    return packet[:10]


@pytest.mark.parametrize(
    ("kind", "reason"),
    [
        ("bad_magic", "bad_magic"),
        ("bad_version", "bad_version"),
        ("crc", "crc_mismatch"),
        ("truncate", "length_mismatch"),
        ("short", "short"),
    ],
)
def test_rejects_corrupt_frames(kind: str, reason: str) -> None:
    packet = hr.encode_frame(0, hr.pcm_from_samples([100] * 8))
    with pytest.raises(hr.FrameError) as info:
        hr.decode_frame(_corrupt(packet, kind))
    assert info.value.reason == reason


def _recrc(body: bytes) -> bytes:
    return body + struct.pack("<I", zlib.crc32(body))


def test_rejects_odd_payload_even_with_valid_crc() -> None:
    body = bytearray(hr.encode_frame(0, b"\x01\x02")[:-4])
    body += b"\x03"
    struct.pack_into("<H", body, 20, 3)
    with pytest.raises(hr.FrameError) as info:
        hr.decode_frame(_recrc(bytes(body)))
    assert info.value.reason == "odd_payload"


@pytest.mark.parametrize(("rate", "channels", "bits"), [(8000, 1, 16), (16000, 2, 16), (16000, 1, 32)])
def test_rejects_other_audio_formats(rate: int, channels: int, bits: int) -> None:
    packet = hr.encode_frame(0, hr.pcm_from_samples([1, 2]), sample_rate=rate, channels=channels, bits_per_sample=bits)
    with pytest.raises(hr.FrameError) as info:
        hr.decode_frame(packet)
    assert info.value.reason == "format_mismatch"


def test_receiver_counts_errors_without_crashing() -> None:
    rx = hr.HeadAudioReceiver()
    good = hr.encode_frame(0, hr.pcm_from_samples([5] * 4))
    assert rx.handle_packet(b"") == "short"
    assert rx.handle_packet(b"NOPE" + good[4:]) == "bad_magic"
    assert rx.handle_packet(good[:4] + b"\x09" + good[5:]) == "bad_version"
    assert rx.handle_packet(good[:-1] + bytes([good[-1] ^ 0x80])) == "crc_mismatch"
    assert rx.handle_packet(hr.encode_frame(0, b"\x00", )) == "odd_payload"
    assert rx.handle_packet(hr.encode_frame(0, b"\x00\x00", sample_rate=48000)) == "format_mismatch"
    assert rx.handle_packet(good) == "accepted"
    s = rx.summary()
    assert s["crc_errors"] == 1
    assert s["bad_magic"] == 1
    assert s["bad_version"] == 1
    assert s["malformed"] == 2
    assert s["format_errors"] == 1
    assert s["frames_received"] == 1


# --------------------------------------------------------------------------- sequence handling


def test_in_order_stream_is_identical(tmp_path: Path) -> None:
    pcm = ramp_pcm(10)
    rx = hr.HeadAudioReceiver()
    outcomes = [rx.handle_packet(f) for f in hr.frames_from_pcm(pcm)]
    assert outcomes[-1] == "end_of_stream"
    out = tmp_path / "out.wav"
    rx.write_wav(out)
    assert wav_pcm(out) == pcm
    s = rx.summary(out)
    assert (s["frames_received"], s["frames_dropped"], s["duration_sec"]) == (10, 0, 0.2)
    assert s["wav_path"] == str(out)


def test_small_gap_is_zero_filled() -> None:
    frames = hr.frames_from_pcm(ramp_pcm(8))
    rx = hr.HeadAudioReceiver()
    for i, f in enumerate(frames):
        if i not in (3, 4):
            rx.handle_packet(f)
    assert frame_values(rx.pcm_bytes()) == [1, 2, 3, 0, 0, 6, 7, 8]
    s = rx.summary()
    assert s["frames_dropped"] == 2
    assert s["frames_zero_filled"] == 2
    assert s["zero_filled_samples"] == 640


def test_large_gap_is_counted_but_not_filled() -> None:
    frames = hr.frames_from_pcm(ramp_pcm(30))
    rx = hr.HeadAudioReceiver(max_gap_frames=5)
    for i, f in enumerate(frames):
        if not 2 <= i < 22:
            rx.handle_packet(f)
    assert frame_values(rx.pcm_bytes()) == [1, 2, 23, 24, 25, 26, 27, 28, 29, 30]
    s = rx.summary()
    assert s["frames_dropped"] == 20
    assert s["gaps_not_filled"] == 1
    assert s["frames_zero_filled"] == 0


def test_huge_gap_does_not_allocate_unbounded_silence() -> None:
    rx = hr.HeadAudioReceiver(max_gap_frames=50)
    payload = struct.pack("<h", 9) * FRAME_SAMPLES
    rx.handle_packet(hr.encode_frame(0, payload))
    rx.handle_packet(hr.encode_frame(2_000_000_000, payload))
    assert rx.summary()["frames_out_of_order"] == 0
    assert len(rx.pcm_bytes()) == 2 * FRAME_SAMPLES * 2
    assert rx.summary()["gaps_not_filled"] == 1


def test_no_zero_fill_option() -> None:
    frames = hr.frames_from_pcm(ramp_pcm(5))
    rx = hr.HeadAudioReceiver(zero_fill=False)
    for i, f in enumerate(frames):
        if i != 2:
            rx.handle_packet(f)
    assert frame_values(rx.pcm_bytes()) == [1, 2, 4, 5]
    assert rx.summary()["frames_dropped"] == 1


def test_duplicate_and_out_of_order() -> None:
    frames = hr.frames_from_pcm(ramp_pcm(6))
    rx = hr.HeadAudioReceiver()
    order = [0, 1, 1, 3, 2, 4, 0, 5]
    outcomes = [rx.handle_packet(frames[i]) for i in order]
    assert outcomes == [
        "accepted",
        "accepted",
        "duplicate",
        "accepted_after_gap",
        "out_of_order",
        "accepted",
        "duplicate",
        "end_of_stream",
    ]
    assert frame_values(rx.pcm_bytes()) == [1, 2, 0, 4, 5, 6]
    s = rx.summary()
    assert s["frames_duplicate"] == 2
    assert s["frames_out_of_order"] == 1
    assert s["frames_dropped"] == 1
    assert s["frames_received"] == 5


def test_sequence_wraparound() -> None:
    payload = struct.pack("<h", 3) * 4
    rx = hr.HeadAudioReceiver()
    start = 0xFFFFFFFE
    for offset in range(4):
        rx.handle_packet(hr.encode_frame(start + offset, payload))
    assert rx.summary()["frames_received"] == 4
    assert rx.summary()["frames_dropped"] == 0
    assert hr.seq_distance(1, 0xFFFFFFFF) == 2
    assert hr.seq_distance(0xFFFFFFFF, 1) == -2


def test_duration_cap_bounds_output() -> None:
    frames = hr.frames_from_pcm(ramp_pcm(100))  # 2 s
    rx = hr.HeadAudioReceiver(max_duration_s=0.5)
    for f in frames:
        rx.handle_packet(f)
        if rx.finished:
            break
    assert rx.stats.duration_limit_reached
    assert len(rx.pcm_bytes()) == int(0.5 * 16000) * 2


def test_invalid_limits_rejected() -> None:
    with pytest.raises(ValueError):
        hr.HeadAudioReceiver(max_gap_frames=-1)
    with pytest.raises(ValueError):
        hr.HeadAudioReceiver(max_duration_s=0)


# --------------------------------------------------------------------------- UDP loopback


class Loopback:
    def __init__(self, receiver: hr.HeadAudioReceiver, **kwargs) -> None:
        self.receiver = receiver
        self.kwargs = kwargs
        self.ready = threading.Event()
        self.port = 0
        self.result: hr.ListenResult | None = None

    def _bound(self, port: int) -> None:
        self.port = port
        self.ready.set()

    def __enter__(self) -> Loopback:
        def run() -> None:
            self.result = hr.listen_udp(self.receiver, port=0, on_bound=self._bound, **self.kwargs)

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        assert self.ready.wait(5.0)
        return self

    def send(self, packets: list[bytes]) -> None:
        hr.send_frames_udp(packets, "127.0.0.1", self.port, interval_s=0.001)

    def __exit__(self, *exc: object) -> None:
        self.thread.join(20.0)
        assert not self.thread.is_alive()


def test_udp_loopback_to_audio_pipeline_vad_and_mock_asr(tmp_path: Path) -> None:
    pcm = tone_pcm(2.0)
    frames = hr.frames_from_pcm(pcm)
    packets = list(frames[:25]) + [frames[26]] + [frames[25]] + frames[27:60] + [frames[60]] + frames[60:]
    corrupt = bytearray(frames[70])
    corrupt[-2] ^= 0x55
    packets.insert(75, bytes(corrupt))

    rx = hr.HeadAudioReceiver()
    with Loopback(rx, idle_timeout_s=3.0, overall_timeout_s=15.0) as lb:
        assert lb.port != 0
        lb.send(packets)
    assert lb.result is not None and lb.result.stop_reason == "end_of_stream"

    wav_path = tmp_path / "head_capture.wav"
    rx.write_wav(wav_path)
    summary = rx.summary(wav_path)
    assert summary["frames_dropped"] == 1  # frame 25 arrived late after 26
    assert summary["frames_out_of_order"] == 1
    assert summary["frames_duplicate"] == 1
    assert summary["crc_errors"] == 1
    assert summary["duration_sec"] == 2.0

    # The exact WAV written by the receiver is loaded by the Sprint 7 pipeline.
    items = ap.WavReplaySource([wav_path]).items()
    assert len(items) == 1 and items[0].clip is not None
    clip = items[0].clip
    assert clip.sample_rate == 16000
    assert clip.duration_s == pytest.approx(2.0)
    analysis = ap.analyze_clip(clip)
    assert analysis.has_speech
    assert analysis.speech_s > 0.8

    fixture = tmp_path / "fixture.json"
    fixture.write_text(json.dumps({"transcripts": {"head_capture.wav": {"speaker_id": "b", "text": "旅行が好きです"}}}))
    asr = ap.MockAsrAdapter(ap.load_fixture(fixture))
    transcript = asr.transcribe(items[0])
    assert (transcript.speaker_id, transcript.text) == ("b", "旅行が好きです")
    assert transcript.to_utterance_payload()["is_final"] is True


def test_udp_idle_timeout_without_end_flag() -> None:
    frames = hr.frames_from_pcm(ramp_pcm(3), end_flag=False)
    rx = hr.HeadAudioReceiver()
    with Loopback(rx, idle_timeout_s=0.3, overall_timeout_s=10.0) as lb:
        lb.send(frames)
    assert lb.result is not None and lb.result.stop_reason == "idle_timeout"
    assert rx.pcm_bytes() == ramp_pcm(3)


def test_cli_sender_and_receiver_round_trip(tmp_path: Path) -> None:
    pcm = tone_pcm(1.0)
    src = tmp_path / "src.wav"
    hr.write_wav_pcm(src, pcm)
    out = tmp_path / "recv.wav"
    rx_proc = subprocess.Popen(
        [sys.executable, str(RECEIVER), "--port", "0", "--print-port", "--output", str(out), "--idle-timeout", "3"],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        line = rx_proc.stderr.readline().strip()
        port = int(line.rsplit(":", 1)[1])
        send = subprocess.run(
            [sys.executable, str(RECEIVER), "--send-wav", str(src), "--target-port", str(port)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert send.returncode == 0, send.stderr
        stdout, stderr = rx_proc.communicate(timeout=30)
    finally:
        if rx_proc.poll() is None:
            rx_proc.kill()
    assert rx_proc.returncode == 0, stderr
    summary = json.loads(stdout)
    assert summary["frames_received"] == 50
    assert summary["frames_dropped"] == 0
    assert summary["stop_reason"] == "end_of_stream"
    assert summary["wav_path"] == str(out)
    assert wav_pcm(out) == pcm
    items = ap.WavReplaySource([out]).items()
    assert items[0].clip is not None and items[0].clip.duration_s == pytest.approx(1.0)


def test_cli_self_test_passes_and_cleans_up() -> None:
    before = set(Path(tempfile_dir()).glob("aida-head-audio-selftest-*"))
    proc = subprocess.run(
        [sys.executable, str(RECEIVER), "--self-test"], cwd=ROOT, capture_output=True, text=True, timeout=60, check=False
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = json.loads(proc.stdout)
    assert report["self_test"] == "PASS"
    assert all(report["checks"].values())
    after = set(Path(tempfile_dir()).glob("aida-head-audio-selftest-*"))
    assert after == before


def tempfile_dir() -> str:
    import tempfile

    return tempfile.gettempdir()


def test_cli_requires_output() -> None:
    proc = subprocess.run(
        [sys.executable, str(RECEIVER), "--port", "0"], cwd=ROOT, capture_output=True, text=True, timeout=30, check=False
    )
    assert proc.returncode == 2
    assert "--output" in proc.stderr


def test_cli_rejects_non_pcm_sender_input(tmp_path: Path) -> None:
    bad = tmp_path / "bad.wav"
    with wave.open(str(bad), "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(bytes(400))
    proc = subprocess.run(
        [sys.executable, str(RECEIVER), "--send-wav", str(bad)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 2

