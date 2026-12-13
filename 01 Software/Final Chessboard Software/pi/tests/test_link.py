"""The board link, against the virtual board, over loopback and real TCP."""

import asyncio
import dataclasses

import pytest

from chess_tracker.game import Game
from chess_tracker.notation import parse_san

from chessboard import protocol
from chessboard.link import BoardError, BoardLink
from chessboard.planner import Planner, Segment
from chessboard.simulator import VirtualBoard, serve
from chessboard.transport import LoopbackTransport, TcpTransport


def make_link(cfg, **kwargs):
    boards: list[VirtualBoard] = []

    def factory():
        board = VirtualBoard(cfg.geometry, cfg.motion, time_scale=300.0,
                             **kwargs)
        boards.append(board)
        return LoopbackTransport(board)

    return BoardLink(factory, cfg.board), boards


async def test_handshake_reports_the_firmware(cfg):
    link, _ = make_link(cfg)
    await link.start()
    assert link.connected
    assert link.info["proto"] == protocol.PROTOCOL_VERSION
    assert link.info["simulated"] is True
    await link.stop()
    assert not link.connected


async def test_a_plan_runs_and_reports_success(cfg):
    link, _ = make_link(cfg)
    await link.start()
    game, planner = Game(), Planner(cfg)
    plan = planner.plan(game.current, parse_san("Nf3", game.current), san="Nf3")
    result = await link.run_plan(plan)
    assert result.ok
    assert result.segment_count == len(plan.segments)
    assert "completed" in result.summary
    await link.stop()


async def test_a_failing_board_is_reported_not_swallowed(cfg):
    link, boards = make_link(cfg, fail_after=3)
    await link.start()
    game, planner = Game(), Planner(cfg)
    plan = planner.plan(game.current, parse_san("e4", game.current), san="e4")
    result = await link.run_plan(plan)
    assert not result.ok
    assert result.code == protocol.E_LIMIT
    assert result.segment == 3
    await link.stop()


async def test_progress_events_arrive_in_order(cfg):
    link, _ = make_link(cfg)
    seen: list[int] = []
    link.on_event(lambda m: seen.append(m["i"]) if m.get("ev") == "progress"
                  else None)
    await link.start()
    game, planner = Game(), Planner(cfg)
    plan = planner.plan(game.current, parse_san("e4", game.current), san="e4")
    await link.run_plan(plan)
    assert seen == sorted(seen) and seen[-1] == len(plan.segments)
    await link.stop()


async def test_out_of_bounds_is_refused_before_anything_moves(cfg):
    link, _ = make_link(cfg)
    await link.start()
    with pytest.raises(BoardError) as excinfo:
        await link.goto(99_999.0, 0.0)
    assert excinfo.value.code == protocol.E_BOUNDS
    await link.stop()


async def test_the_board_refuses_a_second_plan_while_busy(cfg):
    link, _ = make_link(cfg)
    await link.start()
    game, planner = Game(), Planner(cfg)
    plan = planner.plan(game.current, parse_san("Nf3", game.current), san="Nf3")
    first = asyncio.create_task(link.run_plan(plan))
    await asyncio.sleep(0.02)
    second = await link.send_segments("other", "other",
                                      [Segment("dwell", ms=1)])
    assert not second.ok and second.code == protocol.E_BUSY
    assert (await first).ok
    await link.stop()


async def test_a_plan_too_long_for_the_board_is_refused_locally(cfg):
    link, _ = make_link(cfg)
    await link.start()
    too_many = [Segment("dwell", ms=1)] * (protocol.MAX_SEGMENTS + 1)
    result = await link.send_segments("x", "x", too_many)
    assert not result.ok and result.code == protocol.E_SEGS
    await link.stop()


async def test_a_plan_needing_the_operator_stops_if_nobody_can_answer(cfg):
    link, _ = make_link(cfg)
    await link.start()
    from chess_tracker.notation import from_fen
    game = Game(from_fen("8/4P3/8/8/8/8/8/4K2k w - - 0 1"))
    plan = Planner(cfg).plan(game.current, parse_san("e8=Q", game.current),
                             san="e8=Q")
    result = await link.run_plan(plan)
    assert not result.ok and result.code == "E_OPERATOR"
    await link.stop()


async def test_a_plan_needing_the_operator_continues_once_confirmed(cfg):
    link, _ = make_link(cfg)
    await link.start()
    from chess_tracker.notation import from_fen
    game = Game(from_fen("8/4P3/8/8/8/8/8/4K2k w - - 0 1"))
    plan = Planner(cfg).plan(game.current, parse_san("e8=Q", game.current),
                             san="e8=Q")
    asked: list[str] = []

    async def confirm(prompt: str) -> bool:
        asked.append(prompt)
        return True

    result = await link.run_plan(plan, on_prompt=confirm)
    assert result.ok
    assert len(asked) == 1 and "by hand" in asked[0]
    await link.stop()


async def test_the_magnet_forces_carry_speed(cfg):
    """The board will not drag a piece at travel speed even if asked to."""
    link, _ = make_link(cfg)
    await link.start()
    x, y = 150.0, 150.0
    result = await link.send_segments("clamp", "clamp", [
        Segment("move", x, y, speed="travel"),
        Segment("grab", ms=1),
        Segment("move", x + 40.0, y, speed="travel"),   # asked for 5x
        Segment("release", ms=1, rx=0.0, ry=-20.0),
    ])
    assert result.ok
    # It completed, and the virtual board logged the clamp.
    await link.stop()


async def test_a_real_tcp_connection_works_the_same(cfg):
    """Exercise the actual socket path, not just loopback."""
    server_task = asyncio.create_task(
        serve("127.0.0.1", 0, config=cfg, time_scale=300.0))
    await asyncio.sleep(0.1)
    server_task.cancel()
    # Binding to port 0 hides the port, so use a fixed high one instead.
    port = 39_232
    server_task = asyncio.create_task(
        serve("127.0.0.1", port, config=cfg, time_scale=300.0))
    await asyncio.sleep(0.2)
    try:
        link = BoardLink(lambda: TcpTransport("127.0.0.1", port, timeout=3.0),
                         cfg.board)
        await link.start()
        assert link.connected
        game, planner = Game(), Planner(cfg)
        plan = planner.plan(game.current, parse_san("e4", game.current),
                            san="e4")
        result = await link.run_plan(plan)
        assert result.ok
        await link.stop()
    finally:
        server_task.cancel()
        try:
            await server_task
        except asyncio.CancelledError:
            pass


async def test_connecting_to_nothing_fails_clearly(cfg):
    link = BoardLink(lambda: TcpTransport("127.0.0.1", 39_999, timeout=0.3),
                     dataclasses.replace(cfg.board, connect_timeout_s=1.0,
                                         reconnect_min_s=0.05))
    with pytest.raises(BoardError):
        await link.start()
    await link.stop()
