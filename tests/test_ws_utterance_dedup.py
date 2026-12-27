"""WebSocket reconnect must not store a resent utterance twice."""

from __future__ import annotations

from fastapi.testclient import TestClient

from aida_server.api import create_app

API_TOKEN = "test-api-token"
HEADERS = {"Authorization": f"Bearer {API_TOKEN}"}


def _session(client: TestClient, participants) -> str:
    response = client.post(
        "/v1/sessions",
        json={"participants": [profile.model_dump(mode="json") for profile in participants]},
    )
    assert response.status_code == 201, response.text
    return response.json()["session_id"]


def _transcript(client: TestClient, session_id: str) -> list[str]:
    state = client.get(f"/v1/sessions/{session_id}").json()
    return [item["text"] for item in state["transcript"]]


def test_resent_utterance_after_reconnect_is_deduplicated(service, participants):
    client = TestClient(create_app(service, api_token=API_TOKEN), headers=HEADERS)
    session_id = _session(client, participants)
    first = {"type": "utterance", "utterance_id": "turn-1", "payload": {"speaker_id": "p1", "text": "旅行が好き"}}

    with client.websocket_connect(f"/v1/ws/{session_id}", headers=HEADERS) as websocket:
        websocket.send_json(first)
        accepted = websocket.receive_json()
        assert accepted["type"] == "utterance.accepted"
        assert accepted["duplicate"] is False
    # Connection dropped after the server stored the utterance but before the client saw the ack.

    with client.websocket_connect(f"/v1/ws/{session_id}", headers=HEADERS) as websocket:
        websocket.send_json(first)
        resent = websocket.receive_json()
        assert resent["type"] == "utterance.accepted"
        assert resent["duplicate"] is True
        assert resent["utterance_id"] == "turn-1"
        assert resent["keywords"] == accepted["keywords"]

        # Same id inside the payload (client_msg_id) is recognised too.
        websocket.send_json(
            {"type": "utterance", "payload": {"speaker_id": "p1", "text": "旅行が好き", "client_msg_id": "turn-1"}}
        )
        assert websocket.receive_json()["duplicate"] is True

        # A distinct utterance with a new id is processed normally.
        websocket.send_json(
            {"type": "utterance", "utterance_id": "turn-2", "payload": {"speaker_id": "p2", "text": "音楽も好き"}}
        )
        second = websocket.receive_json()
        assert second["type"] == "utterance.accepted"
        assert second["duplicate"] is False

    assert _transcript(client, session_id) == ["旅行が好き", "音楽も好き"]


def test_utterances_without_id_keep_previous_behaviour(service, participants):
    client = TestClient(create_app(service, api_token=API_TOKEN), headers=HEADERS)
    session_id = _session(client, participants)
    message = {"type": "utterance", "payload": {"speaker_id": "p1", "text": "旅行が好き"}}

    for _ in range(2):
        with client.websocket_connect(f"/v1/ws/{session_id}", headers=HEADERS) as websocket:
            websocket.send_json(message)
            accepted = websocket.receive_json()
            assert accepted["type"] == "utterance.accepted"
            assert "duplicate" not in accepted
            assert "utterance_id" not in accepted

    assert _transcript(client, session_id) == ["旅行が好き", "旅行が好き"]


def test_same_utterance_id_in_other_session_is_not_duplicate(service, participants):
    client = TestClient(create_app(service, api_token=API_TOKEN), headers=HEADERS)
    message = {"type": "utterance", "utterance_id": "turn-1", "payload": {"speaker_id": "p1", "text": "旅行が好き"}}
    for _ in range(2):
        session_id = _session(client, participants)
        with client.websocket_connect(f"/v1/ws/{session_id}", headers=HEADERS) as websocket:
            websocket.send_json(message)
            assert websocket.receive_json()["duplicate"] is False
        assert _transcript(client, session_id) == ["旅行が好き"]

