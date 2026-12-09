from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from aida_server.api import create_app

API_TOKEN = "test-api-token"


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


def test_http_api_decision_and_latency_metrics(service, participants):
    client = make_client(service)
    created = create_session(client, participants)
    session_id = created["session_id"]
    assert set(created["participant_tokens"]) == {"p1", "p2"}

    utterance_response = client.post(
        f"/v1/sessions/{session_id}/utterances",
        json={"speaker_id": "p1", "text": "コーヒーが好きです"},
    )
    assert utterance_response.status_code == 200
    assert "コーヒー" in utterance_response.json()["keywords"]

    decision_response = client.post(
        f"/v1/sessions/{session_id}/decision",
        json={"trigger": "silence", "silence_seconds": 8.0},
    )
    assert decision_response.status_code == 200, decision_response.text
    decision = decision_response.json()
    assert decision["mode"] == "common_ground"
    assert decision["speech"]["volume"] == "normal"
    assert decision["trace"]["total_ms"] < 2000

    metrics_response = client.get("/v1/metrics/latency")
    assert metrics_response.status_code == 200
    metrics = metrics_response.json()
    assert metrics["total"]["count"] == 1
    assert metrics["reaction_target_ms"] == 300
    assert metrics["reaction_ready"]["count"] == 1
    assert metrics["reaction_ready"]["max_ms"] < 300

    state_response = client.get(f"/v1/sessions/{session_id}")
    assert state_response.status_code == 200
    assert "participant_tokens" not in state_response.json()


def test_http_api_requires_bearer_token(service, participants):
    client = make_client(service, token=None)
    payload = {"participants": [profile.model_dump(mode="json") for profile in participants]}

    missing = client.post("/v1/sessions", json=payload)
    assert missing.status_code == 401
    assert missing.headers["www-authenticate"] == "Bearer"
    assert client.post("/v1/sessions", json=payload, headers=bearer("wrong-token")).status_code == 401
    assert client.get("/v1/metrics/latency").status_code == 401
    assert client.get("/health").status_code == 200

    assert client.post("/v1/sessions", json=payload, headers=bearer(API_TOKEN)).status_code == 201
    assert client.get("/v1/metrics/latency", headers=bearer(API_TOKEN)).status_code == 200


def test_memory_export_and_delete_api(service, participants):
    client = make_client(service)
    created = create_session(client, participants)
    session_id = created["session_id"]

    memory_response = client.get(f"/v1/sessions/{session_id}/memory/p1")
    assert memory_response.status_code == 200
    assert "コーヒー" in memory_response.json()["interests"]

    delete_response = client.delete(f"/v1/sessions/{session_id}/memory/p1")
    assert delete_response.status_code == 204
    assert client.get(f"/v1/sessions/{session_id}/memory/p1").status_code == 404


def test_memory_api_is_scoped_to_session_participants(service, participants):
    client = make_client(service)
    first = create_session(client, participants)
    first_session_id = first["session_id"]
    other_participants = [
        participants[0].model_copy(update={"participant_id": "p3"}),
        participants[1].model_copy(update={"participant_id": "p4"}),
    ]
    second = create_session(client, other_participants)
    second_session_id = second["session_id"]

    assert client.get(f"/v1/sessions/{first_session_id}/memory/p3").status_code == 404
    assert client.delete(f"/v1/sessions/{first_session_id}/memory/p3").status_code == 404
    assert client.get(f"/v1/sessions/{second_session_id}/memory/p3").status_code == 200


def test_participant_tokens_authorize_only_their_participant(service, participants):
    client = make_client(service)
    created = create_session(client, participants)
    session_id = created["session_id"]
    tokens = created["participant_tokens"]
    p1_headers = bearer(tokens["p1"])

    assert client.get(f"/v1/sessions/{session_id}", headers=p1_headers).status_code == 200
    assert client.get(f"/v1/sessions/{session_id}/memory/p1", headers=p1_headers).status_code == 200
    assert client.get(f"/v1/sessions/{session_id}/memory/p2", headers=p1_headers).status_code == 403
    assert client.delete(f"/v1/sessions/{session_id}/memory/p2", headers=p1_headers).status_code == 403

    own_utterance = client.post(
        f"/v1/sessions/{session_id}/utterances",
        json={"speaker_id": "p1", "text": "旅行が好きです"},
        headers=p1_headers,
    )
    assert own_utterance.status_code == 200
    other_utterance = client.post(
        f"/v1/sessions/{session_id}/utterances",
        json={"speaker_id": "p2", "text": "写真が好きです"},
        headers=p1_headers,
    )
    assert other_utterance.status_code == 403

    own_event = client.post(
        f"/v1/sessions/{session_id}/events",
        json={"event_type": "laughter", "speaker_id": "p1", "payload": {}},
        headers=p1_headers,
    )
    assert own_event.status_code == 200
    shared_event = client.post(
        f"/v1/sessions/{session_id}/events",
        json={"event_type": "silence", "payload": {"seconds": 3.0}},
        headers=p1_headers,
    )
    assert shared_event.status_code == 403

    decision = client.post(
        f"/v1/sessions/{session_id}/decision",
        json={"trigger": "manual"},
        headers=p1_headers,
    )
    assert decision.status_code == 403
    assert client.delete(f"/v1/sessions/{session_id}/memory/p1", headers=p1_headers).status_code == 204


def test_participant_tokens_do_not_cross_sessions(service, participants):
    client = make_client(service)
    first = create_session(client, participants)
    other_participants = [
        participants[0].model_copy(update={"participant_id": "p3"}),
        participants[1].model_copy(update={"participant_id": "p4"}),
    ]
    second = create_session(client, other_participants)

    first_token = first["participant_tokens"]["p1"]
    second_token = second["participant_tokens"]["p3"]
    assert (
        client.get(
            f"/v1/sessions/{second['session_id']}/memory/p3",
            headers=bearer(first_token),
        ).status_code
        == 401
    )
    assert (
        client.get(
            f"/v1/sessions/{first['session_id']}/memory/p1",
            headers=bearer(second_token),
        ).status_code
        == 401
    )


def test_non_ascii_operator_token_does_not_break_auth(service, participants):
    client = TestClient(create_app(service, api_token="運用-token"))
    payload = {"participants": [profile.model_dump(mode="json") for profile in participants]}

    response = client.post("/v1/sessions", json=payload, headers=bearer("wrong-token"))

    assert response.status_code == 401


def test_duplicate_session_and_participant_ids_are_rejected(service, participants):
    client = make_client(service)
    payload = {"participants": [profile.model_dump(mode="json") for profile in participants]}
    first = client.post("/v1/sessions", json={**payload, "session_id": "fixed"})
    assert first.status_code == 201
    duplicate_session = client.post("/v1/sessions", json={**payload, "session_id": "fixed"})
    assert duplicate_session.status_code == 409

    duplicated_participant = payload["participants"][1] | {"participant_id": "p1"}
    duplicate_participant = client.post(
        "/v1/sessions",
        json={"participants": [payload["participants"][0], duplicated_participant]},
    )
    assert duplicate_participant.status_code == 422


def test_websocket_accepts_utterance_and_decision(service, participants):
    client = make_client(service)
    created = create_session(client, participants)
    session_id = created["session_id"]

    with client.websocket_connect(f"/v1/ws/{session_id}", headers=bearer(API_TOKEN)) as websocket:
        websocket.send_json({"type": "utterance", "payload": {"speaker_id": "p1", "text": "旅行が好き"}})
        accepted = websocket.receive_json()
        assert accepted["type"] == "utterance.accepted"
        assert "旅行" in accepted["keywords"]

        websocket.send_json({"type": "decision", "payload": {"trigger": "silence", "silence_seconds": 9.0}})
        reaction_message = websocket.receive_json()
        assert reaction_message["type"] == "decision.reaction"
        reaction = reaction_message["reaction"]
        assert reaction["ready_ms"] < 300
        assert reaction["provisional"] is True
        assert reaction["motions"]

        message = websocket.receive_json()
        assert message["type"] == "decision"
        assert message["decision"]["decision_id"] == reaction["decision_id"]
        assert message["decision"]["tts"]["type"] == "tts.speak"
        assert message["decision"]["trace"]["reaction_ready_ms"] == reaction["ready_ms"]
        assert message["decision"]["trace"]["total_ms"] < 2000


def test_websocket_requires_token(service, participants):
    client = make_client(service)
    created = create_session(client, participants)
    session_id = created["session_id"]
    unauthenticated = make_client(service, token=None)

    with pytest.raises(WebSocketDisconnect):
        with unauthenticated.websocket_connect(f"/v1/ws/{session_id}"):
            pass
    with pytest.raises(WebSocketDisconnect):
        with unauthenticated.websocket_connect(f"/v1/ws/{session_id}?token={created['participant_tokens']['p1']}"):
            pass


def test_participant_websocket_is_limited_to_own_inputs(service, participants):
    client = make_client(service)
    created = create_session(client, participants)
    session_id = created["session_id"]
    participant_token = created["participant_tokens"]["p1"]
    participant_client = make_client(service, token=None)

    with participant_client.websocket_connect(f"/v1/ws/{session_id}", headers=bearer(participant_token)) as websocket:
        websocket.send_json({"type": "utterance", "payload": {"speaker_id": "p2", "text": "写真が好き"}})
        assert websocket.receive_json()["type"] == "error"

        websocket.send_json({"type": "utterance", "payload": {"speaker_id": "p1", "text": "旅行が好き"}})
        accepted = websocket.receive_json()
        assert accepted["type"] == "utterance.accepted"

        websocket.send_json({"type": "decision", "payload": {"trigger": "manual"}})
        assert websocket.receive_json()["type"] == "error"
