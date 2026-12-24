"""Tests for the body -> operator PC camera bridge (ACAM) receiver and its C++ interop."""

from __future__ import annotations

import json
import shutil
import socket
import struct
import subprocess
import sys
import threading
import zlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import aida_camera_receiver as cam  # noqa: E402

BODY = ROOT / "firmware" / "body"
EMITTER = BODY / "build" / "camera_bridge_emit"
CXX = shutil.which("g++") or shutil.which("c++")


def chunks(frame: bytes, frame_id: int, start_seq: int = 0, **kwargs) -> list[bytes]:
    return cam.packetize_frame(frame, frame_id=frame_id, start_packet_seq=start_seq, **kwargs)


def feed(reassembler: cam.CameraFrameReassembler, datagrams: list[bytes]) -> list[cam.CompletedFrame]:
    out = []
    for index, datagram in enumerate(datagrams):
        frame = reassembler.ingest(datagram, index * 0.001)
        if frame is not None:
            out.append(frame)
    return out


def fix_crc(datagram: bytes) -> bytes:
    body = datagram[: -cam.CRC_SIZE]
    return body + struct.pack("<H", cam.crc16_ccitt_false(body))


def test_crc_check_values() -> None:
    assert cam.crc16_ccitt_false(b"123456789") == 0x29B1
    assert cam.crc32_ieee(b"123456789") == 0xCBF43926
    assert cam.crc32_ieee(b"\xde\xad\xbe\xef") == zlib.crc32(b"\xde\xad\xbe\xef")


def test_golden_single_chunk_bytes() -> None:
    datagram = chunks(b"\xde\xad\xbe\xef", 0x0102, capture_timestamp_ms=0x0A0B0C0D, width=320, height=240)[0]
    expected = (
        "4143414d01010301020100000100 0400 00000000 04000000 5aa39c7c 0d0c0b0a 4001 f000 00000000 deadbeef"
    ).replace(" ", "")
    assert datagram[: cam.HEADER_SIZE + 4].hex() == expected
    assert len(datagram) == cam.HEADER_SIZE + 4 + cam.CRC_SIZE
    decoded = cam.decode_chunk(datagram)
    assert decoded.frame_id == 0x0102
    assert decoded.flags == cam.FLAG_FIRST_CHUNK | cam.FLAG_LAST_CHUNK
    assert decoded.frame_crc32 == 0x7C9CA35A


def test_round_trip_multi_chunk() -> None:
    frame = cam.pattern_frame(0, 5000)
    datagrams = chunks(frame, 7, start_seq=100, width=320, height=240)
    assert len(datagrams) == 5
    decoded = [cam.decode_chunk(d) for d in datagrams]
    assert [c.chunk_index for c in decoded] == [0, 1, 2, 3, 4]
    assert [c.packet_seq for c in decoded] == [100, 101, 102, 103, 104]
    assert [c.chunk_offset for c in decoded] == [0, 1200, 2400, 3600, 4800]
    assert b"".join(c.payload for c in decoded) == frame


GATE_CASES = [
    ("too_short", lambda d: d[:20]),
    ("bad_magic", lambda d: fix_crc(b"XCAM" + d[4:])),
    ("bad_version", lambda d: fix_crc(d[:4] + b"\x02" + d[5:])),
    ("bad_type", lambda d: fix_crc(d[:5] + b"\x02" + d[6:])),
    ("reserved_bits", lambda d: fix_crc(d[:6] + bytes([d[6] | 0x80]) + d[7:])),
    ("bad_format", lambda d: fix_crc(d[:7] + b"\x02" + d[8:])),
    ("crc_mismatch", lambda d: d[: cam.HEADER_SIZE] + bytes([d[cam.HEADER_SIZE] ^ 1]) + d[cam.HEADER_SIZE + 1 :]),
    ("length_mismatch", lambda d: d[:-1]),
    ("bad_geometry", lambda d: fix_crc(d[:6] + bytes([cam.FLAG_FIRST_CHUNK]) + d[7:])),
]


@pytest.mark.parametrize(("reason", "mutate"), GATE_CASES)
def test_decode_rejections(reason, mutate) -> None:
    middle = chunks(cam.pattern_frame(1, 3000), 9)[1]
    with pytest.raises(cam.CameraBridgeError) as info:
        cam.decode_chunk(mutate(middle))
    assert info.value.reason == reason


def test_reassembly_in_order_and_dump(tmp_path: Path) -> None:
    reassembler = cam.CameraFrameReassembler(dump_dir=tmp_path)
    frames = [cam.pattern_frame(i, 1000 + 1500 * i) for i in range(3)]
    datagrams: list[bytes] = []
    seq = 0
    for i, frame in enumerate(frames):
        part = chunks(frame, i + 1, start_seq=seq)
        seq += len(part)
        datagrams += part
    completed = feed(reassembler, datagrams)
    assert [f.data for f in completed] == frames
    assert [f.frame_id for f in completed] == [1, 2, 3]
    dumped = sorted(tmp_path.iterdir())
    assert len(dumped) == 3
    assert [p.read_bytes() for p in dumped] == frames
    assert all(p.suffix == ".bin" for p in dumped)  # pattern data is not JPEG
    stats = reassembler.summary()
    assert stats["frames_completed"] == 3
    assert stats["packet_seq_lost"] == 0


def test_jpeg_dump_extension(tmp_path: Path) -> None:
    reassembler = cam.CameraFrameReassembler(dump_dir=tmp_path)
    feed(reassembler, chunks(b"\xff\xd8\xff\xe0jpegdata\xff\xd9", 1))
    assert [p.suffix for p in tmp_path.iterdir()] == [".jpg"]


def test_out_of_order_and_duplicates() -> None:
    frame = cam.pattern_frame(2, 5000)
    datagrams = chunks(frame, 3)
    order = [datagrams[3], datagrams[0], datagrams[0], datagrams[4], datagrams[2], datagrams[1]]
    reassembler = cam.CameraFrameReassembler()
    completed = feed(reassembler, order)
    assert len(completed) == 1 and completed[0].data == frame
    stats = reassembler.summary()
    assert stats["duplicate_chunks"] == 1
    assert stats["packet_seq_out_of_order"] >= 1


def test_interleaved_frames() -> None:
    a = cam.pattern_frame(0, 3000)
    b = cam.pattern_frame(1, 2600)
    da = chunks(a, 10, start_seq=0)
    db = chunks(b, 11, start_seq=len(da))
    reassembler = cam.CameraFrameReassembler()
    completed = feed(reassembler, [da[0], db[0], da[1], db[1], db[2], da[2]])
    assert {(f.frame_id, f.data) for f in completed} == {(10, a), (11, b)}


def test_lost_chunk_makes_frame_incomplete() -> None:
    frames = [cam.pattern_frame(i, 3000) for i in range(3)]
    seq = 0
    datagrams: list[bytes] = []
    for i, frame in enumerate(frames):
        part = chunks(frame, i + 1, start_seq=seq)
        seq += len(part)
        datagrams += part[:1] + part[2:] if i == 1 else part
    reassembler = cam.CameraFrameReassembler()
    completed = feed(reassembler, datagrams)
    reassembler.flush()
    assert [f.frame_id for f in completed] == [1, 3]
    stats = reassembler.summary()
    assert stats["frames_incomplete"] == 1
    assert stats["packet_seq_lost"] == 1


def test_partial_frame_expires() -> None:
    datagrams = chunks(cam.pattern_frame(0, 3000), 1)
    reassembler = cam.CameraFrameReassembler(timeout_s=0.5)
    reassembler.ingest(datagrams[0], 0.0)
    assert reassembler.in_flight == 1
    assert reassembler.expire(0.4) == 0
    assert reassembler.expire(0.6) == 1
    assert reassembler.stats.frames_incomplete == 1
    # late remaining chunks after expiry start a new partial frame that cannot complete
    assert reassembler.ingest(datagrams[1], 0.7) is None


def test_whole_frame_drop_estimated_from_frame_id_gap() -> None:
    reassembler = cam.CameraFrameReassembler()
    done = []
    for fid in (1, 2, 5):
        done += feed(reassembler, chunks(cam.pattern_frame(fid, 500), fid))
    assert [f.frame_id for f in done] == [1, 2, 5]
    assert reassembler.stats.frames_dropped_estimate == 2


def test_frame_crc_mismatch_rejected() -> None:
    datagrams = chunks(cam.pattern_frame(0, 2500), 4)
    bad = []
    for d in datagrams:
        mutated = bytearray(d)
        mutated[24] ^= 0xFF  # frame_crc32 field
        bad.append(fix_crc(bytes(mutated)))
    reassembler = cam.CameraFrameReassembler()
    assert feed(reassembler, bad) == []
    assert reassembler.stats.frames_crc_failed == 1


def test_corrupted_datagram_counted_and_frame_incomplete() -> None:
    datagrams = chunks(cam.pattern_frame(0, 2500), 4)
    corrupted = bytearray(datagrams[1])
    corrupted[cam.HEADER_SIZE + 3] ^= 0x55
    reassembler = cam.CameraFrameReassembler()
    feed(reassembler, [datagrams[0], bytes(corrupted), datagrams[2]])
    reassembler.flush()
    assert reassembler.stats.decode_errors == {"crc_mismatch": 1}
    assert reassembler.stats.frames_incomplete == 1


def test_conflicting_duplicate_poisons_frame() -> None:
    datagrams = chunks(cam.pattern_frame(0, 2500), 4)
    conflict = bytearray(datagrams[1])
    conflict[cam.HEADER_SIZE + 3] ^= 0x55
    reassembler = cam.CameraFrameReassembler()
    feed(reassembler, [datagrams[0], datagrams[1], fix_crc(bytes(conflict)), datagrams[2]])
    assert reassembler.stats.conflicting_chunks == 1
    assert reassembler.stats.frames_crc_failed == 1
    assert reassembler.stats.frames_completed == 0


def test_late_duplicate_after_completion_ignored() -> None:
    datagrams = chunks(cam.pattern_frame(0, 2500), 4)
    reassembler = cam.CameraFrameReassembler()
    assert len(feed(reassembler, datagrams)) == 1
    assert reassembler.ingest(datagrams[0], 1.0) is None
    assert reassembler.stats.late_chunks_for_finished_frames == 1
    assert reassembler.stats.frames_completed == 1


def test_max_in_flight_evicts_oldest() -> None:
    reassembler = cam.CameraFrameReassembler(max_in_flight=2)
    for fid in (1, 2, 3):
        reassembler.ingest(chunks(cam.pattern_frame(fid, 3000), fid)[0], float(fid))
    assert reassembler.in_flight == 2
    assert reassembler.stats.frames_incomplete == 1


def test_packetize_argument_checks() -> None:
    with pytest.raises(cam.CameraBridgeError):
        cam.packetize_frame(b"", frame_id=1)
    with pytest.raises(cam.CameraBridgeError):
        cam.packetize_frame(b"x" * (cam.MAX_FRAME_BYTES + 1), frame_id=1)
    with pytest.raises(cam.CameraBridgeError):
        cam.packetize_frame(b"x" * 100, frame_id=1, chunk_payload=10)


def test_max_frame_size() -> None:
    frame = cam.pattern_frame(3, cam.MAX_FRAME_BYTES)
    datagrams = chunks(frame, 1)
    assert len(datagrams) == 82
    reassembler = cam.CameraFrameReassembler()
    completed = feed(reassembler, datagrams)
    assert completed[0].data == frame


def test_cli_self_test(capsys: pytest.CaptureFixture[str]) -> None:
    assert cam.main(["--self-test"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True


def test_udp_loopback_with_mock_sender(tmp_path: Path) -> None:
    reassembler = cam.CameraFrameReassembler(dump_dir=tmp_path)
    ready = threading.Event()
    ports: list[int] = []
    holder: dict[str, cam.ListenResult] = {}

    def run() -> None:
        holder["r"] = cam.listen_udp(
            reassembler, host="127.0.0.1", port=0, idle_timeout_s=1.0, ready=ready, bound_port=ports
        )

    thread = threading.Thread(target=run)
    thread.start()
    assert ready.wait(5.0)
    sender = cam.MockCameraBridgeSender("127.0.0.1", ports[0])
    frames = [cam.pattern_frame(i, 2000 + 900 * i) for i in range(5)]
    for i, frame in enumerate(frames):
        datagrams = sender.build(frame, i + 1)
        if i == 3:
            datagrams = list(reversed(datagrams))
        sender.send_datagrams(datagrams)
    sender.close()
    thread.join(10.0)
    result = holder["r"]
    assert sorted(f.data for f in result.frames) == sorted(frames)
    assert len(list(tmp_path.iterdir())) == 5


# --------------------------------------------------------------------------- C++ interop


needs_cxx = pytest.mark.skipif(CXX is None and not EMITTER.is_file(), reason="no C++ compiler available")


@pytest.fixture(scope="module")
def emitter() -> Path:
    if EMITTER.is_file():
        return EMITTER
    if CXX is None or shutil.which("make") is None:
        pytest.skip("camera_bridge_emit not built and no compiler")
    build = subprocess.run(
        ["make", "-C", str(BODY), "camera-tool"], capture_output=True, text=True, timeout=180, check=False
    )
    if build.returncode != 0 or not EMITTER.is_file():
        pytest.skip(f"could not build camera_bridge_emit: {build.stderr[-400:]}")
    return EMITTER


def emit(emitter: Path, *args: str) -> tuple[list[bytes], dict]:
    completed = subprocess.run([str(emitter), *args], capture_output=True, timeout=60, check=False)
    assert completed.returncode == 0, completed.stderr.decode()
    return cam.parse_records(completed.stdout), json.loads(completed.stderr.decode().strip().splitlines()[-1])


def python_equivalent(frames: int, size: int, step: int, start_id: int = 1, chunk_payload: int = 1200) -> list[bytes]:
    out: list[bytes] = []
    seq = 0
    for i in range(frames):
        part = chunks(
            cam.pattern_frame(i, size + i * step),
            start_id + i,
            start_seq=seq,
            chunk_payload=chunk_payload,
            capture_timestamp_ms=1000 * (i + 1),
            width=320,
            height=240,
        )
        seq += len(part)
        out += part
    return out


@needs_cxx
def test_cpp_emitter_bytes_match_python_encoder(emitter: Path) -> None:
    datagrams, info = emit(emitter, "--frames", "4", "--size", "2500", "--size-step", "613")
    assert datagrams == python_equivalent(4, 2500, 613)
    assert info["datagrams"] == len(datagrams)


@needs_cxx
def test_cpp_emitter_custom_chunk_size_matches(emitter: Path) -> None:
    datagrams, _ = emit(emitter, "--frames", "2", "--size", "3001", "--chunk-payload", "1400")
    assert datagrams == python_equivalent(2, 3001, 0, chunk_payload=1400)
    assert max(len(d) for d in datagrams) == cam.MAX_DATAGRAM_SIZE


@needs_cxx
def test_cpp_frames_reassemble_in_python(emitter: Path) -> None:
    datagrams, _ = emit(emitter, "--frames", "5", "--size", "1000", "--size-step", "2000")
    reassembler = cam.CameraFrameReassembler()
    completed = feed(reassembler, datagrams)
    assert [f.frame_id for f in completed] == [1, 2, 3, 4, 5]
    for i, frame in enumerate(completed):
        assert frame.data == cam.pattern_frame(i, 1000 + 2000 * i)
        assert (frame.width, frame.height) == (320, 240)


@needs_cxx
def test_cpp_impairments_detected(emitter: Path) -> None:
    datagrams, _ = emit(
        emitter,
        "--frames",
        "6",
        "--size",
        "3000",
        "--drop",
        "1:1",
        "--duplicate",
        "2:0",
        "--corrupt",
        "3:2",
        "--bad-frame-crc",
        "4",
        "--skip-frame",
        "5",
    )
    reassembler = cam.CameraFrameReassembler()
    completed = feed(reassembler, datagrams)
    reassembler.flush()
    stats = reassembler.summary()
    assert [f.frame_id for f in completed] == [1, 3]
    assert stats["duplicate_chunks"] == 1
    assert stats["decode_errors"] == {"crc_mismatch": 1}
    assert stats["frames_crc_failed"] == 1
    assert stats["frames_incomplete"] == 2  # frames index 1 (dropped chunk) and 3 (corrupt chunk)
    assert stats["frames_dropped_estimate"] == 1  # frame id 2 lost its chunk


@needs_cxx
def test_cpp_reordered_stream(emitter: Path) -> None:
    datagrams, _ = emit(emitter, "--frames", "3", "--size", "5000", "--reorder")
    reassembler = cam.CameraFrameReassembler()
    completed = feed(reassembler, datagrams)
    assert sorted(f.frame_id for f in completed) == [1, 2, 3]
    assert reassembler.stats.packet_seq_out_of_order > 0


@needs_cxx
def test_cpp_emitter_udp_to_python_listener(emitter: Path, tmp_path: Path) -> None:
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    reassembler = cam.CameraFrameReassembler(dump_dir=tmp_path)
    ready = threading.Event()
    holder: dict[str, cam.ListenResult] = {}

    def run() -> None:
        holder["r"] = cam.listen_udp(reassembler, host="127.0.0.1", port=port, idle_timeout_s=1.5, ready=ready)

    thread = threading.Thread(target=run)
    thread.start()
    assert ready.wait(5.0)
    completed = subprocess.run(
        [str(emitter), "--frames", "4", "--size", "4000", "--udp", f"127.0.0.1:{port}"],
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr.decode()
    thread.join(10.0)
    frames = holder["r"].frames
    assert [f.frame_id for f in frames] == [1, 2, 3, 4]
    assert all(f.data == cam.pattern_frame(i, 4000) for i, f in enumerate(frames))
    assert len(list(tmp_path.iterdir())) == 4
