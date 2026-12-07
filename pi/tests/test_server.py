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
    # Shorter than it used to be: the knight's pawn now steps aside onto a
    # nearby square instead of making the trip out to the ring and back.
    assert body["plan"]["segment_count"] == 13


def test_an_injected_fault_rejects_the_move_and_keeps_the_position(client):
    before = client.get("/api/state").json()["game"]["fen"]
    client.post("/api/board/fault", params={"after": 1})
    response = client.post("/api/game/move", json={"move": "e4"})
    assert response.status_code == 409
    assert client.get("/api/state").json()["game"]["fen"] == before


def test_a_failed_move_does_not_leave_a_plan_looking_current(client):
    """A dead plan must not keep showing as the one being run.

    ``current_plan`` is what the dashboard draws as the live route, so a plan
    the board gave up on has to be cleared alongside ``busy``. Leaving it set
    showed the failed route over the board indefinitely.
    """
    client.post("/api/board/fault", params={"after": 1})
    assert client.post("/api/game/move", json={"move": "e4"}).status_code == 409
    state = client.get("/api/state").json()["game"]
    assert state["busy"] is False
    assert state["current_plan"] is None


def test_an_unknown_api_path_is_a_json_404_not_the_html_shell(client):
    """The SPA fallback must not answer for /api.

    It is registered for every GET the API did not claim, so without an
    exemption a mistyped endpoint came back 200 with index.html in it -- a
    client expecting JSON cannot tell that from a successful call.
    """
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/json")


def test_getting_a_post_only_endpoint_is_a_405_that_says_which_method(client):
    response = client.get("/api/game/move")
    assert response.status_code == 405
    assert "POST" in response.headers["allow"]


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
    # e4 is 4 files and 3 ranks from a1, which is the origin.
    assert body["device"]["state"]["x"] == pytest.approx(160.0, abs=0.5)
    assert body["device"]["state"]["y"] == pytest.approx(120.0, abs=0.5)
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


# ------------------------------------------------------------- calibration


@pytest.fixture
def cal_client(fast_cfg, tmp_path):
    """A client whose calibration writes to a throwaway config.json."""
    app = create_app(dataclasses.replace(fast_cfg, simulate=True),
                     tmp_path / "config.json")
    with TestClient(app) as c:
        app.state.service.time_scale = 400.0
        c.post("/api/board/connect", json={"simulate": True,
                                           "time_scale": 400.0})
        yield c


def test_calibration_reports_the_current_numbers(cal_client):
    body = cal_client.get("/api/calibration").json()
    assert body["a1_center_x_mm"] == 0.0
    assert body["a1_center_y_mm"] == 0.0
    assert body["piece_diameter_mm"] == 22.0
    # 40 / sqrt(2) - 22
    assert body["diagonal_clearance_mm"] == 6.28
    assert body["h8_center_mm"] == [280.0, 280.0]
    assert body["steps_per_mm"] == 80.0
    assert body["config_exists"] is False


def test_calibrating_a1_moves_where_squares_are(cal_client):
    cal_client.post("/api/calibration", json={"a1_center_x_mm": 84.5,
                                              "a1_center_y_mm": 81.0})
    body = cal_client.get("/api/state").json()
    assert body["geometry"]["a1_center_mm"] == [84.5, 81.0]
    assert body["calibration"]["h8_center_mm"] == [364.5, 361.0]


def test_calibration_changes_what_goto_square_targets(cal_client):
    cal_client.post("/api/calibration", json={"a1_center_x_mm": 92.0,
                                              "a1_center_y_mm": 92.0})
    cal_client.post("/api/board/goto-square", json={"square": "a1"})
    state = cal_client.get("/api/state").json()
    assert state["device"]["state"]["x"] == pytest.approx(92.0, abs=0.51)
    assert state["device"]["state"]["y"] == pytest.approx(92.0, abs=0.51)


def test_piece_diameter_drives_the_clearance_readout(cal_client):
    body = cal_client.post("/api/calibration",
                           json={"piece_diameter_mm": 30.0}).json()
    assert body["calibration"]["diagonal_clearance_mm"] == -1.72


def test_calibration_persists_to_config_json(cal_client, tmp_path):
    import json as _json
    body = cal_client.post("/api/calibration",
                           json={"a1_center_x_mm": 83.25}).json()
    path = tmp_path / "config.json"
    assert body["saved_to"] == str(path)
    saved = _json.loads(path.read_text())
    assert saved["geometry"]["a1_center_x_mm"] == 83.25
    # the other two are written alongside it, so a restart is self-consistent
    assert saved["geometry"]["piece_diameter_mm"] == 22.0


def test_calibration_leaves_the_rest_of_config_json_alone(cal_client, tmp_path):
    import json as _json
    path = tmp_path / "config.json"
    path.write_text(_json.dumps({
        "board": {"host": "chessboard.local", "port": 3232},
        "geometry": {"square_mm": 40.0, "a1_center_x_mm": 82.0},
        "engine": {"level": 4},
    }))
    cal_client.post("/api/calibration", json={"a1_center_x_mm": 85.0})
    saved = _json.loads(path.read_text())
    assert saved["board"] == {"host": "chessboard.local", "port": 3232}
    assert saved["engine"] == {"level": 4}
    assert saved["geometry"]["square_mm"] == 40.0
    assert saved["geometry"]["a1_center_x_mm"] == 85.0


def test_calibration_can_skip_persisting(cal_client, tmp_path):
    body = cal_client.post("/api/calibration",
                           json={"a1_center_x_mm": 90.0,
                                 "persist": False}).json()
    assert body["saved_to"] is None
    assert not (tmp_path / "config.json").exists()
    assert cal_client.get("/api/calibration").json()["a1_center_x_mm"] == 90.0


def test_an_empty_calibration_is_refused(cal_client):
    response = cal_client.post("/api/calibration", json={})
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "nothing_to_do"


def test_a_nonsense_piece_diameter_is_refused(cal_client):
    assert cal_client.post("/api/calibration",
                           json={"piece_diameter_mm": 0}).status_code == 422
    assert cal_client.post("/api/calibration",
                           json={"a1_center_x_mm": -5}).status_code == 422


def test_calibration_survives_a_restart(fast_cfg, tmp_path):
    from chessboard.config import Config
    app = create_app(dataclasses.replace(fast_cfg, simulate=True),
                     tmp_path / "config.json")
    with TestClient(app) as c:
        c.post("/api/calibration", json={"a1_center_x_mm": 86.75,
                                         "piece_diameter_mm": 24.0})
    reloaded = Config.load(tmp_path / "config.json")
    assert reloaded.geometry.a1_center_x_mm == 86.75
    assert reloaded.geometry.piece_diameter_mm == 24.0


# -------------------------------------------------- calibration from corners


def _square(x0, y0, pitch=40.0):
    """The four corner centres of a perfectly placed board."""
    return {
        "a1": [x0, y0],
        "h1": [x0 + 7 * pitch, y0],
        "a8": [x0, y0 + 7 * pitch],
        "h8": [x0 + 7 * pitch, y0 + 7 * pitch],
    }


def test_four_perfect_corners_recover_the_geometry(cal_client):
    body = cal_client.post("/api/calibration/corners",
                           json=_square(85.0, 79.0)).json()
    fit = body["fit"]
    assert fit["a1_center_x_mm"] == 85.0
    assert fit["a1_center_y_mm"] == 79.0
    assert fit["square_mm"] == 40.0
    assert fit["worst_residual_mm"] == 0.0
    assert body["warnings"] == []
    assert body["applied"] is True
    assert body["calibration"]["h8_center_mm"] == [365.0, 359.0]


def test_a_measured_pitch_is_applied_and_flagged(cal_client):
    body = cal_client.post("/api/calibration/corners",
                           json=_square(82.0, 82.0, pitch=39.6)).json()
    assert body["fit"]["square_mm"] == 39.6
    assert body["calibration"]["square_mm"] == 39.6
    assert any("steps/mm" in w for w in body["warnings"])


def test_a_rotated_plate_is_reported_not_absorbed(cal_client):
    corners = _square(82.0, 82.0)
    # Lift the h-file end of both rank edges: the plate sits skewed.
    corners["h1"] = [362.0, 86.0]
    corners["h8"] = [362.0, 366.0]
    body = cal_client.post("/api/calibration/corners", json=corners).json()
    assert body["fit"]["rotation_x_deg"] > 0.3
    assert any("rotated" in w for w in body["warnings"])


def test_corners_in_the_wrong_order_are_refused(cal_client):
    corners = _square(82.0, 82.0)
    corners["a1"], corners["h1"] = corners["h1"], corners["a1"]
    response = cal_client.post("/api/calibration/corners", json=corners)
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "corners_reversed"


def test_a_sloppy_corner_is_called_out(cal_client):
    corners = _square(82.0, 82.0)
    corners["a8"] = [86.0, 366.0]      # 4 mm off its centre
    body = cal_client.post("/api/calibration/corners", json=corners).json()
    assert body["fit"]["worst_residual_mm"] >= 1.5
    assert any("do not sit on one grid" in w for w in body["warnings"])


def test_corners_can_be_previewed_without_applying(cal_client):
    body = cal_client.post("/api/calibration/corners",
                           json={**_square(90.0, 90.0), "apply": False}).json()
    assert body["applied"] is False and body["saved_to"] is None
    assert body["fit"]["a1_center_x_mm"] == 90.0
    # nothing moved
    assert body["calibration"]["a1_center_x_mm"] == 0.0


def test_corner_calibration_persists_the_pitch(cal_client, tmp_path):
    import json as _json
    cal_client.post("/api/calibration/corners",
                    json=_square(83.0, 81.0, pitch=40.2))
    saved = _json.loads((tmp_path / "config.json").read_text())["geometry"]
    assert saved["a1_center_x_mm"] == 83.0
    assert saved["square_mm"] == 40.2


def test_pitch_is_judged_against_the_plate_not_the_last_calibration(cal_client):
    """Two calibrations in a row must not compare the second to the first."""
    first = cal_client.post("/api/calibration/corners",
                            json=_square(82.0, 82.0, pitch=39.6)).json()
    assert any("steps/mm" in w for w in first["warnings"])
    # square_mm is now 39.6. Measuring 39.6 again is still 1% off the plate,
    # so the warning has to persist rather than reading "0% off".
    second = cal_client.post("/api/calibration/corners",
                             json=_square(82.0, 82.0, pitch=39.6)).json()
    assert any("39.6 mm against a 40.0 mm plate" in w
               for w in second["warnings"]), second["warnings"]


def test_a_correct_pitch_raises_no_scale_warning(cal_client):
    body = cal_client.post("/api/calibration/corners",
                           json=_square(82.0, 82.0, pitch=40.0)).json()
    assert body["warnings"] == []


def test_motors_can_be_released_for_setting_the_origin(client):
    """Step one of calibration: motors off, slide the head onto a1 by hand."""
    assert client.post("/api/board/release").status_code == 200
    assert client.post("/api/board/set-origin").status_code == 200
    body = client.get("/api/state").json()
    assert body["device"]["state"]["homed"] is True
    assert body["device"]["state"]["x"] == 0.0
    assert body["device"]["state"]["y"] == 0.0


def test_the_graveyard_is_reachable_with_the_origin_on_a1(client):
    """The whole point of the negative envelope: captures have somewhere to go."""
    body = client.get("/api/state").json()
    assert body["geometry"]["unreachable_cells"] == []
    capacity = body["geometry"]["graveyard_capacity"]
    assert capacity["white"] >= 16 and capacity["black"] >= 16


# ------------------------------------------------------- parking between turns


def _head_cell(client):
    """Which cell the head is sitting on, as a square name or ring label."""
    from chessboard.config import Config
    from chessboard.geometry import BoardMap
    body = client.get("/api/state").json()
    state = body["device"]["state"]
    service = client.app.state.service
    bm = BoardMap(service.cfg.geometry)
    return min(bm.cells(),
               key=lambda c: (bm.center(c)[0] - state["x"]) ** 2
               + (bm.center(c)[1] - state["y"]) ** 2)


def test_the_head_parks_under_a_tile_after_a_move(client):
    """Never out on the ring: that is the end of the travel, near the frame."""
    client.post("/api/game/move", json={"move": "e4"})
    cell = _head_cell(client)
    assert cell.is_square, cell


def test_the_head_never_parks_on_a_piece(client):
    from chessboard.geometry import square_cell
    for move in ("e4", "e5", "Nf3", "Nc6"):
        client.post("/api/game/move", json={"move": move})
    service = client.app.state.service
    occupied = service.session.planner.occupancy(service.session.game.current)
    assert _head_cell(client) not in occupied


def test_the_head_stays_under_a_tile_all_game(client):
    """Every resting place, every move, inside the playing area."""
    from chessboard.geometry import BoardMap
    service = client.app.state.service
    bm = BoardMap(service.cfg.geometry)
    for move in ("e4", "e5", "Nf3", "Nc6", "Bb5", "a6", "Bxc6", "dxc6"):
        client.post("/api/game/move", json={"move": move})
        state = client.get("/api/state").json()["device"]["state"]
        assert bm.under_tile(state["x"], state["y"]), (move, state)


def test_the_head_does_not_sit_on_a1(client):
    """a1 holds a rook and is where the origin gets set."""
    from chessboard.geometry import square_cell
    client.post("/api/game/move", json={"move": "d4"})
    assert _head_cell(client) != square_cell(__import__(
        "chess_tracker.types", fromlist=["Square"]).Square.from_name("a1"))


def test_a_failed_park_does_not_undo_the_move(client):
    """Parking is tidying: it must never reject a move that already happened."""
    service = client.app.state.service
    original = service.session.link.goto

    async def explode(*args, **kwargs):
        raise RuntimeError("link dropped while parking")

    service.session.link.goto = explode
    try:
        body = client.post("/api/game/move", json={"move": "e4"})
        assert body.status_code == 200
        assert body.json()["move"]["san"] == "e4"
        assert body.json()["game"]["side_to_move"] == "black"
    finally:
        service.session.link.goto = original


# -------------------------------------------------------------- sandbox mode


def test_sandbox_moves_a_piece_anywhere(client):
    """No rules: a rook straight out through its own back rank's gap."""
    body = client.post("/api/game/move-piece",
                       json={"from": "a1", "to": "d5"})
    assert body.status_code == 200, body.text
    game = client.get("/api/state").json()["game"]
    fen = game["fen"].split()[0]
    assert fen.startswith("rnbqkbnr/pppppppp")
    # the rook is on d5 and gone from a1
    ranks = fen.split("/")
    assert ranks[3] == "3R4", ranks[3]
    assert ranks[7].startswith("1NBQKBNR"), ranks[7]


def test_sandbox_ignores_whose_turn_it_is(client):
    """Two white moves in a row, then a black one, all fine."""
    assert client.post("/api/game/move-piece",
                       json={"from": "e2", "to": "e4"}).status_code == 200
    assert client.post("/api/game/move-piece",
                       json={"from": "d2", "to": "d4"}).status_code == 200
    assert client.post("/api/game/move-piece",
                       json={"from": "e7", "to": "e5"}).status_code == 200


def test_sandbox_takes_the_occupant_to_the_graveyard(client):
    client.post("/api/game/move-piece", json={"from": "d1", "to": "d7"})
    game = client.get("/api/state").json()["game"]
    assert len(game["graveyard"]) == 1, game["graveyard"]


def test_sandbox_moves_blockers_out_of_the_way(client):
    """b1 to b3 has a pawn on b2 in the way; it must be parked and restored."""
    body = client.post("/api/game/move-piece", json={"from": "a1", "to": "a4"})
    assert body.status_code == 200, body.text
    kinds = [s["kind"] for s in body.json()["move"]["plan"]["steps"]]
    assert "park" in kinds and "restore" in kinds, kinds
    # the pawn is back where it started
    fen = client.get("/api/state").json()["game"]["fen"].split()[0]
    assert fen.split("/")[6] == "PPPPPPPP", fen


def test_sandbox_refuses_an_empty_square(client):
    response = client.post("/api/game/move-piece",
                           json={"from": "d4", "to": "d5"})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "empty_square"


def test_sandbox_refuses_a_move_to_the_same_square(client):
    response = client.post("/api/game/move-piece",
                           json={"from": "e2", "to": "e2"})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "no_move"


def test_the_park_endpoint_puts_the_head_somewhere_free(client):
    body = client.post("/api/board/park").json()
    assert body["parked_on"] is not None


# ---------------------------------------------------------------- manual mode


def _manual(client, side):
    return client.post("/api/game/manual", json={"hand_side": side})


def test_manual_mode_does_not_drive_the_gantry_for_your_side(client):
    """Your pieces you move yourself; the board is never told to."""
    _manual(client, "black")
    client.post("/api/game/move", json={"move": "e4"})     # gantry plays white
    before = client.get("/api/state").json()["device"]["state"]
    body = client.post("/api/game/move", json={"move": "e5"})  # you play black
    assert body.status_code == 200, body.text
    assert body.json()["move"]["plan"] is None
    assert body.json()["move"]["result"] is None
    after = client.get("/api/state").json()["device"]["state"]
    assert (after["x"], after["y"]) == (before["x"], before["y"])


def test_manual_mode_still_advances_the_position(client):
    _manual(client, "black")
    for move in ("e4", "e5", "Nf3", "Nc6"):
        assert client.post("/api/game/move", json={"move": move}).status_code == 200
    fen = client.get("/api/state").json()["game"]["fen"]
    assert fen.startswith("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R")


def test_manual_mode_never_routes_under_your_pieces(client):
    """Their magnets would drag them, so routes go around, never through.

    Checked over every legal white move in a middlegame position, against
    every cell each route actually crosses -- not just where it stops.
    """
    from chess_tracker.notation import to_san
    from chess_tracker.rules import legal_moves
    from chessboard.geometry import square_cell

    _manual(client, "black")
    session = client.app.state.service.session
    for move in ("e4", "d5", "Nf3", "Nc6", "Bb5", "Qd6", "d4", "Bg4"):
        client.post("/api/game/move", json={"move": move})

    state = session.game.current
    occ = session.planner.occupancy(state)
    black = {c for c, p in occ.items() if p.color.name == "BLACK"}
    assert black, "no black pieces left to avoid"

    checked = crossings = 0
    for mv in legal_moves(state):
        if mv.piece.color.name != "WHITE":
            continue
        plan = session.planner.plan(
            state, mv, graveyard_used=dict(session.graveyard),
            san=to_san(mv, state), hand_side=session.hand_side,
        )
        # A captured piece is lifted off by hand before anything moves, so its
        # square is legitimately crossed afterwards -- it is empty by then.
        forbidden = black - {square_cell(mv.to_square)}
        for step in plan.steps:
            if step.route is None:
                continue
            crossed = [c for leg in step.route.legs
                       for c in leg.cells(include_start=True)]
            for cell in crossed:
                crossings += 1
                assert cell not in forbidden, (
                    f"{to_san(mv, state)}: {step.label} crosses "
                    f"{cell.label()}, which you own"
                )
        checked += 1
    assert checked > 10 and crossings > 50, (checked, crossings)


def test_manual_mode_asks_you_to_lift_the_captured_piece(client):
    _manual(client, "black")
    for move in ("e4", "d5"):
        client.post("/api/game/move", json={"move": move})
    body = client.post("/api/game/preview", json={"move": "exd5"}).json()
    kinds = [s["kind"] for s in body["plan"]["steps"]]
    assert "manual" in kinds, kinds
    assert body["plan"]["needs_operator"] is True
    manual_step = next(s for s in body["plan"]["steps"] if s["kind"] == "manual")
    assert "hand" in manual_step["label"]
    # It is not carried to the graveyard: it leaves the board in your hand.
    assert "capture" not in kinds


def test_manual_mode_can_be_turned_off_again(client):
    _manual(client, "black")
    assert client.get("/api/state").json()["game"]["hand_side"] == "black"
    _manual(client, None)
    assert client.get("/api/state").json()["game"]["hand_side"] is None
    body = client.post("/api/game/move", json={"move": "e4"})
    assert body.json()["move"]["plan"] is not None


def test_a_pending_prompt_refuses_the_next_move_instead_of_hanging(client):
    """A move while the board waits on you must fail fast, not block.

    The session lock is held for as long as the prompt goes unanswered -- up
    to ten minutes -- so without this the next move simply waits, which looks
    exactly like the game having seized up.
    """
    service = client.app.state.service
    session = service.session
    session.pending_prompt = "Lift the black pawn off d5, then confirm."
    try:
        body = client.post("/api/game/move", json={"move": "e4"})
        assert body.status_code == 409
        detail = body.json()["detail"]
        assert detail["code"] == "awaiting_operator"
        assert "d5" in detail["message"]
        # and the sandbox is guarded the same way
        other = client.post("/api/game/move-piece", json={"from": "e2", "to": "e4"})
        assert other.json()["detail"]["code"] == "awaiting_operator"
    finally:
        session.pending_prompt = None
    assert client.post("/api/game/move", json={"move": "e4"}).status_code == 200
