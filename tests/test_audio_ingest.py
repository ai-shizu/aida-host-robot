from __future__ import annotations

import hashlib

import pytest
from fastapi.testclient import TestClient

from aida_server.api import create_app
from aida_server.audio_ingest import AudioChunk, AudioStreamState

API_TOKEN = "test-api-token"
STREAM_ID = "test-stream"


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def make_client(service, token: str | None = API_TOKEN) -> TestClient:
    client = TestClient(create_app(service, api_token=API_TOKEN))
    if token is not None:
        client.headers.update(bearer(token))
    return client


def create_session(client: TestClient, participants) -> dict:
    response = client.post(
        "/v1/sessions",
        json={"participants": [profile.model_dump(mode="json") for profile in participants]},
    )
    assert response.status_code == 201, response.text
    return response.json()


def pcm_bytes(seed: int, size: int = 32) -> bytes:
    return bytes((seed + index) % 256 for index in range(size))


def audio_headers(
    stream_id: str = STREAM_ID,
    sequence: int = 0,
    timestamp_ms: int = 0,
    final: bool = False,
) -> dict[str, str]:
    headers = {
        "Content-Type": "application/octet-stream",
        "X-AIDA-Audio-Stream": stream_id,
        "X-AIDA-Audio-Sequence": str(sequence),
        "X-AIDA-Audio-Timestamp-Ms": str(timestamp_ms),
        "X-AIDA-Audio-Format": "pcm_s16le",
        "X-AIDA-Audio-Rate": "16000",
        "X-AIDA-Audio-Channels": "1",
    }
    if final:
        headers["X-AIDA-Audio-Final"] = "1"
    return headers


def post_chunk(
    client: TestClient,
    session_id: str,
    body: bytes,
    sequence: int = 0,
    stream_id: str = STREAM_ID,
    final: bool = False,
    headers: dict[str, str] | None = None,
):
    request_headers = audio_headers(stream_id=stream_id, sequence=sequence, timestamp_ms=sequence * 20, final=final)
    if headers:
        request_headers.update(headers)
    return client.post(f"/v1/sessions/{session_id}/audio/chunks", content=body, headers=request_headers)


def test_audio_chunks_deliver_in_order_and_hash_matches_summary(service, participants):
    client = make_client(service)
    session_id = create_session(client, participants)["session_id"]
    chunks = [pcm_bytes(0, 64), pcm_bytes(64, 64), pcm_bytes(128, 32)]
    digest = hashlib.sha256()
    accepted_bytes = 0

    for sequence, chunk in enumerate(chunks):
        final = sequence == len(chunks) - 1
        response = post_chunk(client, session_id, chunk, sequence=sequence, final=final)
        assert response.status_code == 200, response.text
        digest.update(chunk)
        accepted_bytes += len(chunk)
        assert response.json() == {
            "session_id": session_id,
            "stream_id": STREAM_ID,
            "sequence": sequence,
            "accepted_bytes": len(chunk),
            "stream_bytes": accepted_bytes,
            "stream_chunks": sequence + 1,
            "gaps": 0,
            "sha256": digest.hexdigest(),
            "final": final,
        }

    summary = client.get(f"/v1/sessions/{session_id}/audio/streams/{STREAM_ID}")
    assert summary.status_code == 200, summary.text
    assert summary.json() == {
        "session_id": session_id,
        "stream_id": STREAM_ID,
        "stream_bytes": accepted_bytes,
        "stream_chunks": len(chunks),
        "gaps": 0,
        "sha256": digest.hexdigest(),
        "final": True,
    }


def test_audio_ingress_requires_operator_token(service, participants):
    client = make_client(service, token=None)
    payload = {"participants": [profile.model_dump(mode="json") for profile in participants]}
    created = client.post("/v1/sessions", json=payload, headers=bearer(API_TOKEN)).json()
    session_id = created["session_id"]
    body = pcm_bytes(1)

    missing = post_chunk(client, session_id, body)
    assert missing.status_code == 401
    wrong = post_chunk(client, session_id, body, headers=bearer("wrong-token"))
    assert wrong.status_code == 401
    participant = post_chunk(client, session_id, body, headers=bearer(created["participant_tokens"]["p1"]))
    assert participant.status_code == 403

    accepted = post_chunk(client, session_id, body, headers=bearer(API_TOKEN))
    assert accepted.status_code == 200
    summary_url = f"/v1/sessions/{session_id}/audio/streams/{STREAM_ID}"
    assert client.get(summary_url).status_code == 401
    assert client.get(summary_url, headers=bearer("wrong-token")).status_code == 401
    assert client.get(summary_url, headers=bearer(created["participant_tokens"]["p1"])).status_code == 403
    assert client.get(summary_url, headers=bearer(API_TOKEN)).status_code == 200


def test_audio_ingress_rejects_wrong_session(service, participants):
    client = make_client(service)
    create_session(client, participants)

    response = post_chunk(client, "missing-session", pcm_bytes(1))

    assert response.status_code == 404
    assert response.json()["detail"] == "session not found"
    summary = client.get(f"/v1/sessions/missing-session/audio/streams/{STREAM_ID}")
    assert summary.status_code == 404
    assert summary.json()["detail"] == "session not found"


@pytest.mark.parametrize(
    ("header", "value"),
    [
        ("X-AIDA-Audio-Stream", ""),
        ("X-AIDA-Audio-Stream", "x" * 65),
        ("X-AIDA-Audio-Sequence", "not-a-number"),
        ("X-AIDA-Audio-Sequence", "-1"),
        ("X-AIDA-Audio-Sequence", str(2**32)),
        ("X-AIDA-Audio-Timestamp-Ms", "1.5"),
        ("X-AIDA-Audio-Format", "pcm_u8"),
        ("X-AIDA-Audio-Rate", "8000"),
        ("X-AIDA-Audio-Channels", "2"),
        ("X-AIDA-Audio-Final", "true"),
    ],
)
def test_audio_ingress_rejects_invalid_headers(service, participants, header, value):
    client = make_client(service)
    session_id = create_session(client, participants)["session_id"]

    response = post_chunk(client, session_id, pcm_bytes(1), headers={header: value})

    assert response.status_code == 400


@pytest.mark.parametrize("header", ["X-AIDA-Audio-Stream", "X-AIDA-Audio-Sequence", "X-AIDA-Audio-Timestamp-Ms"])
def test_audio_ingress_requires_headers(service, participants, header):
    client = make_client(service)
    session_id = create_session(client, participants)["session_id"]
    headers = audio_headers()
    del headers[header]

    response = client.post(f"/v1/sessions/{session_id}/audio/chunks", content=pcm_bytes(1), headers=headers)

    assert response.status_code == 400


def test_audio_ingress_rejects_non_octet_stream_content_type(service, participants):
    client = make_client(service)
    session_id = create_session(client, participants)["session_id"]

    response = post_chunk(client, session_id, pcm_bytes(1), headers={"Content-Type": "application/json"})

    assert response.status_code == 415


@pytest.mark.parametrize(("body", "status_code"), [(b"", 400), (b"abc", 400), (pcm_bytes(0, 16385), 413)])
def test_audio_ingress_validates_body_size_and_alignment(service, participants, body, status_code):
    client = make_client(service)
    session_id = create_session(client, participants)["session_id"]

    response = post_chunk(client, session_id, body)

    assert response.status_code == status_code


def test_audio_ingress_accepts_maximum_chunk_size(service, participants):
    client = make_client(service)
    session_id = create_session(client, participants)["session_id"]

    response = post_chunk(client, session_id, pcm_bytes(0, 16384))

    assert response.status_code == 200
    assert response.json()["accepted_bytes"] == 16384


def test_audio_stream_state_is_scoped_to_session_and_stream_id(service, participants):
    client = make_client(service)
    first_session = create_session(client, participants)["session_id"]
    second_session = create_session(client, participants)["session_id"]

    assert post_chunk(client, first_session, pcm_bytes(1), sequence=0).status_code == 200
    assert post_chunk(client, second_session, pcm_bytes(2), sequence=0).status_code == 200
    assert post_chunk(client, first_session, pcm_bytes(3), sequence=0, stream_id="other-stream").status_code == 200

    first_summary = client.get(f"/v1/sessions/{first_session}/audio/streams/{STREAM_ID}").json()
    second_summary = client.get(f"/v1/sessions/{second_session}/audio/streams/{STREAM_ID}").json()
    other_summary = client.get(f"/v1/sessions/{first_session}/audio/streams/other-stream").json()
    assert first_summary["stream_chunks"] == 1
    assert second_summary["stream_chunks"] == 1
    assert other_summary["stream_chunks"] == 1
    assert first_summary["sha256"] != second_summary["sha256"]


def test_audio_ingress_rejects_duplicate_and_out_of_order_sequences(service, participants):
    client = make_client(service)
    session_id = create_session(client, participants)["session_id"]

    assert post_chunk(client, session_id, pcm_bytes(0), sequence=0).status_code == 200
    duplicate = post_chunk(client, session_id, pcm_bytes(1), sequence=0)
    assert duplicate.status_code == 409
    assert post_chunk(client, session_id, pcm_bytes(2), sequence=2).status_code == 200
    out_of_order = post_chunk(client, session_id, pcm_bytes(3), sequence=1)
    assert out_of_order.status_code == 409

    summary = client.get(f"/v1/sessions/{session_id}/audio/streams/{STREAM_ID}").json()
    assert summary["stream_chunks"] == 2
    assert summary["gaps"] == 1
    assert summary["sha256"] == hashlib.sha256(pcm_bytes(0) + pcm_bytes(2)).hexdigest()


def test_audio_ingress_treats_first_sequence_as_baseline_and_counts_gaps(service, participants):
    client = make_client(service)
    session_id = create_session(client, participants)["session_id"]

    assert post_chunk(client, session_id, pcm_bytes(5), sequence=5).status_code == 200
    response = post_chunk(client, session_id, pcm_bytes(7), sequence=7)
    assert response.status_code == 200
    assert response.json()["gaps"] == 1
    assert post_chunk(client, session_id, pcm_bytes(8), sequence=8).status_code == 200

    summary = client.get(f"/v1/sessions/{session_id}/audio/streams/{STREAM_ID}").json()
    assert summary["gaps"] == 1
    assert summary["stream_chunks"] == 3


def test_audio_stream_summary_reflects_final_and_closed_stream(service, participants):
    client = make_client(service)
    session_id = create_session(client, participants)["session_id"]

    response = post_chunk(client, session_id, pcm_bytes(0), sequence=0, final=True)
    assert response.status_code == 200
    assert response.json()["final"] is True
    summary = client.get(f"/v1/sessions/{session_id}/audio/streams/{STREAM_ID}")
    assert summary.status_code == 200
    assert summary.json()["final"] is True

    assert post_chunk(client, session_id, pcm_bytes(1), sequence=1).status_code == 409


def test_audio_stream_summary_requires_existing_stream(service, participants):
    client = make_client(service)
    session_id = create_session(client, participants)["session_id"]

    response = client.get(f"/v1/sessions/{session_id}/audio/streams/missing-stream")

    assert response.status_code == 404
    assert response.json()["detail"] == "audio stream not found"


def test_final_audio_stream_drops_incremental_hash_state():
    payload = pcm_bytes(0, 30)
    state = AudioStreamState(stream_id="stream")

    state.accept(AudioChunk(stream_id="stream", sequence=0, timestamp_ms=0, payload=payload, final=True))

    assert state.sha256 == hashlib.sha256(payload).hexdigest()
    assert state._digest is None


def test_audio_stream_summary_supports_slash_stream_id(service, participants):
    client = make_client(service)
    session_id = create_session(client, participants)["session_id"]
    stream_id = "mic/front"

    assert post_chunk(client, session_id, pcm_bytes(0), stream_id=stream_id, final=True).status_code == 200

    response = client.get(f"/v1/sessions/{session_id}/audio/streams/mic%2Ffront")
    assert response.status_code == 200, response.text
    assert response.json()["stream_id"] == stream_id
