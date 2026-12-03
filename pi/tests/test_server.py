"""The HTTP and WebSocket API."""

import dataclasses

import pytest
from fastapi.testclient import TestClient

from chessboard.server import create_app


@pytest.fixture
def client(fast_cfg):
    app = create_app(dataclasses.replace(fast_cfg, simulate=True))
    with TestClient(app) as c:
        app.state.service.time_scale = 400.0
        c.post("/api/board/connect", json={"simulate": True,
                                           "time_scale": 400.0})
        yield c


def test_health(client):
    body = client.get("/api/health").json()
    assert body["ok"] and body["connected"] and body["simulated"]


def test_state_has_every_section(client):
    body = client.get("/api/state").json()
    for key in ("game", "device", "geometry", "motion", "routing",
                "connection", "logs"):
        assert key in body
    assert body["motion"]["travel_multiplier"] == 5.0
    assert body["motion"]["carry_steps_per_s"] == 1250.0
    assert body["geometry"]["square_mm"] == 40.0


def test_a_move_round_trip(client):
    body = client.post("/api/game/move", json={"move": "e4"}).json()
    assert body["move"]["san"] == "e4"
    assert body["move"]["result"]["ok"]
    assert body["game"]["side_to_move"] == "black"


def test_an_illegal_move_is_a_409_with_the_legal_ones(client):
    response = client.post("/api/game/move", json={"move": "e5"})
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "illegal"
    assert "e4" in detail["legal"]


def test_preview_shows_the_knight_evacuation(client):
    body = client.post("/api/game/preview", json={"move": "Nf3"}).json()
    labels = [s["label"] for s in body["plan"]["steps"]]
    assert "aside" in labels[0]
    assert body["plan"]["needs_operator"] is False
    assert body["plan"]["segment_count"] == 15


def test_an_injected_fault_rejects_the_move_and_keeps_the_position(client):
    before = client.get("/api/state").json()["game"]["fen"]
    client.post("/api/board/fault", params={"after": 1})
    response = client.post("/api/game/move", json={"move": "e4"})
    assert response.status_code == 409
    assert client.get("/api/state").json()["game"]["fen"] == before


def test_the_engine_can_be_asked_for_a_move(client):
    client.post("/api/game/move", json={"move": "e4"})
    body = client.post("/api/game/engine-move").json()
    assert body["move"]["by"] == "engine"
    assert body["move"]["color"] == "black"


def test_a_new_game_resets_everything(client):
    client.post("/api/game/move", json={"move": "e4"})
    body = client.post("/api/game/new",
                       json={"white": "human", "black": "human",
                             "level": 2}).json()
    assert body["game"]["fen"].startswith(
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w")
    assert body["game"]["history"] == []
    assert body["game"]["controllers"] == {"white": "human", "black": "human"}


def test_board_controls(client):
    assert client.post("/api/board/set-origin").status_code == 200
    assert client.post("/api/board/magnet", json={"on": True}).status_code == 200
    assert client.post("/api/board/magnet", json={"on": False}).status_code == 200
    body = client.post("/api/board/goto-square",
                       json={"square": "e4"}).json()
    assert body["result"]["ok"]
    assert body["device"]["state"]["x"] == pytest.approx(242.0, abs=0.5)
    assert body["device"]["state"]["y"] == pytest.approx(202.0, abs=0.5)
    assert client.post("/api/board/jog",
                       json={"dx": 10.0, "dy": 0.0}).json()["result"]["ok"]
    assert client.post("/api/board/abort").status_code == 200


def test_a_jog_off_the_table_is_refused(client):
    client.post("/api/board/goto-square", json={"square": "h8"})
    response = client.post("/api/board/jog", json={"dx": 400.0, "dy": 400.0})
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "E_BOUNDS"


def test_a_bad_square_is_a_422(client):
    assert client.post("/api/board/goto-square",
                       json={"square": "z9"}).status_code == 422


def test_validation_rejects_a_bad_controller(client):
    assert client.post("/api/game/new",
                       json={"white": "cat"}).status_code == 422


def test_dry_run_can_be_toggled(client):
    assert client.post("/api/game/dry-run",
                       json={"dry_run": True}).json()["dry_run"] is True
    assert client.post("/api/game/dry-run",
                       json={"dry_run": False}).json()["dry_run"] is False


def test_undo_over_http(client):
    client.post("/api/game/new", json={"white": "human", "black": "human"})
    client.post("/api/game/move", json={"move": "e4"})
    body = client.post("/api/game/undo").json()
    assert body["undone"] == "e4"
    assert body["game"]["history"] == []


def test_pgn_download(client):
    client.post("/api/game/new", json={"white": "human", "black": "human"})
    client.post("/api/game/move", json={"move": "e4"})
    text = client.get("/api/game/pgn").text
    assert "1. e4" in text
    assert "Smart Chessboard" in text


def test_confirm_with_nothing_pending_is_a_409(client):
    assert client.post("/api/game/confirm",
                       json={"confirmed": True}).status_code == 409


def test_websocket_pushes_a_snapshot_then_events(client):
    with client.websocket_connect("/ws") as socket:
        snapshot = socket.receive_json()
        assert snapshot["type"] == "snapshot"
        assert snapshot["game"]["fen"]
        client.post("/api/game/move", json={"move": "e4"})
        kinds = set()
        for _ in range(40):
            kinds.add(socket.receive_json()["type"])
            if "move" in kinds:
                break
        assert "move" in kinds, f"only saw {kinds}"


def test_disconnecting_stops_moves(client):
    client.post("/api/board/disconnect")
    response = client.post("/api/game/move", json={"move": "e4"})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "disconnected"
