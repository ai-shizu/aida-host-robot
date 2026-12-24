from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import aida_audio_pipeline as ap  # noqa: E402
from scripts.aida_mock_ws_server import MockDecisionServer, MockWsBehavior  # noqa: E402

PIPELINE = ROOT / "scripts" / "aida_audio_pipeline.py"
RUNNER = ROOT / "scripts" / "aida_demo_runner.py"
TOKEN = "local-test-operator-token"


def write_pcm(
    path: Path,
    samples: list[int] | tuple[int, ...],
    *,
    rate: int = 16000,
    channels: int = 1,
    width: int = 2,
) -> Path:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(width)
        handle.setframerate(rate)
        if width == 2:
            data = struct.pack(f"<{len(samples)}h", *samples)
        else:
            data = bytes(len(samples) * width)
        if channels == 2:
            data = b"".join(data[i : i + width] * 2 for i in range(0, len(data), width))
        handle.writeframes(data)
    return path


def tone_with_silence(path: Path, **kwargs: Any) -> Path:
    silence = ap.synth_samples(0.5, kind="silence")
    tone = ap.synth_samples(1.0, kind="tone", amplitude=0.4)
    return write_pcm(path, [*silence, *tone, *silence], **kwargs)


def run_cli(script: Path, *args: str, env_token: str | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env.pop("AIDA_API_TOKEN", None)
    if env_token is not None:
        env["AIDA_API_TOKEN"] = env_token
    return subprocess.run(
        [sys.executable, str(script), *args], capture_output=True, text=True, cwd=ROOT, env=env, timeout=90, check=False
    )


# ------------------------------------------------------------------ WAV validation


def test_valid_16k_mono_16bit_wav_passes(tmp_path: Path) -> None:
    path = tone_with_silence(tmp_path / "ok.wav")
    clip = ap.read_wav_clip(path)
    assert clip.sample_rate == 16000
    assert clip.duration_s == pytest.approx(2.0)
    assert clip.key == "ok.wav"


@pytest.mark.parametrize(
    ("kwargs", "needle"),
    [
        ({"rate": 8000}, "sample rate"),
        ({"rate": 44100}, "sample rate"),
        ({"channels": 2}, "mono"),
        ({"width": 1}, "16-bit"),
    ],
)
def test_bad_wav_format_is_rejected(tmp_path: Path, kwargs: dict[str, int], needle: str) -> None:
    path = write_pcm(tmp_path / "bad.wav", ap.synth_samples(0.5), **kwargs)
    with pytest.raises(ap.AudioInputError, match=needle):
        ap.read_wav_clip(path)


def test_non_wav_empty_and_too_long_are_rejected(tmp_path: Path) -> None:
    junk = tmp_path / "junk.wav"
    junk.write_bytes(b"not a wav file at all")
    with pytest.raises(ap.AudioInputError, match="not a readable"):
        ap.read_wav_clip(junk)
    empty = write_pcm(tmp_path / "empty.wav", [])
    with pytest.raises(ap.AudioInputError, match="duration"):
        ap.read_wav_clip(empty)
    long = write_pcm(tmp_path / "long.wav", ap.synth_samples(3.0))
    with pytest.raises(ap.AudioInputError, match="exceeds"):
        ap.read_wav_clip(long, max_duration_s=2.0)


# ------------------------------------------------------------------ RMS / VAD


def test_silence_has_low_rms_and_no_speech_segments() -> None:
    clip = ap.AudioClip("silence", ap.synth_samples(1.0, kind="silence"))
    analysis = ap.analyze_clip(clip)
    assert analysis.rms == 0.0
    assert not analysis.has_speech
    assert analysis.segments == ()


def test_tone_between_silence_is_detected_as_one_speech_segment() -> None:
    samples = [
        *ap.synth_samples(0.5, kind="silence"),
        *ap.synth_samples(1.0, kind="tone", amplitude=0.4),
        *ap.synth_samples(0.5, kind="silence"),
    ]
    analysis = ap.analyze_clip(ap.AudioClip("tone", tuple(samples)))
    assert analysis.has_speech
    assert len(analysis.segments) == 1
    segment = analysis.segments[0]
    assert segment.start_s == pytest.approx(0.5, abs=0.05)
    assert segment.end_s == pytest.approx(1.5, abs=0.05)
    assert analysis.rms > 0.1
    assert analysis.peak == pytest.approx(0.4, abs=0.01)


def test_two_tones_separated_by_silence_give_two_segments() -> None:
    tone = ap.synth_samples(0.6, kind="tone", amplitude=0.3)
    silence = ap.synth_samples(0.6, kind="silence")
    analysis = ap.analyze_clip(ap.AudioClip("two", tuple([*silence, *tone, *silence, *tone, *silence])))
    assert len(analysis.segments) == 2


def test_quiet_noise_below_threshold_is_not_speech() -> None:
    clip = ap.AudioClip("quiet", ap.synth_samples(1.0, kind="tone", amplitude=0.005))
    assert not ap.analyze_clip(clip).has_speech


# ------------------------------------------------------------------ ASR / fixture


def test_mock_asr_maps_fixture_by_name_and_stem(tmp_path: Path) -> None:
    fixture_path = tmp_path / "fixture.json"
    fixture_path.write_text(
        json.dumps({"transcripts": {"a1.wav": {"speaker_id": "a", "text": "こんにちは"}, "b1": {"text": "どうも"}}})
    )
    asr = ap.MockAsrAdapter(ap.load_fixture(fixture_path))
    assert asr.transcribe(ap.SourceItem("a1.wav")).speaker_id == "a"
    assert asr.transcribe(ap.SourceItem("b1.wav")).text == "どうも"
    with pytest.raises(ap.AsrError):
        asr.transcribe(ap.SourceItem("missing.wav"))


def test_fixture_validation(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"x.wav": {"speaker_id": "a"}}))
    with pytest.raises(ap.AudioInputError):
        ap.load_fixture(bad)
    bad.write_text("[1, 2]")
    with pytest.raises(ap.AudioInputError):
        ap.load_fixture(bad)


def test_scripted_source_transcript_payload_matches_utterance_schema() -> None:
    items = ap.ScriptedTurnSource([("b", "珈琲が好きです")]).items()
    transcript = ap.MockAsrAdapter().transcribe(items[0])
    assert transcript.to_utterance_payload() == {
        "speaker_id": "b",
        "text": "珈琲が好きです",
        "confidence": 1.0,
        "is_final": True,
    }


# ------------------------------------------------------------------ decision speech extraction


def final_message(decision_id: str, text: str | None, duration_ms: int = 200) -> dict[str, Any]:
    tts = None
    speech = None
    if text is not None:
        speech = {"text": text, "rate": 1.0, "volume": "normal", "tone": "warm"}
        tts = {"type": "tts.speak", "text": text, "voice": {"volume": "normal", "gain": 0.8, "rate": 1.0}}
    return {
        "type": "decision",
        "decision": {
            "decision_id": decision_id,
            "session_id": "s",
            "mode": "topic_supply",
            "should_intervene": text is not None,
            "speech": speech,
            "tts": tts,
            "motions": [{"action": "nod", "duration_ms": duration_ms}],
            "remaining_motions": [{"action": "nod", "duration_ms": duration_ms}],
        },
    }


def reaction_message(decision_id: str, duration_ms: int = 200) -> dict[str, Any]:
    return {
        "type": "decision.reaction",
        "reaction": {
            "decision_id": decision_id,
            "session_id": "s",
            "mode": "topic_supply",
            "motions": [{"action": "nod", "duration_ms": duration_ms}],
        },
    }


def test_extract_tts_from_http_decision_ws_message_and_stream() -> None:
    final = final_message("d1", "こんにちは")
    assert ap.extract_tts_command(final["decision"])["text"] == "こんにちは"
    assert ap.extract_tts_command(final)["type"] == "tts.speak"
    assert ap.extract_tts_command([reaction_message("d1"), final])["text"] == "こんにちは"
    assert ap.extract_tts_command(reaction_message("d1")) is None
    assert ap.extract_tts_command(final_message("d2", None)) is None
    speech_only = {"mode": "x", "speech": {"text": "やあ", "rate": 1.0}}
    assert ap.extract_tts_command(speech_only)["text"] == "やあ"
    assert ap.decision_id_of([reaction_message("d1"), final]) == "d1"


# ------------------------------------------------------------------ TTS sinks / controller


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_mock_sink_records_speech_completion_and_cancel() -> None:
    clock = FakeClock()
    sink = ap.MockTtsSink(clock)
    sink.speak("あいうえお", language="ja", duration_s=1.0, decision_id="d1")
    assert sink.is_active()
    clock.now = 1.5
    assert not sink.is_active()
    assert [e.kind for e in sink.events] == ["speak", "complete"]
    sink.speak("かきくけこ", language="ja", duration_s=2.0, decision_id="d2")
    assert sink.cancel("test")
    assert not sink.cancel("again")
    assert sink.events[-1].kind == "cancel" and sink.events[-1].reason == "test"
    assert sink.spoken == ["あいうえお", "かきくけこ"]


def test_null_sink_is_inert() -> None:
    sink = ap.NullTtsSink()
    sink.speak("x", language="ja", duration_s=1.0, decision_id=None)
    assert not sink.is_active()
    assert not sink.cancel("r")


def test_reaction_preemption_cancels_previous_decision_speech_only() -> None:
    clock = FakeClock()
    sink = ap.MockTtsSink(clock)
    controller = ap.TtsController(sink)
    controller.on_decision(final_message("d1", "ながいながいはなしをします"))
    controller.on_reaction("d1")  # same decision: keep talking
    assert sink.is_active()
    controller.on_reaction("d2")  # new decision preempts
    assert not sink.is_active()
    assert sink.events[-1].kind == "cancel"
    assert "preempted by decision.reaction d2" in sink.events[-1].reason
    assert controller.cancelled == 1


def test_safety_stop_cancels_active_tts() -> None:
    sink = ap.MockTtsSink(FakeClock())
    controller = ap.TtsController(sink)
    controller.on_decision(final_message("d1", "ながいながいはなしをします"))
    controller.on_safety_stop("websocket disconnected")
    assert not sink.is_active()
    assert sink.events[-1].reason == "safety stop: websocket disconnected"


def test_bound_latch_cancels_and_suppresses_until_cleared() -> None:
    sink = ap.MockTtsSink(FakeClock())
    controller = ap.TtsController(sink)
    controller.on_decision(final_message("d1", "ながいながいはなしをします"))
    controller.on_bound(True)
    assert not sink.is_active()
    assert sink.events[-1].reason == "bound=1 latch"
    assert controller.on_decision(final_message("d2", "つぎのはなし")) is False
    assert controller.suppressed == 1
    controller.on_bound(False)
    assert controller.on_decision(final_message("d3", "もどりました")) is True
    assert sink.spoken[-1] == "もどりました"


def test_command_sink_uses_argument_list_and_cancels(tmp_path: Path) -> None:
    marker = tmp_path / "args.txt"
    script = tmp_path / "fake_tts.sh"
    script.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{marker}"\nsleep 5\n')
    script.chmod(0o755)
    sink = ap.CommandTtsSink([str(script), "-v", "ja"])
    sink.speak("こんにちは; rm -rf /", language="ja", duration_s=1.0, decision_id="d1")
    assert sink.is_active()
    for _ in range(100):
        if marker.exists() and marker.read_text():
            break
        import time

        time.sleep(0.02)
    assert marker.read_text().splitlines() == ["-v", "ja", "こんにちは; rm -rf /"]
    assert sink.cancel("STOP")
    assert not sink.is_active()
    assert sink.cancelled == 1


def test_command_sink_missing_executable_is_input_error() -> None:
    sink = ap.CommandTtsSink(["definitely-not-a-tts-binary-xyz"])
    with pytest.raises(ap.AudioInputError, match="not found"):
        sink.speak("x", language="ja", duration_s=1.0, decision_id=None)


# ------------------------------------------------------------------ pipeline E2E (in-process server)


def test_wav_to_mock_asr_to_in_process_server_decision_to_mock_tts(tmp_path: Path) -> None:
    import secrets

    from fastapi.testclient import TestClient

    from aida_server.api import create_app

    wav_a = tone_with_silence(tmp_path / "a1.wav")
    wav_silent = write_pcm(tmp_path / "silent.wav", ap.synth_samples(1.0, kind="silence"))
    wav_b = tone_with_silence(tmp_path / "b1.wav")
    fixture = {
        "a1.wav": {"speaker_id": "a", "text": "はじめまして、写真と旅行が好きです。"},
        "silent.wav": {"speaker_id": "a", "text": "これは無音なので読まれないはず"},
        "b1.wav": {"speaker_id": "b", "text": "はじめまして、珈琲と旅行が好きです。"},
    }
    token = secrets.token_urlsafe(16)
    headers = {"Authorization": f"Bearer {token}"}
    sink = ap.MockTtsSink(FakeClock())
    controller = ap.TtsController(sink)
    with TestClient(create_app(api_token=token)) as client:
        session_id = client.post(
            "/v1/sessions",
            json={"participants": [{"participant_id": "a", "display_name": "A"}, {"participant_id": "b", "display_name": "B"}]},
            headers=headers,
        ).json()["session_id"]
        ingest = ap.InProcessUtteranceIngest(client, session_id, headers)

        def decide() -> Any:
            return client.post(
                f"/v1/sessions/{session_id}/decision", json={"trigger": "manual", "force": True}, headers=headers
            ).json()

        result = ap.run_pipeline(
            ap.WavReplaySource([wav_a, wav_silent, wav_b]),
            ap.MockAsrAdapter(fixture),
            ingest,
            decide=decide,
            tts=controller,
        )
        state = client.get(f"/v1/sessions/{session_id}", headers=headers).json()
    assert [t.speaker_id for t in result.transcripts] == ["a", "b"]
    assert result.skipped_silence == ["silent.wav"]
    assert [u["text"] for u in state["transcript"]] == [fixture["a1.wav"]["text"], fixture["b1.wav"]["text"]]
    assert len(result.decisions) == 2
    assert all("tts" in d for d in result.decisions)
    assert controller.spoken >= 1
    assert sink.spoken


def test_http_utterance_ingest_posts_schema_and_hides_token(tmp_path: Path) -> None:
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    received: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            body = self.rfile.read(int(self.headers["Content-Length"]))
            received.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": json.loads(body)})
            payload = json.dumps({"session_id": "s", "keywords": ["珈琲"], "state": {}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args: Any) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    old = os.environ.get("AIDA_API_TOKEN")
    os.environ["AIDA_API_TOKEN"] = TOKEN
    try:
        ingest = ap.HttpUtteranceIngest(f"http://127.0.0.1:{server.server_port}", "sess-1")
        response = ingest.ingest(ap.Transcript("b", "珈琲が好きです"))
    finally:
        server.shutdown()
        if old is None:
            os.environ.pop("AIDA_API_TOKEN", None)
        else:
            os.environ["AIDA_API_TOKEN"] = old
    assert response["keywords"] == ["珈琲"]
    assert received[0]["path"] == "/v1/sessions/sess-1/utterances"
    assert received[0]["auth"] == f"Bearer {TOKEN}"
    assert received[0]["body"] == {"speaker_id": "b", "text": "珈琲が好きです", "confidence": 1.0, "is_final": True}


def test_http_utterance_ingest_requires_token_env() -> None:
    old = os.environ.pop("AIDA_AUDIO_TEST_TOKEN", None)
    try:
        ingest = ap.HttpUtteranceIngest("http://127.0.0.1:9", "s", token_env="AIDA_AUDIO_TEST_TOKEN")
        with pytest.raises(ap.UtteranceIngestError, match="AIDA_AUDIO_TEST_TOKEN"):
            ingest.ingest(ap.Transcript("a", "x"))
    finally:
        if old is not None:
            os.environ["AIDA_AUDIO_TEST_TOKEN"] = old


def test_pipeline_cli_wav_replay_with_decide(tmp_path: Path) -> None:
    wav = tone_with_silence(tmp_path / "a1.wav")
    fixture = tmp_path / "fixture.json"
    fixture.write_text(json.dumps({"a1.wav": {"speaker_id": "a", "text": "写真が好きです"}}))
    result = run_cli(PIPELINE, "--wav", str(wav), "--fixture", str(fixture), "--decide", "--tts-mode", "mock")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "speech_segments=1" in result.stdout
    assert "utterance a: 写真が好きです" in result.stdout
    assert "audio summary: items=1 transcripts=1 skipped_silence=0 decisions=1" in result.stdout
    bad = write_pcm(tmp_path / "bad.wav", ap.synth_samples(0.5), rate=8000)
    failed = run_cli(PIPELINE, "--wav", str(bad), "--fixture", str(fixture))
    assert failed.returncode == 2
    assert "sample rate" in failed.stderr


# ------------------------------------------------------------------ demo runner integration


def test_runner_default_output_unchanged_without_new_flags() -> None:
    result = run_cli(RUNNER, "--mode", "dry-run")
    assert result.returncode == 0
    assert "tts" not in result.stdout
    assert "summary: turns=8 decisions=4 commands=20 status_queries=4 errors=0 bound_latches=0 resets=0" in result.stdout


def test_runner_dry_run_tts_mock_dispatches_and_logs_preemption() -> None:
    result = run_cli(RUNNER, "--mode", "dry-run", "--tts-mode", "mock")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "tts speak [mock]" in result.stdout
    assert "tts cancel: preempted by decision" in result.stdout
    assert "tts summary: sink=mock spoken=" in result.stdout
    assert "summary: turns=8 decisions=4 commands=20" in result.stdout


def test_runner_mock_bound_latch_cancels_tts() -> None:
    result = run_cli(RUNNER, "--mode", "mock", "--tts-mode", "mock")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "bound latch detected" in result.stdout
    assert "tts cancel: bound=1 latch" in result.stdout
    assert "bound_latched=1" in result.stdout


def test_runner_wav_input_uses_fixture_transcripts(tmp_path: Path) -> None:
    wav = tone_with_silence(tmp_path / "a1.wav")
    fixture = tmp_path / "fixture.json"
    fixture.write_text(json.dumps({"a1.wav": {"speaker_id": "a", "text": "WAVから来た発話です"}}))
    result = run_cli(
        RUNNER, "--mode", "dry-run", "--tts-mode", "mock", "--wav-input", str(wav), "--audio-fixture", str(fixture)
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "audio a1.wav: duration=2.00s" in result.stdout
    assert "utterance a: WAVから来た発話です" in result.stdout
    assert "summary: turns=8 decisions=4" in result.stdout
    missing = run_cli(RUNNER, "--mode", "dry-run", "--wav-input", str(wav))
    assert missing.returncode == 2
    bad = write_pcm(tmp_path / "bad.wav", ap.synth_samples(0.5), channels=2)
    bad_result = run_cli(RUNNER, "--mode", "dry-run", "--wav-input", str(bad), "--audio-fixture", str(fixture))
    assert bad_result.returncode == 2
    assert "mono" in bad_result.stderr


def serve_and_run(groups: list[list[dict[str, Any]]], behavior: MockWsBehavior, *args: str):
    import asyncio

    async def main():
        async with MockDecisionServer(groups, behavior) as server:
            result = await asyncio.to_thread(
                run_cli,
                RUNNER,
                "--ws-url",
                server.url,
                "--session-id",
                "test-session",
                "--mode",
                "dry-run",
                *args,
                env_token=TOKEN,
            )
            return server, result

    return asyncio.run(main())


LONG_SPEECH = "とてもながいはなし" * 12


def one_decision_scenario(tmp_path: Path, decisions: int = 1) -> Path:
    turns: list[dict[str, Any]] = [{"speaker_id": "a", "text": "はじめまして。", "decision": {"trigger": "startup"}}]
    for index in range(decisions - 1):
        turns.append({"speaker_id": "b", "text": f"続き {index}"})
    path = tmp_path / "scenario.json"
    path.write_text(json.dumps({"participants": [{"participant_id": "a", "display_name": "A"}, {"participant_id": "b", "display_name": "B"}], "turns": turns}))
    return path


def test_runner_ws_tts_mock_speaks_final_decision(tmp_path: Path) -> None:
    groups = [[reaction_message("d1"), final_message("d1", "ふたりとも旅行が好きですね")]]
    _, result = serve_and_run(groups, MockWsBehavior(), "--tts-mode", "mock", "--scenario", str(one_decision_scenario(tmp_path)))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "tts speak [mock]" in result.stdout
    assert "ふたりとも旅行が好きですね" in result.stdout
    assert TOKEN not in result.stdout + result.stderr


def two_decision_scenario(tmp_path: Path) -> Path:
    path = tmp_path / "scenario.json"
    path.write_text(
        json.dumps(
            {
                "participants": [{"participant_id": "a"}, {"participant_id": "b"}],
                "turns": [
                    {"speaker_id": "a", "text": "はじめまして。", "decision": {"trigger": "startup"}},
                    {"speaker_id": "b", "text": "よろしく。", "decision": {"trigger": "manual", "force": True}},
                ],
            }
        )
    )
    return path


def test_runner_ws_new_reaction_preempts_active_tts(tmp_path: Path) -> None:
    # d1 speech is long while its motion is short, so d1 is still speaking when d2's reaction arrives.
    groups = [
        [reaction_message("d1"), final_message("d1", LONG_SPEECH, 200)],
        [reaction_message("d2"), final_message("d2", "つぎのわだいです")],
    ]
    _, result = serve_and_run(
        groups, MockWsBehavior(), "--tts-mode", "mock", "--scenario", str(two_decision_scenario(tmp_path))
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "tts speak [mock] lang=ja" in result.stdout
    assert "tts cancel: preempted by decision.reaction d2" in result.stdout
    assert result.stdout.index("decision_id=d1: ") < result.stdout.index("tts cancel: preempted by decision.reaction d2")


def test_runner_ws_disconnect_safety_stop_cancels_tts(tmp_path: Path) -> None:
    groups = [
        [reaction_message("d1"), final_message("d1", LONG_SPEECH, 3000)],
        [reaction_message("d2"), final_message("d2", "つぎ")],
    ]
    scenario = tmp_path / "scenario.json"
    scenario.write_text(
        json.dumps(
            {
                "participants": [{"participant_id": "a", "display_name": "A"}, {"participant_id": "b", "display_name": "B"}],
                "turns": [
                    {"speaker_id": "a", "text": "はじめまして。", "decision": {"trigger": "startup"}},
                    {"speaker_id": "b", "text": "よろしく。", "decision": {"trigger": "manual", "force": True}},
                ],
            }
        )
    )
    behavior = MockWsBehavior(drop_on_decision={2})
    _, result = serve_and_run(
        groups, behavior, "--tts-mode", "mock", "--scenario", str(scenario), "--ws-backoff-initial", "0.05"
    )
    assert "safety stop: websocket disconnected" in result.stdout
    assert "tts cancel: safety stop: websocket disconnected" in result.stdout
