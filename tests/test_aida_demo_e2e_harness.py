from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import aida_asr_adapters as asr_adapters  # noqa: E402
import aida_demo_e2e_harness as harness  # noqa: E402


@pytest.fixture(scope="module")
def summary():
    return harness.run_harness()


def test_harness_passes(summary):
    assert summary["ok"] is True, summary.get("error")
    assert summary["offline"] is True
    assert summary["barge_in_verified"] is True
    assert len(summary["turns"]) == 2


def test_normal_turn_flows_through_http_asr_and_voicevox(summary):
    turn = summary["turns"][0]
    assert turn["head"]["frames_received"] == turn["head"]["frames_sent"] > 0
    assert turn["vad_segments"] >= 1
    assert turn["transcript"]
    assert turn["reply_text"]
    assert turn["audio_source"] == "synthesizer:voicevox"
    atts = turn["atts"]
    assert atts["start"] == 1 and atts["end"] == 1 and atts["stop"] == 0
    assert atts["seq_in_order"]
    assert set(turn["latency_ms"]) >= {"vad", "asr", "decision", "input_to_first_packet"}


def test_barge_in_turn_emits_stop_and_cancels(summary):
    turn = summary["turns"][1]
    barge = turn["barge_in"]
    assert barge["cancelled"] is True
    assert barge["stop_frames"] >= 1
    assert barge["pcm_frames_before_stop"] < barge["pcm_frames_full_utterance"]
    assert turn["atts"]["end"] == 0


CPP_AVAILABLE = shutil.which("g++") is not None or harness.CPP_TOOL.exists()


@pytest.mark.skipif(not CPP_AVAILABLE, reason="no C++ compiler")
def test_cpp_decoder_interop(summary):
    assert summary["cpp_decoder"] in ("prebuilt", "built")
    first, second = summary["turns"]
    assert first["cpp"]["utterances_completed"] == 1
    assert first["cpp"]["pcm_matches"] is True
    assert first["cpp"]["decode_errors"] == 0
    assert second["cpp"]["utterances_interrupted"] == 1
    assert second["cpp"]["utterances_completed"] == 0


def test_cli_prints_json_and_exits_zero():
    done = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "aida_demo_e2e_harness.py")],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    data = json.loads(done.stdout.strip().splitlines()[-1])
    assert data["ok"] is True


def test_multipart_extraction():
    body, ctype = asr_adapters.encode_multipart({"a": "b"}, {"file": ("x.wav", b"RIFFdata", "audio/wav")})
    assert harness.extract_multipart_file(body, ctype) == b"RIFFdata"
