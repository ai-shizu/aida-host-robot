from __future__ import annotations

import asyncio
import base64
import json
import time
import zlib

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from aida_server.api import WebSocketAudioSender, create_app
from aida_server.audio import AudioSendError, BodyAudioTransferService, NoBodyReceiverError, prepare_audio_transfer

API_TOKEN = "test-api-token"
GOLDEN_PCM_HEX = "0000e80318fcff7f00803930c7cf0100ffff0000"
GOLDEN_PCM = bytes.fromhex(GOLDEN_PCM_HEX)
GOLDEN_BASE64 = "AADoAxj8/38AgDkwx88BAP//AAA="
GOLDEN_CRC32 = "14693f5c"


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


def audio_payload(pcm: bytes, audio_id: str | None = "test-audio", gain: float | None = None) -> dict:
    payload = {
        "sample_rate_hz": 16000,
        "channels": 1,
        "sample_format": "pcm_s16le",
        "pcm_base64": base64.b64encode(pcm).decode("ascii"),
    }
    if audio_id is not None:
        payload["audio_id"] = audio_id
    if gain is not None:
        payload["gain"] = gain
    return payload


def crc32_hex(pcm: bytes) -> str:
    return f"{zlib.crc32(pcm) & 0xFFFFFFFF:08x}"


def receive_exact_transfer(websocket, pcm_by_audio_id: dict[str, bytes]) -> str:
    start = websocket.receive_json()
    audio_id = start["audio_id"]
    pcm = pcm_by_audio_id[audio_id]
    assert start == {
        "type": "audio.start",
        "audio_id": audio_id,
        "sample_rate_hz": 16000,
        "channels": 1,
        "sample_format": "pcm_s16le",
        "frame_count": len(pcm) // 2,
        "chunk_count": (len(pcm) + 2047) // 2048,
        "chunk_frames": 1024,
        "gain": 0.8,
        "crc32": crc32_hex(pcm),
    }
    chunks = [websocket.receive_bytes() for _ in range(start["chunk_count"])]
    assert b"".join(chunks) == pcm
    end = websocket.receive_json()
    assert end == {
        "type": "audio.end",
        "audio_id": audio_id,
        "frame_count": len(pcm) // 2,
        "chunk_count": start["chunk_count"],
        "crc32": crc32_hex(pcm),
    }
    return audio_id


def wait_for_status_entry(client: TestClient, session_id: str, audio_id: str, expected_type: str) -> dict:
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline:
        response = client.get(f"/v1/sessions/{session_id}/audio/output/status")
        assert response.status_code == 200, response.text
        for entry in response.json()["statuses"]:
            if entry["audio_id"] == audio_id and entry["type"] == expected_type:
                return entry
        time.sleep(0.01)
    raise AssertionError(f"status {expected_type} for {audio_id} was not recorded")


def test_body_audio_transfer_exact_sequence_and_golden_vector(service, participants):
    client = make_client(service)
    created = create_session(client, participants)
    session_id = created["session_id"]
    payload = {
        "audio_id": "golden-vector",
        "sample_rate_hz": 16000,
        "channels": 1,
        "sample_format": "pcm_s16le",
        "pcm_base64": GOLDEN_BASE64,
    }

    with client.websocket_connect(f"/v1/body/{session_id}") as body:
        response = client.post(f"/v1/sessions/{session_id}/audio/output", json=payload)
        assert response.status_code == 202, response.text
        assert response.json() == {
            "audio_id": "golden-vector",
            "frame_count": 10,
            "byte_count": 20,
            "chunk_count": 1,
            "chunk_frames": 1024,
            "crc32": GOLDEN_CRC32,
        }

        assert body.receive_json() == {
            "type": "audio.start",
            "audio_id": "golden-vector",
            "sample_rate_hz": 16000,
            "channels": 1,
            "sample_format": "pcm_s16le",
            "frame_count": 10,
            "chunk_count": 1,
            "chunk_frames": 1024,
            "gain": 0.8,
            "crc32": GOLDEN_CRC32,
        }
        assert body.receive_bytes() == GOLDEN_PCM
        assert body.receive_json() == {
            "type": "audio.end",
            "audio_id": "golden-vector",
            "frame_count": 10,
            "chunk_count": 1,
            "crc32": GOLDEN_CRC32,
        }


def test_one_frame_audio_is_accepted(service, participants):
    client = make_client(service)
    session_id = create_session(client, participants)["session_id"]
    pcm = b"\x01\x00"

    with client.websocket_connect(f"/v1/body/{session_id}") as body:
        response = client.post(
            f"/v1/sessions/{session_id}/audio/output",
            json=audio_payload(pcm, audio_id="one-frame"),
        )
        assert response.status_code == 202, response.text
        assert response.json()["frame_count"] == 1
        assert response.json()["byte_count"] == 2
        assert response.json()["chunk_count"] == 1
        assert receive_exact_transfer(body, {"one-frame": pcm}) == "one-frame"


def test_body_audio_transfer_splits_1024_frame_chunks(service, participants):
    client = make_client(service)
    session_id = create_session(client, participants)["session_id"]
    pcm = bytes((index * 37 + 11) % 256 for index in range(2068))
    payload = audio_payload(pcm, audio_id="chunked", gain=1.0)

    with client.websocket_connect(f"/v1/body/{session_id}") as body:
        response = client.post(f"/v1/sessions/{session_id}/audio/output", json=payload)
        assert response.status_code == 202, response.text
        assert response.json()["chunk_count"] == 2

        start = body.receive_json()
        assert start["frame_count"] == 1034
        assert start["chunk_count"] == 2
        assert start["chunk_frames"] == 1024
        assert start["gain"] == 1.0
        first = body.receive_bytes()
        second = body.receive_bytes()
        assert first == pcm[:2048]
        assert second == pcm[2048:]
        assert len(first) == 2048
        assert len(second) == 20
        assert body.receive_json() == {
            "type": "audio.end",
            "audio_id": "chunked",
            "frame_count": 1034,
            "chunk_count": 2,
            "crc32": crc32_hex(pcm),
        }


def test_audio_ingest_accepts_twenty_second_maximum(service, participants):
    client = make_client(service)
    session_id = create_session(client, participants)["session_id"]
    pcm = b"\x00\x00" * 320000

    with client.websocket_connect(f"/v1/body/{session_id}") as body:
        response = client.post(f"/v1/sessions/{session_id}/audio/output", json=audio_payload(pcm, audio_id=None))
        assert response.status_code == 202, response.text
        receipt = response.json()
        assert receipt["audio_id"]
        assert receipt["frame_count"] == 320000
        assert receipt["byte_count"] == 640000
        assert receipt["chunk_count"] == 313

        start = body.receive_json()
        assert start["audio_id"] == receipt["audio_id"]
        sizes = [len(body.receive_bytes()) for _ in range(receipt["chunk_count"])]
        assert sizes[:-1] == [2048] * 312
        assert sizes[-1] == 1024
        end = body.receive_json()
        assert end["frame_count"] == 320000
        assert end["chunk_count"] == 313


def test_audio_ingest_treats_null_audio_id_as_omitted(service, participants):
    client = make_client(service)
    session_id = create_session(client, participants)["session_id"]
    payload = audio_payload(GOLDEN_PCM, audio_id=None)
    payload["audio_id"] = None

    with client.websocket_connect(f"/v1/body/{session_id}") as body:
        response = client.post(f"/v1/sessions/{session_id}/audio/output", json=payload)
        assert response.status_code == 202, response.text
        audio_id = response.json()["audio_id"]
        assert audio_id.startswith("audio-")
        assert receive_exact_transfer(body, {audio_id: GOLDEN_PCM}) == audio_id


def test_audio_ingest_rejects_malformed_audio_and_format(service, participants):
    client = make_client(service)
    session_id = create_session(client, participants)["session_id"]
    valid = audio_payload(GOLDEN_PCM)
    too_large = base64.b64encode(b"\x00\x00" * 320001).decode("ascii")
    cases = [
        {**valid, "pcm_base64": "not base64!!!"},
        {**valid, "pcm_base64": "あ"},
        {**valid, "pcm_base64": ""},
        {**valid, "pcm_base64": base64.b64encode(b"\x00").decode("ascii")},
        {**valid, "pcm_base64": too_large},
        {**valid, "pcm_base64": "A" * 853337},
        {**valid, "sample_rate_hz": 8000},
        {**valid, "channels": 2},
        {**valid, "sample_format": "pcm_f32le"},
        {**valid, "gain": 1.01},
        {**valid, "gain": -0.01},
        {**valid, "audio_id": ""},
        {**valid, "audio_id": "a" * 65},
        {**valid, "audio_id": "audio id"},
        {**valid, "audio_id": "audio.id"},
        {**valid, "audio_id": "音声"},
    ]

    for payload in cases:
        response = client.post(f"/v1/sessions/{session_id}/audio/output", json=payload)
        assert response.status_code == 422, response.text


def test_audio_ingest_auth_unknown_session_and_no_receiver(service, participants):
    client = make_client(service)
    created = create_session(client, participants)
    session_id = created["session_id"]
    payload = audio_payload(GOLDEN_PCM)
    unauthenticated = make_client(service, token=None)

    assert unauthenticated.post(f"/v1/sessions/{session_id}/audio/output", json=payload).status_code == 401
    assert (
        unauthenticated.post(f"/v1/sessions/{session_id}/audio/output", json=payload, headers=bearer("wrong-token")).status_code
        == 401
    )
    participant_token = created["participant_tokens"]["p1"]
    assert (
        unauthenticated.post(f"/v1/sessions/{session_id}/audio/output", json=payload, headers=bearer(participant_token)).status_code
        == 403
    )
    assert client.post("/v1/sessions/unknown/audio/output", json=payload).status_code == 404
    assert client.post(f"/v1/sessions/{session_id}/audio/output", json=payload).status_code == 503


def test_body_websocket_auth_and_unknown_session(service, participants):
    client = make_client(service)
    created = create_session(client, participants)
    session_id = created["session_id"]
    participant_token = created["participant_tokens"]["p1"]
    unauthenticated = make_client(service, token=None)

    for headers, expected_code in [
        ({}, 4401),
        (bearer("wrong-token"), 4401),
        (bearer(participant_token), 4403),
    ]:
        with pytest.raises(WebSocketDisconnect) as excinfo:
            with unauthenticated.websocket_connect(f"/v1/body/{session_id}", headers=headers):
                pass
        assert excinfo.value.code == expected_code

    with pytest.raises(WebSocketDisconnect) as excinfo:
        with unauthenticated.websocket_connect("/v1/body/unknown", headers=bearer(API_TOKEN)):
            pass
    assert excinfo.value.code == 4404


def test_body_receiver_replacement_transfers_to_new_connection(service, participants):
    client = make_client(service)
    session_id = create_session(client, participants)["session_id"]

    with client.websocket_connect(f"/v1/body/{session_id}") as old_body:
        with client.websocket_connect(f"/v1/body/{session_id}") as new_body:
            close_message = old_body.receive()
            assert close_message["type"] == "websocket.close"
            assert close_message["code"] == 1012

            response = client.post(
                f"/v1/sessions/{session_id}/audio/output",
                json=audio_payload(GOLDEN_PCM, audio_id="replacement"),
            )
            assert response.status_code == 202, response.text
            assert receive_exact_transfer(new_body, {"replacement": GOLDEN_PCM}) == "replacement"


def test_body_audio_status_is_operator_visible(service, participants):
    client = make_client(service)
    session_id = create_session(client, participants)["session_id"]

    with client.websocket_connect(f"/v1/body/{session_id}") as body:
        response = client.post(
            f"/v1/sessions/{session_id}/audio/output",
            json=audio_payload(GOLDEN_PCM, audio_id="status-audio"),
        )
        assert response.status_code == 202, response.text
        receive_exact_transfer(body, {"status-audio": GOLDEN_PCM})

        body.send_json({"type": "audio.completed", "audio_id": "x" * 65, "detail": "ignored"})
        body.send_json({"type": "audio.accepted", "audio_id": "status-audio", "detail": "queued"})
        body.send_json({"type": "audio.completed", "audio_id": "status-audio", "detail": "done", "played_ms": 12})

        entry = wait_for_status_entry(client, session_id, "status-audio", "audio.completed")
        status_response = client.get(f"/v1/sessions/{session_id}/audio/output/status")
        status_payload = status_response.json()

        assert status_payload["session_id"] == session_id
        assert status_payload["receiver_connected"] is True
        assert len(status_payload["statuses"]) == 1
        assert entry["audio_id"] == "status-audio"
        assert entry["type"] == "audio.completed"
        assert entry["received_at"] > 0
        assert entry["details"]["detail"] == "done"
        assert entry["details"]["played_ms"] == 12


def test_new_transfer_clears_prior_status_for_reused_audio_id(service, participants):
    client = make_client(service)
    session_id = create_session(client, participants)["session_id"]

    with client.websocket_connect(f"/v1/body/{session_id}") as body:
        first_response = client.post(
            f"/v1/sessions/{session_id}/audio/output",
            json=audio_payload(GOLDEN_PCM, audio_id="reused-audio"),
        )
        assert first_response.status_code == 202, first_response.text
        receive_exact_transfer(body, {"reused-audio": GOLDEN_PCM})
        body.send_json({"type": "audio.completed", "audio_id": "reused-audio"})
        wait_for_status_entry(client, session_id, "reused-audio", "audio.completed")

        second_response = client.post(
            f"/v1/sessions/{session_id}/audio/output",
            json=audio_payload(GOLDEN_PCM, audio_id="reused-audio"),
        )
        assert second_response.status_code == 202, second_response.text
        receive_exact_transfer(body, {"reused-audio": GOLDEN_PCM})

        status_response = client.get(f"/v1/sessions/{session_id}/audio/output/status")
        assert status_response.status_code == 200, status_response.text
        assert status_response.json()["statuses"] == []


async def test_concurrent_audio_streams_are_serialized():
    class RecordingSender:
        def __init__(self) -> None:
            self.events = []
            self.first_chunk_entered = asyncio.Event()
            self.release_first_chunk = asyncio.Event()

        async def send_text(self, message: str) -> None:
            self.events.append(("text", json.loads(message)))

        async def send_bytes(self, message: bytes) -> None:
            if not self.first_chunk_entered.is_set():
                self.first_chunk_entered.set()
                await self.release_first_chunk.wait()
            self.events.append(("bytes", bytes(message)))

        async def close(self, code: int = 1000) -> None:
            pass

    service = BodyAudioTransferService()
    sender = RecordingSender()
    session_id = "serialized-session"
    await service.connect(session_id, sender)

    pcm_a = bytes((index * 31 + 17) % 256 for index in range(2068))
    pcm_b = bytes((index * 31 + 34) % 256 for index in range(2068))
    transfer_a = prepare_audio_transfer(pcm_a, gain=0.8, audio_id="stream-a")
    transfer_b = prepare_audio_transfer(pcm_b, gain=0.8, audio_id="stream-b")

    first_task = asyncio.create_task(service.stream(session_id, transfer_a))
    await asyncio.wait_for(sender.first_chunk_entered.wait(), timeout=1)
    second_task = asyncio.create_task(service.stream(session_id, transfer_b))
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    sender.release_first_chunk.set()
    receipts = await asyncio.gather(first_task, second_task)

    assert {receipt.audio_id for receipt in receipts} == {"stream-a", "stream-b"}
    stream_ids = []
    for kind, payload in sender.events:
        if kind == "bytes":
            stream_ids.append("bytes")
        else:
            stream_ids.append(f"{payload['type']}:{payload['audio_id']}")
    assert stream_ids == [
        "audio.start:stream-a",
        "bytes",
        "bytes",
        "audio.end:stream-a",
        "audio.start:stream-b",
        "bytes",
        "bytes",
        "audio.end:stream-b",
    ]


async def test_replacement_close_continues_when_old_receiver_stalls():
    class IdleSender:
        async def send_text(self, message: str) -> None:
            pass

        async def send_bytes(self, message: bytes) -> None:
            pass

        async def close(self, code: int = 1000) -> None:
            pass

    class StallClosingSender(IdleSender):
        def __init__(self) -> None:
            self.close_started = asyncio.Event()
            self.close_finished = asyncio.Event()
            self.release_close = asyncio.Event()
            self.close_codes = []

        async def close(self, code: int = 1000) -> None:
            self.close_codes.append(code)
            self.close_started.set()
            await self.release_close.wait()
            self.close_finished.set()

    service = BodyAudioTransferService()
    session_id = "replacement-stall-session"
    old_sender = StallClosingSender()
    await service.connect(session_id, old_sender)

    await service.connect(session_id, IdleSender())
    await asyncio.wait_for(old_sender.close_started.wait(), timeout=1)
    await asyncio.sleep(0.01)
    assert not old_sender.close_finished.is_set()

    old_sender.release_close.set()
    await asyncio.wait_for(old_sender.close_finished.wait(), timeout=1)
    assert old_sender.close_codes == [1012]


async def test_failed_transfer_closes_body_receiver():
    class FailingSender:
        def __init__(self) -> None:
            self.close_codes = []
            self.closed = asyncio.Event()

        async def send_text(self, message: str) -> None:
            raise AudioSendError("send failed")

        async def send_bytes(self, message: bytes) -> None:
            pass

        async def close(self, code: int = 1000) -> None:
            self.close_codes.append(code)
            self.closed.set()

    service = BodyAudioTransferService()
    sender = FailingSender()
    session_id = "failed-session"
    await service.connect(session_id, sender)
    transfer = prepare_audio_transfer(GOLDEN_PCM, gain=0.8, audio_id="failed-audio")

    with pytest.raises(NoBodyReceiverError):
        await service.stream(session_id, transfer)
    await asyncio.wait_for(sender.closed.wait(), timeout=1)

    assert sender.close_codes == [1011]
    assert service.status(session_id).receiver_connected is False


async def test_websocket_audio_sender_times_out_stalled_writes(monkeypatch):
    class HangingWebSocket:
        async def send_text(self, message: str) -> None:
            await asyncio.sleep(60)

        async def send_bytes(self, message: bytes) -> None:
            await asyncio.sleep(60)

    monkeypatch.setattr("aida_server.api.BODY_AUDIO_SEND_TIMEOUT_SECONDS", 0.01)
    sender = WebSocketAudioSender(HangingWebSocket())

    with pytest.raises(AudioSendError):
        await sender.send_text("start")
    with pytest.raises(AudioSendError):
        await sender.send_bytes(b"chunk")
