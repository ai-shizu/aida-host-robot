from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "send_test_audio.py"
SPEC = importlib.util.spec_from_file_location("send_test_audio", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
send_test_audio = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(send_test_audio)


def test_generate_test_pcm_is_deterministic_sample_aligned_audio():
    first = send_test_audio.generate_test_pcm(100)
    second = send_test_audio.generate_test_pcm(100)

    assert first == second
    assert len(first) == 3200
    assert len(first) % 2 == 0
    assert any(first)
    samples = [int.from_bytes(first[index : index + 2], byteorder="little", signed=True) for index in range(0, len(first), 2)]
    assert all(-32768 <= sample <= 32767 for sample in samples)


def test_chunk_pcm_preserves_bytes_in_configured_chunks():
    pcm = send_test_audio.generate_test_pcm(1000)
    chunk_size = send_test_audio.chunk_size_bytes(300)

    chunks = send_test_audio.chunk_pcm(pcm, chunk_size)

    assert chunk_size == 9600
    assert [len(chunk) for chunk in chunks] == [9600, 9600, 9600, 3200]
    assert b"".join(chunks) == pcm


def test_chunk_size_accepts_contract_maximum_and_rejects_oversize():
    assert send_test_audio.chunk_size_bytes(512) == 16384

    with pytest.raises(ValueError):
        send_test_audio.chunk_size_bytes(513)


def test_stream_accounting_counts_missing_sequences_and_hashes_accepted_bytes():
    chunks = [(0, b"aa"), (2, b"bb"), (3, b"cc")]

    accounting = send_test_audio.stream_accounting(chunks)

    assert accounting == {
        "stream_bytes": 6,
        "stream_chunks": 3,
        "gaps": 1,
        "sha256": hashlib.sha256(b"aabbcc").hexdigest(),
    }


def test_audio_chunk_headers_use_fixed_contract_values():
    headers = send_test_audio.audio_chunk_headers("stream", 2, 40, True)

    assert headers == {
        "Content-Type": "application/octet-stream",
        "X-AIDA-Audio-Stream": "stream",
        "X-AIDA-Audio-Sequence": "2",
        "X-AIDA-Audio-Timestamp-Ms": "40",
        "X-AIDA-Audio-Format": "pcm_s16le",
        "X-AIDA-Audio-Rate": "16000",
        "X-AIDA-Audio-Channels": "1",
        "X-AIDA-Audio-Final": "1",
    }


def test_compare_summary_reports_only_mismatched_values():
    expected = {"stream_bytes": 6, "stream_chunks": 3, "gaps": 1, "sha256": "abc"}
    actual = {
        "session_id": "s1",
        "stream_id": "stream",
        "stream_bytes": 6,
        "stream_chunks": 3,
        "gaps": 1,
        "sha256": "def",
        "final": True,
    }

    assert send_test_audio.compare_summary("s1", "stream", expected, actual) == ["sha256: expected 'abc', got 'def'"]


def test_audio_stream_summary_path_percent_encodes_stream_id():
    path = send_test_audio.audio_stream_summary_path("session", "mic/front?#%")

    assert path == "/v1/sessions/session/audio/streams/mic%2Ffront%3F%23%25"


def test_create_test_session_uses_unique_participant_ids():
    class Response:
        status_code = 201
        text = ""

        def json(self):
            return {"session_id": "session"}

    class Client:
        def __init__(self):
            self.payloads = []

        def post(self, path, json):
            self.payloads.append(json)
            return Response()

    client = Client()

    assert send_test_audio.create_test_session(client) == "session"
    assert send_test_audio.create_test_session(client) == "session"
    first_ids = [participant["participant_id"] for participant in client.payloads[0]["participants"]]
    second_ids = [participant["participant_id"] for participant in client.payloads[1]["participants"]]
    assert first_ids != second_ids
    assert "audio-test-p1" not in first_ids
