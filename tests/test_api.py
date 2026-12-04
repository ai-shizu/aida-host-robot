from __future__ import annotations

from fastapi.testclient import TestClient

from aida_server.api import create_app


def test_http_api_decision_and_latency_metrics(service, participants):
    client = TestClient(create_app(service))
    create_response = client.post(
        "/v1/sessions",
        json={"participants": [profile.model_dump(mode="json") for profile in participants]},
    )
    assert create_response.status_code == 201, create_response.text
    session_id = create_response.json()["session_id"]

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
    assert decision["speech"]["volume"] == "whisper"
    assert decision["trace"]["total_ms"] < 2000

    metrics_response = client.get("/v1/metrics/latency")
    assert metrics_response.status_code == 200
    metrics = metrics_response.json()
    assert metrics["total"]["count"] == 1
    assert metrics["reaction_target_ms"] == 300
    assert metrics["reaction_ready"]["count"] == 1
    assert metrics["reaction_ready"]["max_ms"] < 300


def test_memory_export_and_delete_api(service, participants):
    client = TestClient(create_app(service))
    create_response = client.post(
        "/v1/sessions",
        json={"participants": [profile.model_dump(mode="json") for profile in participants]},
    )
    session_id = create_response.json()["session_id"]

    memory_response = client.get(f"/v1/sessions/{session_id}/memory/p1")
    assert memory_response.status_code == 200
    assert "コーヒー" in memory_response.json()["interests"]

    delete_response = client.delete(f"/v1/sessions/{session_id}/memory/p1")
    assert delete_response.status_code == 204
    assert client.get(f"/v1/sessions/{session_id}/memory/p1").status_code == 404


def test_memory_api_is_scoped_to_session_participants(service, participants):
    client = TestClient(create_app(service))
    first_response = client.post(
        "/v1/sessions",
        json={"participants": [profile.model_dump(mode="json") for profile in participants]},
    )
    first_session_id = first_response.json()["session_id"]
    other_participants = [
        participants[0].model_copy(update={"participant_id": "p3"}),
        participants[1].model_copy(update={"participant_id": "p4"}),
    ]
    second_response = client.post(
        "/v1/sessions",
        json={"participants": [profile.model_dump(mode="json") for profile in other_participants]},
    )
    second_session_id = second_response.json()["session_id"]

    assert client.get(f"/v1/sessions/{first_session_id}/memory/p3").status_code == 404
    assert client.delete(f"/v1/sessions/{first_session_id}/memory/p3").status_code == 404
    assert client.get(f"/v1/sessions/{second_session_id}/memory/p3").status_code == 200


def test_duplicate_session_and_participant_ids_are_rejected(service, participants):
    client = TestClient(create_app(service))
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
    client = TestClient(create_app(service))
    create_response = client.post(
        "/v1/sessions",
        json={"participants": [profile.model_dump(mode="json") for profile in participants]},
    )
    session_id = create_response.json()["session_id"]

    with client.websocket_connect(f"/v1/ws/{session_id}") as websocket:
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
