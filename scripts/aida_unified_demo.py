#!/usr/bin/env python3
"""Offline unified end-to-end demo for AIDA: audio, conversation, body motion, TTS and camera.

No external network and no hardware are used. The demo runs the scripted
first-meeting scenario (scripts/demo/first_meeting_scenario.json) turn by turn:

1. each participant turn is streamed as simulated head PDM audio (magic AIDA)
   over localhost UDP, received by the Sprint 8 head audio receiver and checked by
   the energy VAD;
2. the audio is transcribed by a localhost mock HTTP ASR server and ingested into
   the in-process Facilitator decision server together with the scenario events;
3. for every scenario decision point the Facilitator decision is applied to BOTH
   outputs: body motion / neck commands go over serial to an in-memory Sprint 2
   no-ToF body (software travel bound latch, bound= telemetry, RESET recovery),
   and the Japanese reply goes through a mock VOICEVOX engine and
   BodySpeakerTtsSink as ATTS UDP frames captured on localhost and replayed
   through the compiled C++ body decoder (firmware/body/build/tts_audio_decode);
4. on one speaking turn a participant barges in, and STOP emission plus
   cancellation are checked in Python and in the C++ decoder;
5. mock head camera frames (magic ACAM), produced by the compiled C++ body
   packetizer (firmware/body/build/camera_bridge_emit) when available, are sent
   over localhost UDP and reassembled by aida_camera_receiver.

It prints one JSON summary and exits 0 on pass, 1 on failure.

    python scripts/aida_unified_demo.py
    python scripts/aida_unified_demo.py --pretty
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
for _path in (str(ROOT), str(SCRIPTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import aida_asr_adapters as asr_adapters  # noqa: E402
import aida_audio_pipeline as pipeline  # noqa: E402
import aida_body_speaker_sink as body_sink  # noqa: E402
import aida_camera_receiver as camera  # noqa: E402
import aida_demo_e2e_harness as harness  # noqa: E402
import aida_demo_runner as runner  # noqa: E402
import aida_tts_synthesizers as tts_synth  # noqa: E402
import body_serial_bridge as bridge  # noqa: E402

check = harness.check

CAMERA_TOOL = ROOT / "firmware" / "body" / "build" / "camera_bridge_emit"
DEFAULT_BARGE_IN_TURN = 4  # 1-based scenario turn whose reply is interrupted
CAMERA_FRAMES = 3
CAMERA_BASE_SIZE = 4000
CAMERA_SIZE_STEP = 1500


# --------------------------------------------------------------------------- body


class RecordingBody(runner.MockBodySerial):
    """Sprint 2 no-ToF mock body that keeps a transcript of serial traffic."""

    def __init__(self, clock: runner.DemoClock, *, latch_after_motion_commands: int | None) -> None:
        super().__init__(clock, latch_after_motion_commands=latch_after_motion_commands)
        self.log: list[str] = []

    def write(self, data: bytes) -> int:
        self.log.append("> " + data.decode("ascii", errors="replace").strip())
        return super().write(data)

    def read(self, count: int) -> bytes:
        data = super().read(count)
        for line in data.decode("ascii", errors="replace").splitlines():
            if line.strip():
                self.log.append("< " + line.strip())
        return data


class BodyLink:
    """Serial link to the mock body using the Sprint 3 bridge / demo runner helpers."""

    def __init__(self, latch_after: int | None) -> None:
        self.clock = runner.DemoClock(real_time=False)
        self.body = RecordingBody(self.clock, latch_after_motion_commands=latch_after)
        self.tracker = bridge.BodyStatusTracker()
        self.bound_latches = 0
        self.resets = 0
        self.recovery_confirmed = 0
        self.errors: list[str] = []

    def execute(self, steps: list[dict[str, object]]) -> dict[str, Any]:
        entries: list[dict[str, Any]] = []

        class _Log:
            def log(self, kind: str, message: str, **data: Any) -> None:
                entries.append({"kind": kind, "message": message, **data})

        logger = _Log()
        start = len(self.body.log)
        observations: list[object] = []
        bridge.send_plan(
            self.body,
            steps,
            stop_at_end=True,
            reply_listen_ms=100,
            emit=lambda message: logger.log("serial", message),
            observation_sink=observations,
            clock=self.clock.monotonic,
            sleep=self.clock.sleep,
        )
        errors = [str(o.error) for o in observations if getattr(o, "error", None)]
        runner.query_status(self.body, self.clock, logger, self.tracker, auto_reset_bound=True)
        traffic = self.body.log[start:]
        commands = [line[2:] for line in traffic if line.startswith("> ")]
        statuses = [bridge.parse_body_status(line[2:]) for line in traffic if line.startswith("< time_ms=")]
        statuses = [s for s in statuses if s is not None]
        latched = any(s.bound_latched for s in statuses)
        reset_sent = "RESET" in commands
        recovered = reset_sent and bool(statuses) and statuses[-1].bound_latched is False
        if latched:
            self.bound_latches += 1
        if reset_sent:
            self.resets += 1
        if recovered:
            self.recovery_confirmed += 1
        self.errors.extend(errors)
        return {
            "commands": commands,
            "motion_commands": [c for c in commands if c.split()[0] in {"ACTION", "VEL"}],
            "neck_commands": [c for c in commands if c.startswith("SERVO")],
            "stop_sent": "STOP" in commands,
            "status_lines": [
                {"state": s.state, "tof_enabled": s.tof_enabled, "bound": s.bound_latched, "brake": s.brake}
                for s in statuses
            ],
            "bound_latched": latched,
            "reset_sent": reset_sent,
            "recovered_after_reset": recovered,
            "body_errors": errors,
            "serial": traffic,
        }


# --------------------------------------------------------------------------- camera


def ensure_camera_tool() -> tuple[Path | None, str]:
    if CAMERA_TOOL.is_file() and os.access(CAMERA_TOOL, os.X_OK):
        return CAMERA_TOOL, "prebuilt"
    if shutil.which("make"):
        completed = subprocess.run(
            ["make", "-C", str(ROOT / "firmware" / "body"), "camera-tool"], capture_output=True, timeout=180, check=False
        )
        if completed.returncode == 0 and CAMERA_TOOL.is_file():
            return CAMERA_TOOL, "built"
    return None, "unavailable"


class CameraLink:
    """localhost ACAM receiver fed by the C++ body packetizer (or the Python mock sender)."""

    def __init__(self) -> None:
        self.reassembler = camera.CameraFrameReassembler()
        self.ready = threading.Event()
        self.ports: list[int] = []
        self.holder: dict[str, Any] = {}
        self.thread = threading.Thread(target=self._run, name="aida-unified-acam", daemon=True)

    def _run(self) -> None:
        self.holder["result"] = camera.listen_udp(
            self.reassembler,
            host="127.0.0.1",
            port=0,
            idle_timeout_s=1.0,
            overall_timeout_s=30.0,
            ready=self.ready,
            bound_port=self.ports,
        )

    def start(self) -> None:
        self.thread.start()
        check(self.ready.wait(5.0), "camera receiver did not bind")

    def send_mock_frames(self, tool: Path | None) -> dict[str, Any]:
        port = self.ports[0]
        expected = {
            index + 1: camera.pattern_frame(index, CAMERA_BASE_SIZE + index * CAMERA_SIZE_STEP)
            for index in range(CAMERA_FRAMES)
        }
        if tool is not None:
            completed = subprocess.run(
                [
                    str(tool),
                    "--frames",
                    str(CAMERA_FRAMES),
                    "--size",
                    str(CAMERA_BASE_SIZE),
                    "--size-step",
                    str(CAMERA_SIZE_STEP),
                    "--udp",
                    f"127.0.0.1:{port}",
                ],
                capture_output=True,
                timeout=60,
                check=False,
            )
            check(completed.returncode == 0, f"camera_bridge_emit exited with {completed.returncode}")
            source = "cpp:camera_bridge_emit"
        else:
            sender = camera.MockCameraBridgeSender("127.0.0.1", port)
            try:
                for frame_id, frame in expected.items():
                    sender.send_datagrams(sender.build(frame, frame_id, timestamp_ms=1000 * frame_id))
            finally:
                sender.close()
            source = "python:MockCameraBridgeSender"
        self.thread.join(timeout=10.0)
        check("result" in self.holder, "camera receiver did not finish")
        result = self.holder["result"]
        frames = sorted(result.frames, key=lambda f: f.frame_id)
        matches = [f.frame_id for f in frames if expected.get(f.frame_id) == f.data]
        stats = result.reassembler.summary()
        return {
            "source": source,
            "frames_sent": CAMERA_FRAMES,
            "frames_completed": len(frames),
            "frames_byte_identical": len(matches),
            "frames": [
                {"frame_id": f.frame_id, "bytes": len(f.data), "crc32": f"{f.crc32:08x}", "chunks": f.chunk_count}
                for f in frames
            ],
            "stop_reason": result.stop_reason,
            "decode_errors": stats.get("decode_errors", {}),
            "frames_incomplete": stats.get("frames_incomplete"),
            "frames_crc_failed": stats.get("frames_crc_failed"),
            "datagrams_received": stats.get("datagrams_received"),
        }


# --------------------------------------------------------------------------- demo


def run_unified_demo(
    *,
    scenario_path: Path = runner.DEFAULT_SCENARIO,
    barge_in_turn: int = DEFAULT_BARGE_IN_TURN,
    keep_going_on_cpp_missing: bool = True,
) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "ok": False,
        "offline": True,
        "scenario": scenario_path.name,
        "turns": [],
        "decisions": [],
    }
    scenario = runner.load_scenario(scenario_path)
    latch_after = scenario.mock_latch_after_motion_commands or None
    asr_state = harness.MockAsrState(transcripts=[turn.text for turn in scenario.turns])
    vv_state = harness.MockVoicevoxState()
    capture = harness.AttsCapture()
    body = BodyLink(latch_after)
    source: runner.InProcessDecisionSource | None = None
    sink: Any = None
    camera_thread: threading.Thread | None = None
    camera_result: dict[str, Any] = {}
    try:
        tts_tool, tts_origin = harness.ensure_cpp_tool()
        cam_tool, cam_origin = ensure_camera_tool()
        summary["cpp_tools"] = {"tts_audio_decode": tts_origin, "camera_bridge_emit": cam_origin}
        if not keep_going_on_cpp_missing:
            check(tts_tool is not None, "C++ tts_audio_decode tool unavailable")
            check(cam_tool is not None, "C++ camera_bridge_emit tool unavailable")

        cam = CameraLink()
        cam.start()

        def camera_worker() -> None:
            try:
                camera_result["value"] = cam.send_mock_frames(cam_tool)
            except Exception as error:  # noqa: BLE001 - surfaced after join
                camera_result["error"] = f"{type(error).__name__}: {error}"

        camera_thread = threading.Thread(target=camera_worker, name="aida-unified-camera", daemon=True)
        camera_thread.start()

        capture.start()
        with harness.LocalServer(harness.make_mock_asr_handler(asr_state)) as asr_server, harness.LocalServer(
            harness.make_mock_voicevox_handler(vv_state)
        ) as vv_server:
            summary["mock_servers"] = {"asr": asr_server.base_url, "voicevox": vv_server.base_url}
            asr = asr_adapters.HttpJsonAsrEngine(f"{asr_server.base_url}/inference", language="ja", timeout_s=10.0)
            synthesizer = tts_synth.VoicevoxTtsSynthesizer(vv_server.base_url, speaker=3, timeout_s=10.0)
            source = runner.InProcessDecisionSource()
            source.__enter__()
            source.start(scenario.participants)
            sink = body_sink.BodySpeakerTtsSink("127.0.0.1", capture.port, synthesizer=synthesizer)
            controller = pipeline.TtsController(sink)
            start_seq = 0
            speech_turns = 0
            barge_done = False

            for index, turn in enumerate(scenario.turns, start=1):
                label = f"turn-{index}"
                record: dict[str, Any] = {"turn": index, "speaker_id": turn.speaker_id, "scenario_text": turn.text}
                pcm_in = harness.speech_like_pcm(0.9 + 0.05 * (index % 3), frequency_hz=200.0 + 15.0 * index)
                pcm, head, _ = harness.stream_head_audio(pcm_in, start_seq=start_seq)
                start_seq += head["frames_sent"] + 10
                check(head["frames_received"] == head["frames_sent"] > 0, f"{label}: head frames lost")
                check(head["crc_errors"] == 0 and head["end_of_stream"], f"{label}: head stream invalid")
                record["head"] = {"frames_sent": head["frames_sent"], "frames_received": head["frames_received"]}
                clip = harness.pcm_to_clip(label, pcm)
                analysis = pipeline.analyze_clip(clip)
                check(analysis.has_speech, f"{label}: VAD found no speech")
                record["vad_segments"] = len(analysis.segments)
                transcript = asr.transcribe(pipeline.SourceItem(key=label, clip=clip, speaker_id=turn.speaker_id))
                check(transcript.text == turn.text, f"{label}: mock ASR transcript mismatch")
                check(transcript.speaker_id == turn.speaker_id, f"{label}: speaker id lost")
                record["transcript"] = transcript.text
                source.ingest_turn(runner.ScenarioTurn(turn.speaker_id, transcript.text, (), ()))
                for event in turn.events:
                    response = source._client.post(
                        source._session_path("events"), json=event, headers=source._headers
                    )
                    source._check(response, "ingest event")
                record["events"] = [e.get("event_type") for e in turn.events]

                if turn.decision is not None:
                    decision = source.decide(turn.decision)
                    metadata = runner.decision_metadata(decision)
                    motions = runner.extract_decision_motions(decision)
                    steps = bridge.plan_sequence(motions, gaze_map=scenario.gaze_map)
                    body_record = body.execute(steps)
                    dec: dict[str, Any] = {
                        "turn": index,
                        "trigger": turn.decision.get("trigger"),
                        "mode": metadata.get("mode"),
                        "decision_id": pipeline.decision_id_of(decision),
                        "motion_actions": [m.get("action") for m in motions],
                        "body": body_record,
                    }
                    check(body_record["motion_commands"] or body_record["neck_commands"], f"{label}: no body command")
                    command = pipeline.extract_tts_command(decision)
                    if command is not None:
                        speech_turns += 1
                        before = len(capture.snapshot())
                        check(controller.on_decision(decision), f"{label}: speech not dispatched")
                        interrupt = index == barge_in_turn
                        barge_head: dict[str, Any] = {}
                        barge_segments = 0
                        cancelled = False
                        if interrupt:
                            deadline = time.monotonic() + 5.0
                            while time.monotonic() < deadline:
                                new = capture.snapshot()[before:]
                                if sum(1 for _, d in new if body_sink.decode_frame(d).type == body_sink.TYPE_PCM) >= 5:
                                    break
                                time.sleep(0.01)
                            barge_pcm, barge_head, _ = harness.stream_head_audio(
                                harness.speech_like_pcm(0.5, frequency_hz=300.0), start_seq=start_seq + 5000
                            )
                            barge_analysis = pipeline.analyze_clip(harness.pcm_to_clip("barge-in", barge_pcm))
                            barge_segments = len(barge_analysis.segments)
                            check(barge_analysis.has_speech, f"{label}: barge-in VAD found no speech")
                            check(sink.is_active(), f"{label}: reply finished before barge-in")
                            cancelled = controller._cancel_active("barge-in: participant started speaking")
                            time.sleep(0.2)
                            check(cancelled and not sink.is_active(), f"{label}: barge-in did not cancel speech")
                        else:
                            sink.wait(timeout_s=20.0)
                            controller.sink.poll()
                            time.sleep(0.15)
                        packets = capture.snapshot()[before:]
                        check(packets, f"{label}: no ATTS packets captured")
                        decoded = harness.decode_all(packets)
                        frames = [f for _, f in decoded]
                        utt = frames[0].utterance_id
                        py = harness.python_validate_utterance(frames, utt)
                        tts: dict[str, Any] = {"reply_text": command["text"], "utterance_id": utt, "atts": py}
                        sent_pcm = b"".join(f.payload for f in frames if f.type == body_sink.TYPE_PCM)
                        if interrupt:
                            stops = [
                                (ts, f) for ts, f in decoded if f.type == body_sink.TYPE_STOP and f.utterance_id == utt
                            ]
                            check(py["stop"] >= 1, f"{label}: no STOP frame emitted")
                            check(
                                all(f.flags & body_sink.FLAG_BARGE_IN for _, f in stops),
                                f"{label}: STOP without barge-in flag",
                            )
                            check(py["end"] == 0, f"{label}: interrupted utterance still sent END")
                            check(
                                not [f for ts, f in decoded if ts > stops[0][0] and f.type == body_sink.TYPE_PCM],
                                f"{label}: PCM sent after STOP",
                            )
                            speak_event = next(
                                e for e in sink.events if e["kind"] == "speak" and e["utterance_id"] == utt
                            )
                            full = int(math.ceil(speak_event["duration_s"] * 1000.0 / 20.0))
                            check(py["pcm"] < full, f"{label}: utterance was not cut short")
                            tts["barge_in"] = {
                                "head_frames_received": barge_head["frames_received"],
                                "vad_segments": barge_segments,
                                "cancelled": cancelled,
                                "stop_frames": py["stop"],
                                "pcm_frames_before_stop": py["pcm"],
                                "pcm_frames_full_utterance": full,
                            }
                        else:
                            check(
                                py["starts_with_start"] and py["end"] == 1 and py["stop"] == 0,
                                f"{label}: bad ATTS framing {py}",
                            )
                            check(py["seq_in_order"] and len(sent_pcm) > 0, f"{label}: ATTS PCM invalid")
                        if tts_tool is not None:
                            rendered, cpp = harness.run_cpp_decoder(tts_tool, packets)
                            check(cpp["decode_errors"] == 0 and cpp["crc_errors"] == 0, f"{label}: C++ decode errors")
                            if interrupt:
                                check(cpp["utterances_interrupted"] == 1, f"{label}: C++ missed interruption")
                                check(cpp["utterances_completed"] == 0, f"{label}: C++ completed interrupted utterance")
                            else:
                                expected = list(struct.unpack(f"<{len(sent_pcm) // 2}h", sent_pcm))
                                check(cpp["utterances_completed"] == 1, f"{label}: C++ utterance not completed")
                                check(
                                    harness.trim_silence(rendered) == harness.trim_silence(expected),
                                    f"{label}: C++ rendered PCM differs",
                                )
                                cpp = {**cpp, "pcm_matches": True}
                            tts["cpp"] = {
                                k: cpp[k]
                                for k in (
                                    "frames_received",
                                    "decode_errors",
                                    "utterances_completed",
                                    "utterances_interrupted",
                                    "pcm_matches",
                                )
                                if k in cpp
                            }
                        if interrupt:
                            barge_done = True
                        dec["tts"] = tts
                    else:
                        dec["tts"] = {"reply_text": None, "skipped": "decision has no speech"}
                    summary["decisions"].append(dec)
                summary["turns"].append(record)

            controller.finish()
            sink = None
            check(speech_turns >= 1, "no decision produced speech")
            check(barge_done, f"barge-in turn {barge_in_turn} did not produce speech")
            check(
                all(
                    r["sample_rate"] == harness.SAMPLE_RATE and r["channels"] == 1 and r["sample_width"] == 2
                    for r in asr_state.requests
                ),
                "ASR upload was not 16 kHz mono 16-bit WAV",
            )

        camera_thread.join(timeout=15.0)
        check("error" not in camera_result, f"camera: {camera_result.get('error')}")
        check("value" in camera_result, "camera worker did not finish")
        cam_summary = camera_result["value"]
        check(cam_summary["frames_completed"] == CAMERA_FRAMES, f"camera frames missing: {cam_summary}")
        check(cam_summary["frames_byte_identical"] == CAMERA_FRAMES, f"camera frames differ: {cam_summary}")
        check(not cam_summary["decode_errors"], f"camera decode errors: {cam_summary['decode_errors']}")
        summary["camera"] = cam_summary
        summary["camera_frames_verified"] = True

        decisions = summary["decisions"]
        motion_commands = [c for d in decisions for c in d["body"]["motion_commands"]]
        neck_commands = [c for d in decisions for c in d["body"]["neck_commands"]]
        check(motion_commands, "no body motion command executed")
        check(neck_commands, "no neck SERVO command executed")
        check(not body.errors, f"body errors: {body.errors}")
        summary["body"] = {
            "mock": "in-memory Sprint 2 no-ToF body",
            "latch_after_motion_commands": latch_after,
            "decisions_executed": len(decisions),
            "motion_commands": len(motion_commands),
            "neck_commands": len(neck_commands),
            "bound_latches": body.bound_latches,
            "resets": body.resets,
            "recoveries_confirmed": body.recovery_confirmed,
            "body_errors": body.errors,
        }
        summary["motion_commands_executed"] = True
        summary["bound_reset_verified"] = body.bound_latches >= 1 and body.recovery_confirmed == body.bound_latches
        check(summary["bound_reset_verified"], f"bound latch / RESET recovery not observed: {summary['body']}")
        summary["audio_turns"] = len(summary["turns"])
        summary["speech_decisions"] = speech_turns
        summary["mock_asr_requests"] = len(asr_state.requests)
        summary["mock_voicevox_syntheses"] = len(vv_state.syntheses)
        summary["barge_in_verified"] = True
        summary["audio_turns_verified"] = len(summary["turns"]) == len(scenario.turns)
        check(summary["audio_turns_verified"], "not every scenario turn was processed")
        summary["ok"] = True
    except Exception as error:  # noqa: BLE001 - report any failure as JSON
        summary["ok"] = False
        summary["error"] = f"{type(error).__name__}: {error}"
    finally:
        if sink is not None:
            sink.close()
        if source is not None:
            source.__exit__(None, None, None)
        capture.close()
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scenario", type=Path, default=runner.DEFAULT_SCENARIO)
    parser.add_argument("--barge-in-turn", type=int, default=DEFAULT_BARGE_IN_TURN)
    parser.add_argument("--require-cpp", action="store_true", help="fail if a C++ tool is unavailable")
    parser.add_argument("--pretty", action="store_true", help="pretty-print the JSON summary")
    args = parser.parse_args(argv)
    summary = run_unified_demo(
        scenario_path=args.scenario,
        barge_in_turn=args.barge_in_turn,
        keep_going_on_cpp_missing=not args.require_cpp,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2 if args.pretty else None))
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
