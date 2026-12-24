from __future__ import annotations

import io
import json
import math
import os
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import wave
from array import array
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import aida_asr_adapters as asr  # noqa: E402
import aida_audio_pipeline as pipeline  # noqa: E402
import aida_body_speaker_sink as body_sink  # noqa: E402
import aida_tts_synthesizers as tts  # noqa: E402

SECRET = "unit-test-placeholder-key-not-real"


def make_wav(
    rate: int = 16000,
    channels: int = 1,
    duration_s: float = 0.5,
    freq: float = 440.0,
    width: int = 2,
    pad_s: float = 0.0,
) -> bytes:
    """Sine tone; pad_s adds leading/trailing silence (needed for the energy VAD)."""
    count = int(rate * duration_s)
    pad = int(rate * pad_s)
    values = array("h", [0] * (pad * channels))
    for i in range(count):
        v = int(0.3 * 32767 * math.sin(2 * math.pi * freq * i / rate))
        values.extend([v] * channels)
    if sys.byteorder != "little":
        values.byteswap()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(width)
        handle.setframerate(rate)
        values.extend([0] * (pad * channels))
        handle.writeframes(bytes((count + 2 * pad) * channels) if width == 1 else values.tobytes())
    return buf.getvalue()


def wav_info(data: bytes) -> tuple[int, int, int, int]:
    with wave.open(io.BytesIO(data), "rb") as handle:
        return handle.getframerate(), handle.getnchannels(), handle.getsampwidth(), handle.getnframes()


class Recorder:
    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.responses: list[tuple[int, bytes, str]] = []
        self.delay_s = 0.0
        self.url = ""


def make_server(recorder: Recorder) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            return

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length)
            recorder.requests.append(
                {"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body}
            )
            if recorder.delay_s:
                time.sleep(recorder.delay_s)
            status, payload, ctype = (
                recorder.responses.pop(0) if recorder.responses else (200, b'{"text":"ok"}', "application/json")
            )
            try:
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError):
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def http_server():
    recorder = Recorder()
    server = make_server(recorder)
    recorder.url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        yield recorder
    finally:
        server.shutdown()
        server.server_close()


def closed_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def clip_item(key: str = "clip.wav", duration_s: float = 0.5) -> pipeline.SourceItem:
    samples = pipeline.synth_samples(duration_s, kind="tone")
    return pipeline.SourceItem(key=key, clip=pipeline.AudioClip(key=key, samples=samples))


def parse_multipart(body: bytes, content_type: str) -> dict[str, bytes]:
    boundary = content_type.split("boundary=", 1)[1].encode()
    parts: dict[str, bytes] = {}
    for part in body.split(b"--" + boundary):
        head, sep, data = part.partition(b"\r\n\r\n")
        if not sep or b"name=" not in head:
            continue
        name = head.split(b'name="', 1)[1].split(b'"', 1)[0].decode()
        parts[name] = data[:-2] if data.endswith(b"\r\n") else data
    return parts


# ------------------------------------------------------------------ ASR: OpenAI


def test_openai_asr_uploads_wav_multipart_and_parses_text(http_server, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    http_server.responses.append((200, json.dumps({"text": " こんにちは "}).encode(), "application/json"))
    engine = asr.OpenAiWhisperAsrEngine(url=f"{http_server.url}/v1/audio/transcriptions", model="whisper-1")
    transcript = engine.transcribe(clip_item())
    assert transcript.text == "こんにちは"
    assert transcript.speaker_id == "a"
    req = http_server.requests[0]
    assert req["headers"]["authorization"] == f"Bearer {SECRET}"
    parts = parse_multipart(req["body"], req["headers"]["content-type"])
    assert parts["model"] == b"whisper-1"
    assert parts["language"] == b"ja"
    assert parts["response_format"] == b"json"
    assert wav_info(parts["file"]) == (16000, 1, 2, 8000)


def test_openai_asr_default_endpoint_and_model():
    engine = asr.OpenAiWhisperAsrEngine()
    assert engine.url == "https://api.openai.com/v1/audio/transcriptions"
    assert engine.model == "gpt-4o-mini-transcribe"
    assert engine.language == "ja"


def test_openai_asr_missing_key_errors_without_request(http_server, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    engine = asr.OpenAiWhisperAsrEngine(url=http_server.url)
    with pytest.raises(pipeline.AsrError, match="OPENAI_API_KEY"):
        engine.transcribe(clip_item())
    assert http_server.requests == []


def test_openai_asr_http_error_does_not_leak_key(http_server, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    http_server.responses.append((401, json.dumps({"error": f"bad key {SECRET}"}).encode(), "application/json"))
    engine = asr.OpenAiWhisperAsrEngine(url=http_server.url)
    with pytest.raises(pipeline.AsrError) as info:
        engine.transcribe(clip_item())
    assert "HTTP 401" in str(info.value)
    assert SECRET not in str(info.value)
    assert SECRET not in repr(info.value)


def test_openai_asr_timeout(http_server, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    http_server.delay_s = 1.0
    engine = asr.OpenAiWhisperAsrEngine(url=http_server.url, timeout_s=0.2)
    with pytest.raises(pipeline.AsrError, match="timed out"):
        engine.transcribe(clip_item())


def test_asr_connection_refused():
    engine = asr.HttpJsonAsrEngine(f"http://127.0.0.1:{closed_port()}/inference", timeout_s=2.0)
    with pytest.raises(pipeline.AsrError, match="connection failed"):
        engine.transcribe(clip_item())


def test_asr_rejects_non_http_url():
    with pytest.raises(pipeline.AsrError):
        asr.HttpJsonAsrEngine("file:///etc/passwd")


def test_asr_scripted_turn_passes_text_through_without_network():
    engine = asr.HttpJsonAsrEngine(f"http://127.0.0.1:{closed_port()}/inference")
    item = pipeline.SourceItem(key="turn-1", speaker_id="b", text="こんにちは")
    transcript = engine.transcribe(item)
    assert (transcript.speaker_id, transcript.text) == ("b", "こんにちは")
    assert engine.requests == 0


# ------------------------------------------------------------------ ASR: HTTP JSON


def test_http_json_asr_multipart(http_server):
    http_server.responses.append((200, json.dumps({"text": "はい", "confidence": 0.8}).encode(), "application/json"))
    engine = asr.HttpJsonAsrEngine(f"{http_server.url}/inference")
    transcript = engine.transcribe(clip_item())
    assert transcript.text == "はい"
    assert transcript.confidence == pytest.approx(0.8)
    req = http_server.requests[0]
    assert req["path"] == "/inference"
    parts = parse_multipart(req["body"], req["headers"]["content-type"])
    assert wav_info(parts["file"])[:3] == (16000, 1, 2)
    assert parts["language"] == b"ja"


def test_http_json_asr_raw_upload(http_server):
    engine = asr.HttpJsonAsrEngine(http_server.url, upload="raw")
    assert engine.transcribe(clip_item()).text == "ok"
    req = http_server.requests[0]
    assert req["headers"]["content-type"] == "audio/wav"
    assert wav_info(req["body"])[:3] == (16000, 1, 2)


@pytest.mark.parametrize(
    ("payload", "match"),
    [
        (b"not json", "non-JSON"),
        (b"[1, 2]", "not an object"),
        (b'{"result": "x"}', "no text"),
    ],
)
def test_http_json_asr_bad_responses(http_server, payload, match):
    http_server.responses.append((200, payload, "application/json"))
    with pytest.raises(pipeline.AsrError, match=match):
        asr.HttpJsonAsrEngine(http_server.url).transcribe(clip_item())


def test_http_json_asr_server_error(http_server):
    http_server.responses.append((503, b"busy", "text/plain"))
    with pytest.raises(pipeline.AsrError, match="HTTP 503"):
        asr.HttpJsonAsrEngine(http_server.url).transcribe(clip_item())


def test_make_asr_adapter_modes():
    assert isinstance(asr.make_asr_adapter("mock"), pipeline.MockAsrAdapter)
    assert isinstance(asr.make_asr_adapter("openai"), asr.OpenAiWhisperAsrEngine)
    assert isinstance(asr.make_asr_adapter("http", url="http://127.0.0.1:1/x"), asr.HttpJsonAsrEngine)
    with pytest.raises(pipeline.AsrError, match="--asr-url"):
        asr.make_asr_adapter("http")


# ------------------------------------------------------------------ TTS conversion


def samples_of(pcm: bytes) -> list[int]:
    return list(struct.unpack(f"<{len(pcm) // 2}h", pcm))


def test_resample_linear_halves_length_and_keeps_values():
    src = [0, 100, 200, 300, 400, 500, 600, 700]
    out = tts.resample_linear(src, 32000, 16000)
    assert out == [0, 200, 400, 600]
    assert tts.resample_linear(src, 16000, 16000) == src


def test_resample_24k_to_16k_preserves_sine_shape():
    src = [int(10000 * math.sin(2 * math.pi * 200 * i / 24000)) for i in range(24000)]
    out = tts.resample_linear(src, 24000, 16000)
    assert len(out) == 16000
    ref = [int(10000 * math.sin(2 * math.pi * 200 * i / 16000)) for i in range(16000)]
    assert max(abs(a - b) for a, b in zip(out[10:-10], ref[10:-10], strict=True)) < 50


def test_wav_downmix_and_resample_stereo_24k():
    pcm = tts.wav_to_pcm16_mono_16k(make_wav(24000, channels=2, duration_s=1.0))
    assert abs(len(pcm) // 2 - 16000) <= 1
    assert max(samples_of(pcm)) > 8000  # downmix keeps the signal, not silence


def test_wav_conversion_rejects_garbage_and_8bit():
    with pytest.raises(tts.TtsSynthesisError):
        tts.wav_to_pcm16_mono_16k(b"RIFFnope")
    with pytest.raises(tts.TtsSynthesisError, match="8-bit"):
        tts.wav_to_pcm16_mono_16k(make_wav(width=1))


# ------------------------------------------------------------------ TTS: VOICEVOX


def voicevox_responder(recorder: Recorder, *, rate: int = 24000, channels: int = 1, duration_s: float = 0.8) -> None:
    query = json.dumps({"accent_phrases": [], "outputSamplingRate": 24000}).encode()
    recorder.responses.append((200, query, "application/json"))
    recorder.responses.append((200, make_wav(rate, channels, duration_s), "audio/wav"))


def test_voicevox_two_step_synthesis(http_server):
    voicevox_responder(http_server, rate=24000, channels=2)
    synth = tts.VoicevoxTtsSynthesizer(http_server.url, speaker=3)
    pcm = synth.synthesize("こんにちは")
    assert abs(len(pcm) // 2 - int(0.8 * 16000)) <= 2
    q, s = http_server.requests
    parsed = urllib.parse.urlsplit(q["path"])
    assert parsed.path == "/audio_query"
    params = urllib.parse.parse_qs(parsed.query)
    assert params["text"] == ["こんにちは"] and params["speaker"] == ["3"]
    parsed_s = urllib.parse.urlsplit(s["path"])
    assert parsed_s.path == "/synthesis"
    assert urllib.parse.parse_qs(parsed_s.query)["speaker"] == ["3"]
    sent_query = json.loads(s["body"])
    assert sent_query["outputSamplingRate"] == 16000 and sent_query["outputStereo"] is False


def test_voicevox_http_error(http_server):
    http_server.responses.append((500, b"boom", "text/plain"))
    with pytest.raises(tts.TtsSynthesisError, match="HTTP 500"):
        tts.VoicevoxTtsSynthesizer(http_server.url).synthesize("やあ")


def test_voicevox_bad_query_json(http_server):
    http_server.responses.append((200, b"nope", "application/json"))
    with pytest.raises(tts.TtsSynthesisError, match="non-JSON"):
        tts.VoicevoxTtsSynthesizer(http_server.url).synthesize("やあ")


def test_voicevox_timeout(http_server):
    http_server.delay_s = 1.0
    with pytest.raises(tts.TtsSynthesisError, match="timed out"):
        tts.VoicevoxTtsSynthesizer(http_server.url, timeout_s=0.2).synthesize("やあ")


def test_voicevox_connection_refused():
    with pytest.raises(tts.TtsSynthesisError, match="connection failed"):
        tts.VoicevoxTtsSynthesizer(f"http://127.0.0.1:{closed_port()}", timeout_s=2.0).synthesize("やあ")


def test_synthesizer_rejects_empty_text(http_server):
    with pytest.raises(tts.TtsSynthesisError, match="empty text"):
        tts.VoicevoxTtsSynthesizer(http_server.url).synthesize("   ")


# ------------------------------------------------------------------ TTS: OpenAI


def test_openai_tts_wav_request(http_server, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    http_server.responses.append((200, make_wav(24000, 1, 0.5), "audio/wav"))
    synth = tts.OpenAiTtsSynthesizer(url=http_server.url, model="gpt-4o-mini-tts", voice="nova")
    pcm = synth.synthesize("こんにちは")
    assert abs(len(pcm) // 2 - 8000) <= 2
    req = http_server.requests[0]
    assert req["headers"]["authorization"] == f"Bearer {SECRET}"
    payload = json.loads(req["body"])
    assert payload == {"model": "gpt-4o-mini-tts", "input": "こんにちは", "voice": "nova", "response_format": "wav"}


def test_openai_tts_pcm_format_assumes_24k(http_server, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    raw = array("h", [int(5000 * math.sin(i / 10)) for i in range(24000)]).tobytes()
    http_server.responses.append((200, raw, "audio/pcm"))
    pcm = tts.OpenAiTtsSynthesizer(url=http_server.url, response_format="pcm").synthesize("やあ")
    assert abs(len(pcm) // 2 - 16000) <= 1
    assert json.loads(http_server.requests[0]["body"])["response_format"] == "pcm"


def test_openai_tts_missing_key(http_server, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(tts.TtsSynthesisError, match="OPENAI_API_KEY"):
        tts.OpenAiTtsSynthesizer(url=http_server.url).synthesize("やあ")
    assert http_server.requests == []


def test_openai_tts_error_does_not_leak_key(http_server, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    http_server.responses.append((403, f"forbidden {SECRET}".encode(), "text/plain"))
    with pytest.raises(tts.TtsSynthesisError) as info:
        tts.OpenAiTtsSynthesizer(url=http_server.url).synthesize("やあ")
    assert "HTTP 403" in str(info.value)
    assert SECRET not in str(info.value)


def test_openai_tts_rejects_unsupported_format():
    with pytest.raises(tts.TtsSynthesisError, match="unsupported"):
        tts.OpenAiTtsSynthesizer(response_format="mp3")


def test_make_tts_synthesizer():
    assert tts.make_tts_synthesizer("fallback") is None
    assert isinstance(tts.make_tts_synthesizer("voicevox"), tts.VoicevoxTtsSynthesizer)
    assert isinstance(tts.make_tts_synthesizer("openai"), tts.OpenAiTtsSynthesizer)
    with pytest.raises(tts.TtsSynthesisError):
        tts.make_tts_synthesizer("other")


# ------------------------------------------------------------------ BodySpeakerTtsSink integration


class FakeSynth:
    name = "fake"

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[str] = []

    def synthesize(self, text: str, *, language: str = "ja") -> bytes:
        self.calls.append(text)
        if self.fail:
            raise tts.TtsSynthesisError("down")
        return body_sink.tone_pcm(0.1, frequency_hz=660.0)


def _speak_and_source(sink) -> str:
    sink.speak("テスト", language="ja", duration_s=0.3, decision_id="d1")
    sink.wait(timeout_s=5.0)
    return sink.events[0]["source"]


def test_sink_uses_synthesizer_and_falls_back_on_error():
    receiver = body_sink._loopback_receiver()
    port = receiver.getsockname()[1]
    fake = FakeSynth()
    sink = body_sink.BodySpeakerTtsSink("127.0.0.1", port, pace=False, synthesizer=fake)
    try:
        assert _speak_and_source(sink) == "synthesizer:fake"
    finally:
        sink.close()
    assert fake.calls == ["テスト"]

    failing = FakeSynth(fail=True)
    sink = body_sink.BodySpeakerTtsSink("127.0.0.1", port, pace=False, synthesizer=failing)
    try:
        assert _speak_and_source(sink) == "tone-fallback"
    finally:
        sink.close()
        receiver.close()
    assert sink.stats.synthesizer_errors == 1
    assert sink.stats.synthesis_fallbacks == 1


def test_sink_default_without_synthesizer_is_unchanged():
    sink = body_sink.BodySpeakerTtsSink("127.0.0.1", 9, pace=False)
    try:
        assert sink.synthesizer is None
        pcm, source = sink.resolve_pcm("x", 0.2, None, 1)
        assert source == "tone-fallback"
        assert pcm == body_sink.tone_pcm(0.2)
    finally:
        sink.close()


def test_sink_wav_dir_takes_precedence_over_synthesizer(tmp_path):
    (tmp_path / "d1.wav").write_bytes(make_wav(16000, 1, 0.2))
    fake = FakeSynth()
    sink = body_sink.BodySpeakerTtsSink("127.0.0.1", 9, pace=False, wav_dir=tmp_path, synthesizer=fake)
    try:
        _, source = sink.resolve_pcm("x", 0.2, "d1", 1)
    finally:
        sink.close()
    assert source == "wav:d1.wav"
    assert fake.calls == []


# ------------------------------------------------------------------ CLI integration


def run_pipeline_cli(*args: str, env_extra: dict | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.pop("OPENAI_API_KEY", None)
    env.update(env_extra or {})
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "aida_audio_pipeline.py"), *args],
        capture_output=True,
        text=True,
        timeout=120,
        cwd=ROOT,
        env=env,
        check=False,
    )


def test_cli_mock_default_still_requires_fixture(tmp_path):
    wav = tmp_path / "a.wav"
    wav.write_bytes(make_wav())
    done = run_pipeline_cli("--wav", str(wav))
    assert done.returncode == 2
    assert "--wav requires --fixture" in done.stderr
    done = run_pipeline_cli("--turn", "a:こんにちは")
    assert done.returncode == 0, done.stderr
    assert "utterance a: こんにちは" in done.stdout


def test_cli_http_asr_transcribes_wav_without_fixture(tmp_path, http_server):
    wav = tmp_path / "a.wav"
    wav.write_bytes(make_wav(duration_s=0.8, pad_s=0.3))
    http_server.responses.append((200, json.dumps({"text": "はじめまして"}).encode(), "application/json"))
    done = run_pipeline_cli("--wav", str(wav), "--asr-mode", "http", "--asr-url", f"{http_server.url}/inference")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "utterance a: はじめまして" in done.stdout
    assert "transcripts=1" in done.stdout


def test_cli_http_asr_requires_url():
    done = run_pipeline_cli("--turn", "a:x", "--asr-mode", "http")
    assert done.returncode == 2
    assert "--asr-url" in done.stderr


def test_cli_openai_asr_missing_key_reports_env_name(tmp_path, http_server):
    wav = tmp_path / "a.wav"
    wav.write_bytes(make_wav(pad_s=0.3))
    done = run_pipeline_cli("--wav", str(wav), "--asr-mode", "openai", "--asr-url", http_server.url)
    assert done.returncode == 2
    assert "OPENAI_API_KEY" in done.stderr


def test_cli_body_udp_voicevox_engine(http_server):
    voicevox_responder(http_server, rate=24000, channels=1, duration_s=0.3)
    receiver = body_sink._loopback_receiver()
    port = receiver.getsockname()[1]
    try:
        done = run_pipeline_cli(
            "--turn", "a:こんにちは", "--decide", "--tts-mode", "body-udp",
            "--body-tts-port", str(port), "--body-tts-engine", "voicevox", "--voicevox-url", http_server.url,
        )
        frames = body_sink._collect(receiver, idle_s=0.3, max_s=5.0)
    finally:
        receiver.close()
    assert done.returncode == 0, done.stdout + done.stderr
    assert len(http_server.requests) == 2
    pcm = [f for f in frames if f.type == body_sink.TYPE_PCM]
    # The CLI closes the sink when it exits, which sends STOP for speech still playing.
    assert pcm and frames[0].type == body_sink.TYPE_START
    assert len(pcm) >= 1


def test_cli_body_tts_engine_requires_body_udp():
    done = run_pipeline_cli("--turn", "a:x", "--body-tts-engine", "voicevox")
    assert done.returncode == 2
    assert "body-udp" in done.stderr


def test_cli_help_lists_new_flags():
    done = run_pipeline_cli("--help")
    assert done.returncode == 0
    for flag in (
        "--asr-mode", "--asr-url", "--asr-model", "--asr-language", "--asr-timeout-s",
        "--body-tts-engine", "--voicevox-url", "--voicevox-speaker", "--openai-tts-model",
        "--openai-tts-voice", "--tts-timeout-s",
    ):
        assert flag in done.stdout
