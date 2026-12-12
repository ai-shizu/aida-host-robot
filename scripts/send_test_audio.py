#!/usr/bin/env python3
"""Send deterministic test PCM to a running AIDA server and verify ingress accounting."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import uuid
from urllib.parse import quote

import httpx

from aida_server.audio_ingest import (
    AUDIO_CHANNELS,
    AUDIO_FORMAT,
    AUDIO_RATE,
    MAX_CHUNK_BYTES,
    STREAM_ID_MAX_CHARS,
)

BYTES_PER_SAMPLE = 2
DEFAULT_DURATION_MS = 1000
DEFAULT_CHUNK_MS = 100
DEFAULT_FREQUENCY_HZ = 440.0
DEFAULT_AMPLITUDE = 12000


def chunk_size_bytes(chunk_ms: int) -> int:
    max_chunk_ms = MAX_CHUNK_BYTES * 1000 // (AUDIO_RATE * BYTES_PER_SAMPLE)
    if not 1 <= chunk_ms <= max_chunk_ms:
        raise ValueError(f"chunk-ms must be between 1 and {max_chunk_ms}")
    return AUDIO_RATE * BYTES_PER_SAMPLE * chunk_ms // 1000


def generate_test_pcm(duration_ms: int, frequency_hz: float = DEFAULT_FREQUENCY_HZ, amplitude: int = DEFAULT_AMPLITUDE) -> bytes:
    if duration_ms < 1:
        raise ValueError("duration-ms must be positive")
    if frequency_hz <= 0:
        raise ValueError("frequency-hz must be positive")
    if not 1 <= amplitude <= 24000:
        raise ValueError("amplitude must be between 1 and 24000")

    frame_count = AUDIO_RATE * duration_ms // 1000
    pcm = bytearray()
    for index in range(frame_count):
        time_seconds = index / AUDIO_RATE
        carrier = math.sin(2.0 * math.pi * frequency_hz * time_seconds)
        harmonic = math.sin(4.0 * math.pi * frequency_hz * time_seconds)
        sample = int(amplitude * carrier + amplitude * 0.25 * harmonic)
        sample = max(-32768, min(32767, sample))
        pcm.extend(sample.to_bytes(BYTES_PER_SAMPLE, byteorder="little", signed=True))
    return bytes(pcm)


def chunk_pcm(pcm: bytes, chunk_bytes: int) -> list[bytes]:
    if not pcm or len(pcm) % BYTES_PER_SAMPLE:
        raise ValueError("pcm must be non-empty and sample-aligned")
    if chunk_bytes < BYTES_PER_SAMPLE or chunk_bytes % BYTES_PER_SAMPLE or chunk_bytes > MAX_CHUNK_BYTES:
        raise ValueError(f"chunk size must be even and between 2 and {MAX_CHUNK_BYTES} bytes")
    return [pcm[offset : offset + chunk_bytes] for offset in range(0, len(pcm), chunk_bytes)]


def stream_accounting(chunks: list[tuple[int, bytes]]) -> dict[str, int | str]:
    digest = hashlib.sha256()
    stream_bytes = 0
    gaps = 0
    next_sequence: int | None = None
    for sequence, payload in chunks:
        if next_sequence is not None:
            if sequence < next_sequence:
                raise ValueError("chunks must be ordered by sequence")
            gaps += sequence - next_sequence
        next_sequence = sequence + 1
        digest.update(payload)
        stream_bytes += len(payload)
    return {
        "stream_bytes": stream_bytes,
        "stream_chunks": len(chunks),
        "gaps": gaps,
        "sha256": digest.hexdigest(),
    }


def audio_chunk_headers(stream_id: str, sequence: int, timestamp_ms: int, final: bool) -> dict[str, str]:
    headers = {
        "Content-Type": "application/octet-stream",
        "X-AIDA-Audio-Stream": stream_id,
        "X-AIDA-Audio-Sequence": str(sequence),
        "X-AIDA-Audio-Timestamp-Ms": str(timestamp_ms),
        "X-AIDA-Audio-Format": AUDIO_FORMAT,
        "X-AIDA-Audio-Rate": str(AUDIO_RATE),
        "X-AIDA-Audio-Channels": str(AUDIO_CHANNELS),
    }
    if final:
        headers["X-AIDA-Audio-Final"] = "1"
    return headers


def audio_stream_summary_path(session_id: str, stream_id: str) -> str:
    return f"/v1/sessions/{session_id}/audio/streams/{quote(stream_id, safe='')}"


def create_test_session(client: httpx.Client) -> str:
    run_id = uuid.uuid4().hex[:12]
    response = client.post(
        "/v1/sessions",
        json={
            "participants": [
                {"participant_id": f"audio-test-{run_id}-p1", "display_name": "音声テストA", "consent_to_memory": False},
                {"participant_id": f"audio-test-{run_id}-p2", "display_name": "音声テストB", "consent_to_memory": False},
            ]
        },
    )
    if response.status_code != 201:
        raise RuntimeError(f"session creation failed with HTTP {response.status_code}: {response.text}")
    return response.json()["session_id"]


def send_audio_chunks(
    client: httpx.Client,
    session_id: str,
    stream_id: str,
    chunks: list[tuple[int, bytes]],
    chunk_ms: int,
) -> None:
    for position, (sequence, payload) in enumerate(chunks):
        final = position == len(chunks) - 1
        headers = audio_chunk_headers(stream_id, sequence, sequence * chunk_ms, final)
        response = client.post(f"/v1/sessions/{session_id}/audio/chunks", content=payload, headers=headers)
        if response.status_code != 200:
            raise RuntimeError(f"chunk {sequence} failed with HTTP {response.status_code}: {response.text}")
        acknowledgement = response.json()
        if acknowledgement.get("sequence") != sequence or acknowledgement.get("accepted_bytes") != len(payload):
            raise RuntimeError(f"chunk {sequence} acknowledgement did not match the submitted chunk")


def compare_summary(session_id: str, stream_id: str, expected: dict[str, int | str], actual: dict) -> list[str]:
    mismatches = []
    for key, expected_value in {
        "session_id": session_id,
        "stream_id": stream_id,
        "stream_bytes": expected["stream_bytes"],
        "stream_chunks": expected["stream_chunks"],
        "gaps": expected["gaps"],
        "sha256": expected["sha256"],
        "final": True,
    }.items():
        actual_value = actual.get(key)
        if actual_value != expected_value:
            mismatches.append(f"{key}: expected {expected_value!r}, got {actual_value!r}")
    return mismatches


def positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be positive")
    return parsed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-url", default=os.getenv("AIDA_SERVER_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--token", default=os.getenv("AIDA_API_TOKEN"), help="operator bearer token")
    parser.add_argument("--session-id", help="use an existing session instead of creating a test session")
    parser.add_argument("--stream-id", help="audio stream id; defaults to a unique test id")
    parser.add_argument("--duration-ms", type=positive_int, default=DEFAULT_DURATION_MS)
    parser.add_argument("--chunk-ms", type=positive_int, default=DEFAULT_CHUNK_MS)
    parser.add_argument("--frequency-hz", type=float, default=DEFAULT_FREQUENCY_HZ)
    parser.add_argument("--amplitude", type=int, default=DEFAULT_AMPLITUDE)
    parser.add_argument(
        "--skip-sequence",
        type=int,
        action="append",
        default=[],
        help="drop one interior sequence before posting; repeat to simulate several losses",
    )
    parser.add_argument("--timeout-s", type=float, default=5.0)
    args = parser.parse_args()

    if not args.token:
        print("error: pass --token or set AIDA_API_TOKEN", file=sys.stderr)
        return 2

    stream_id = args.stream_id or f"test-pcm-{uuid.uuid4().hex[:12]}"
    if not 1 <= len(stream_id) <= STREAM_ID_MAX_CHARS or not stream_id.isascii():
        print(f"error: stream id must be 1-{STREAM_ID_MAX_CHARS} ASCII characters", file=sys.stderr)
        return 2

    try:
        pcm = generate_test_pcm(args.duration_ms, frequency_hz=args.frequency_hz, amplitude=args.amplitude)
        chunks = chunk_pcm(pcm, chunk_size_bytes(args.chunk_ms))
        sequenced_chunks = list(enumerate(chunks))
        skipped = set(args.skip_sequence)
        last_sequence = len(sequenced_chunks) - 1
        invalid_skips = sorted(sequence for sequence in skipped if sequence <= 0 or sequence >= last_sequence)
        if invalid_skips:
            raise ValueError(f"skip-sequence values must be interior sequences 1..{last_sequence - 1}: {invalid_skips}")
        sent_chunks = [(sequence, payload) for sequence, payload in sequenced_chunks if sequence not in skipped]
        expected = stream_accounting(sent_chunks)

        with httpx.Client(base_url=args.server_url.rstrip("/"), timeout=args.timeout_s) as client:
            client.headers.update({"Authorization": f"Bearer {args.token}"})
            session_id = args.session_id or create_test_session(client)
            send_audio_chunks(client, session_id, stream_id, sent_chunks, args.chunk_ms)
            response = client.get(audio_stream_summary_path(session_id, stream_id))
            if response.status_code != 200:
                raise RuntimeError(f"stream summary failed with HTTP {response.status_code}: {response.text}")
            summary = response.json()

        mismatches = compare_summary(session_id, stream_id, expected, summary)
        if mismatches:
            print("error: server summary did not match local accounting", file=sys.stderr)
            for mismatch in mismatches:
                print(f"  {mismatch}", file=sys.stderr)
            return 1

        print(
            json.dumps(
                {
                    "session_id": session_id,
                    "stream_id": stream_id,
                    "stream_bytes": expected["stream_bytes"],
                    "stream_chunks": expected["stream_chunks"],
                    "skipped_sequences": sorted(skipped),
                    "gaps": expected["gaps"],
                    "sha256": expected["sha256"],
                    "final": True,
                },
                ensure_ascii=False,
                sort_keys=True,
            )
        )
        return 0
    except (ValueError, RuntimeError, httpx.HTTPError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
