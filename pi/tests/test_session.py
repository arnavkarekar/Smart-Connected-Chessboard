"""The game session: nothing advances unless the board says it moved."""

import pytest

from chessboard.link import BoardLink
from chessboard.session import GameSession, MoveRejected
from chessboard.simulator import VirtualBoard
from chessboard.transport import LoopbackTransport


async def session_for(cfg, **board_kwargs):
    boards: list[VirtualBoard] = []

    def factory():
        board = VirtualBoard(cfg.geometry, cfg.motion, time_scale=400.0,
                             **board_kwargs)
        boards.append(board)
        return LoopbackTransport(board)

    link = BoardLink(factory, cfg.board)
    await link.start()
    return GameSession(cfg, link), link, boards


async def test_a_move_is_played_and_committed(fast_cfg):
    session, link, _ = await session_for(fast_cfg)
    record = await session.play("e4")
    assert record.san == "e4"
    assert record.result["ok"]
    assert session.state_wire()["fen"].startswith(
        "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b")
    await link.stop()


async def test_coordinate_notation_works_too(fast_cfg):
    session, link, _ = await session_for(fast_cfg)
    record = await session.play("g1f3")
    assert record.san == "Nf3"
    await link.stop()


async def test_an_illegal_move_changes_nothing(fast_cfg):
    session, link, _ = await session_for(fast_cfg)
    before = session.state_wire()["fen"]
    with pytest.raises(MoveRejected) as excinfo:
        await session.play("e5")
    assert excinfo.value.code == "illegal"
    assert "legal" in excinfo.value.detail
    assert session.state_wire()["fen"] == before
    await link.stop()


async def test_nonsense_is_rejected(fast_cfg):
    session, link, _ = await session_for(fast_cfg)
    with pytest.raises(MoveRejected):
        await session.play("banana")
    await link.stop()


async def test_a_board_failure_leaves_the_position_alone(fast_cfg):
    """The point of the whole handshake."""
    session, link, boards = await session_for(fast_cfg, fail_after=2)
    before = session.state_wire()["fen"]
    with pytest.raises(MoveRejected) as excinfo:
        await session.play("e4")
    assert excinfo.value.code == "E_LIMIT"
    assert "has not been changed" in excinfo.value.reason
    assert session.state_wire()["fen"] == before
    assert session.history == []
    await link.stop()


async def test_recovering_after_a_failure(fast_cfg):
    session, link, boards = await session_for(fast_cfg, fail_after=2)
    with pytest.raises(MoveRejected):
        await session.play("e4")
    # The fault was one-shot; the same move now works.
    record = await session.play("e4")
    assert record.result["ok"]
    assert len(session.history) == 1
    await link.stop()


async def test_a_disconnected_board_refuses_to_pretend(fast_cfg):
    session, link, _ = await session_for(fast_cfg)
    await link.stop()
    with pytest.raises(MoveRejected) as excinfo:
        await session.play("e4")
    assert excinfo.value.code == "disconnected"
    await link.stop()


async def test_dry_run_plans_without_driving(fast_cfg):
    session, link, _ = await session_for(fast_cfg)
    await link.stop()
    session.dry_run = True
    record = await session.play("e4")
    assert record.result["ok"]
    assert session.state_wire()["side_to_move"] == "black"
    await link.stop()


async def test_the_engine_plays_the_other_side(fast_cfg):
    session, link, _ = await session_for(fast_cfg)
    await session.play("e4")
    assert session.awaiting_engine
    record = await session.play_engine_move()
    assert record.by == "engine"
    assert record.color == "black"
    assert not session.awaiting_engine
    await link.stop()


async def test_a_capture_lands_in_the_graveyard(fast_cfg):
    session, link, _ = await session_for(fast_cfg)
    session.reset(white="human", black="human")
    for move in ("e4", "d5", "exd5"):
        await session.play(move)
    graveyard = session.state_wire()["graveyard"]
    assert len(graveyard) == 1
    assert graveyard[0]["piece"] == "p"
    assert graveyard[0]["cell"].startswith("<"), "it must be off the board"
    await link.stop()


async def test_undo_puts_the_piece_back(fast_cfg):
    session, link, _ = await session_for(fast_cfg)
    session.reset(white="human", black="human")
    await session.play("e4")
    assert len(session.history) == 1
    result = await session.undo()
    assert result["undone"] == "e4"
    assert result["fen"].startswith(
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w")
    assert session.history == []
    await link.stop()


async def test_undo_of_a_capture_brings_the_piece_back_from_the_graveyard(fast_cfg):
    session, link, _ = await session_for(fast_cfg)
    session.reset(white="human", black="human")
    for move in ("e4", "d5", "exd5"):
        await session.play(move)
    await session.undo()
    assert session.state_wire()["graveyard"] == []
    assert session.state_wire()["fen"].split()[0].count("p") == 8
    await link.stop()


async def test_undo_refuses_castling_rather_than_guessing(fast_cfg):
    session, link, _ = await session_for(fast_cfg)
    session.reset(white="human", black="human",
                  fen="r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
    await session.play("O-O")
    with pytest.raises(MoveRejected) as excinfo:
        await session.undo()
    assert excinfo.value.code == "unsupported"
    await link.stop()


async def test_undo_with_no_moves_is_refused(fast_cfg):
    session, link, _ = await session_for(fast_cfg)
    with pytest.raises(MoveRejected):
        await session.undo()
    await link.stop()


async def test_preview_plans_without_playing(fast_cfg):
    session, link, _ = await session_for(fast_cfg)
    before = session.state_wire()["fen"]
    preview = session.preview("Nf3")
    assert preview["san"] == "Nf3"
    assert [s["kind"] for s in preview["plan"]["steps"]] == [
        "park", "transfer", "restore"]
    assert session.state_wire()["fen"] == before
    await link.stop()


async def test_resync_replaces_the_position(fast_cfg):
    session, link, _ = await session_for(fast_cfg)
    session.resync("8/8/8/4k3/8/8/8/4K3 w - - 0 1")
    assert session.state_wire()["fen"].startswith("8/8/8/4k3")
    await link.stop()


async def test_the_state_snapshot_has_what_the_dashboard_needs(fast_cfg):
    session, link, _ = await session_for(fast_cfg)
    state = session.state_wire()
    for key in ("fen", "board", "side_to_move", "status", "in_check",
                "legal_moves", "legal_san", "controllers", "engine",
                "history", "graveyard", "busy", "awaiting_engine"):
        assert key in state, f"missing {key}"
    assert len(state["board"]) == 8 and len(state["board"][0]) == 8
    assert state["board"][0][0] == "r"      # a8 from black's back rank
    assert state["board"][7][4] == "K"      # e1
    assert len(state["legal_moves"]) == 20
    await link.stop()


async def test_pgn_comes_out(fast_cfg):
    session, link, _ = await session_for(fast_cfg)
    session.reset(white="human", black="human")
    await session.play("e4")
    await session.play("e5")
    pgn = session.pgn()
    assert "1. e4 e5" in pgn
    await link.stop()


async def test_a_whole_short_game_plays_through(fast_cfg):
    """Legal mate in four, every move physically executed."""
    session, link, _ = await session_for(fast_cfg)
    session.reset(white="human", black="human")
    for move in ("e4", "e5", "Bc4", "Nc6", "Qh5", "Nf6", "Qxf7"):
        await session.play(move)
    state = session.state_wire()
    assert state["status"] == "checkmate"
    assert len(session.history) == 7
    assert len(state["graveyard"]) == 1
    await link.stop()
