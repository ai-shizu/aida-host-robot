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

import aida_unified_demo as unified  # noqa: E402


@pytest.fixture(scope="module")
def summary():
    return unified.run_unified_demo()


def test_unified_demo_passes(summary):
    assert summary["ok"] is True, summary.get("error")
    assert summary["offline"] is True
    assert summary["motion_commands_executed"] is True
    assert summary["audio_turns_verified"] is True
    assert summary["barge_in_verified"] is True
    assert summary["camera_frames_verified"] is True
    assert summary["bound_reset_verified"] is True


def test_every_scenario_turn_goes_through_head_audio_vad_and_asr(summary):
    assert summary["audio_turns"] == 8
    assert summary["mock_asr_requests"] == 8
    for turn in summary["turns"]:
        assert turn["head"]["frames_received"] == turn["head"]["frames_sent"] > 0
        assert turn["vad_segments"] >= 1
        assert turn["transcript"] == turn["scenario_text"]


def test_decisions_drive_body_motion_and_neck(summary):
    decisions = summary["decisions"]
    assert [d["turn"] for d in decisions] == [1, 4, 6, 8]
    body = summary["body"]
    assert body["motion_commands"] >= 4
    assert body["neck_commands"] >= 1
    assert body["body_errors"] == []
    for decision in decisions:
        record = decision["body"]
        assert record["motion_commands"] or record["neck_commands"]
        assert record["stop_sent"] is True
        assert all(status["tof_enabled"] is False for status in record["status_lines"])


def test_bound_latch_is_reported_and_reset(summary):
    latched = [d for d in summary["decisions"] if d["body"]["bound_latched"]]
    assert len(latched) == 1
    record = latched[0]["body"]
    assert record["reset_sent"] is True
    assert record["recovered_after_reset"] is True
    assert record["status_lines"][0]["bound"] is True
    assert record["status_lines"][-1]["bound"] is False
    assert summary["body"]["bound_latches"] == summary["body"]["resets"] == 1


def test_speaking_decisions_reach_atts_and_barge_in_stops(summary):
    speaking = [d for d in summary["decisions"] if "atts" in d["tts"]]
    assert len(speaking) == summary["speech_decisions"] == 2
    normal = next(d for d in speaking if "barge_in" not in d["tts"])
    assert normal["tts"]["atts"]["start"] == 1
    assert normal["tts"]["atts"]["end"] == 1
    assert normal["tts"]["atts"]["stop"] == 0
    interrupted = next(d for d in speaking if "barge_in" in d["tts"])
    assert interrupted["turn"] == unified.DEFAULT_BARGE_IN_TURN
    barge = interrupted["tts"]["barge_in"]
    assert barge["cancelled"] is True
    assert barge["stop_frames"] >= 1
    assert barge["pcm_frames_before_stop"] < barge["pcm_frames_full_utterance"]
    assert interrupted["tts"]["atts"]["end"] == 0
    # the same decision also produced body motion
    assert interrupted["body"]["motion_commands"]


def test_camera_frames_arrive_intact(summary):
    cam = summary["camera"]
    assert cam["frames_completed"] == cam["frames_sent"] == unified.CAMERA_FRAMES
    assert cam["frames_byte_identical"] == unified.CAMERA_FRAMES
    assert cam["decode_errors"] == {}
    assert cam["frames_crc_failed"] == 0


CPP_AVAILABLE = shutil.which("g++") is not None


@pytest.mark.skipif(not CPP_AVAILABLE, reason="no C++ compiler")
def test_cpp_interop(summary):
    assert summary["cpp_tools"] == {"tts_audio_decode": "prebuilt", "camera_bridge_emit": "prebuilt"} or all(
        v in ("prebuilt", "built") for v in summary["cpp_tools"].values()
    )
    assert summary["camera"]["source"] == "cpp:camera_bridge_emit"
    speaking = [d for d in summary["decisions"] if "atts" in d["tts"]]
    normal = next(d for d in speaking if "barge_in" not in d["tts"])
    interrupted = next(d for d in speaking if "barge_in" in d["tts"])
    assert normal["tts"]["cpp"]["utterances_completed"] == 1
    assert normal["tts"]["cpp"]["pcm_matches"] is True
    assert interrupted["tts"]["cpp"]["utterances_interrupted"] == 1
    assert interrupted["tts"]["cpp"]["utterances_completed"] == 0


def test_cli_prints_json_and_exits_zero():
    done = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "aida_unified_demo.py")],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    data = json.loads(done.stdout.strip().splitlines()[-1])
    assert data["ok"] is True
    assert data["camera_frames_verified"] is True


def test_cli_reports_failure_as_json():
    done = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "aida_unified_demo.py"), "--barge-in-turn", "3"],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert done.returncode == 1
    data = json.loads(done.stdout.strip().splitlines()[-1])
    assert data["ok"] is False
    assert "barge-in" in data["error"]
