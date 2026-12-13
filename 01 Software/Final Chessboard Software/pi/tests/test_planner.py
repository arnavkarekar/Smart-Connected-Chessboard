"""Turning chess moves into segments, and the invariants that must hold."""

import math
import random

import pytest

from chess_tracker.game import Game, GameStatus
from chess_tracker.notation import from_fen, parse_san, to_san
from chess_tracker.rules import legal_moves
from chess_tracker.types import Color, PieceType, Square

from chessboard.geometry import BoardMap, Cell
from chessboard.planner import PlanError, Planner, Segment

S = Cell.from_square_name


@pytest.fixture
def planner(cfg):
    return Planner(cfg)


def plan_for(planner, game, san):
    move = parse_san(san, game.current)
    return planner.plan(game.current, move, san=san)


# ------------------------------------------------------------- the invariants


def check_invariants(plan, cfg):
    """Everything that must be true of any plan we hand the board."""
    bm = BoardMap(cfg.geometry)
    pitch = cfg.geometry.square_mm
    magnet = False
    head = None

    def to_cell(x, y):
        fx = (x - cfg.geometry.a1_center_x_mm) / pitch
        fy = (y - cfg.geometry.a1_center_y_mm) / pitch
        return fx, fy

    for index, seg in enumerate(plan.segments):
        if seg.kind == "move":
            assert bm.in_envelope(seg.x, seg.y), (
                f"segment {index} leaves the envelope"
            )
            if magnet:
                # A carried piece must travel at carry speed, along a centre
                # line, between two cell centres.
                assert seg.speed == "carry", (
                    f"segment {index} carries a piece at travel speed"
                )
                fx, fy = to_cell(seg.x, seg.y)
                assert abs(fx - round(fx)) < 1e-6 and abs(fy - round(fy)) < 1e-6, (
                    f"segment {index} stops between cells at ({seg.x}, {seg.y})"
                )
                if head is not None:
                    hx, hy = to_cell(*head)
                    df, dr = round(fx - hx), round(fy - hy)
                    assert df or dr
                    assert df == 0 or dr == 0 or abs(df) == abs(dr), (
                        f"segment {index} is not a rank, file or diagonal"
                    )
            else:
                assert seg.speed == "travel", (
                    f"segment {index} crawls with nothing attached"
                )
            head = (seg.x, seg.y)
        elif seg.kind == "grab":
            assert not magnet, f"segment {index} grabs twice"
            magnet = True
        elif seg.kind == "release":
            assert magnet, f"segment {index} releases nothing"
            magnet = False
            # The retreat must move the head away and stay in bounds.
            assert math.hypot(seg.rx, seg.ry) > 0
            assert head is not None
            assert bm.in_envelope(head[0] + seg.rx, head[1] + seg.ry)
            head = (head[0] + seg.rx, head[1] + seg.ry)
    assert not magnet, "the plan ends holding a piece"


def test_a_pawn_move_is_four_segments(planner, cfg):
    plan = plan_for(planner, Game(), "e4")
    kinds = [s.kind for s in plan.segments]
    assert kinds == ["move", "grab", "move", "release"]
    check_invariants(plan, cfg)


def test_the_blocked_knight_moves_the_pawn_and_puts_it_back(planner, cfg):
    """The behaviour the board is supposed to have for Ng1-f3."""
    plan = plan_for(planner, Game(), "Nf3")
    kinds = [s.kind for s in plan.steps]
    assert kinds == ["park", "transfer", "restore"]

    park, transfer, restore = plan.steps
    assert park.from_cell == S("g2")
    assert transfer.from_cell == S("g1") and transfer.to_cell == S("f3")
    assert restore.to_cell == S("g2")
    # The pawn goes back exactly where it came from.
    assert restore.to_cell == park.from_cell
    assert restore.from_cell == park.to_cell
    assert "blocked by g2" in " ".join(plan.notes)
    check_invariants(plan, cfg)


def test_an_unblocked_knight_needs_no_evacuation(planner, cfg):
    game = Game(from_fen("4k3/8/8/8/4N3/8/8/4K3 w - - 0 1"))
    plan = planner.plan(game.current, parse_san("Nf6", game.current), san="Nf6")
    assert [s.kind for s in plan.steps] == ["transfer"]
    assert len(plan.steps[0].route.legs) == 2
    check_invariants(plan, cfg)


def test_a_capture_sends_the_taken_piece_to_the_graveyard(planner, cfg):
    game = Game(from_fen(
        "rnbqkbnr/ppp1pppp/8/3p4/4P3/8/PPPP1PPP/RNBQKBNR w kq - 0 2"))
    plan = planner.plan(game.current, parse_san("exd5", game.current),
                        san="exd5")
    assert [s.kind for s in plan.steps] == ["capture", "transfer"]
    capture = plan.steps[0]
    assert capture.from_cell == S("d5")
    assert not capture.to_cell.is_square, "the captured pawn must leave the board"
    check_invariants(plan, cfg)


def test_en_passant_removes_the_pawn_that_is_not_on_the_target_square(planner, cfg):
    game = Game(from_fen(
        "rnbqkbnr/ppp1p1pp/8/3pPp2/8/8/PPPP1PPP/RNBQKBNR w kq f6 0 4"))
    plan = planner.plan(game.current, parse_san("exf6", game.current),
                        san="exf6")
    capture = plan.steps[0]
    assert capture.kind == "capture"
    assert capture.from_cell == S("f5"), "the captured pawn sits on f5, not f6"
    check_invariants(plan, cfg)


def test_castling_moves_the_rook_first_then_routes_the_king_around_it(planner, cfg):
    game = Game(from_fen("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1"))
    plan = planner.plan(game.current, parse_san("O-O", game.current), san="O-O")
    rook, king = plan.steps
    assert rook.from_cell == S("h1") and rook.to_cell == S("f1")
    assert king.from_cell == S("e1") and king.to_cell == S("g1")
    # The king must not be carried over the rook now sitting on f1.
    crossed = [c for leg in king.route.legs for c in leg.cells()]
    assert S("f1") not in crossed
    assert len(king.route.legs) >= 2, "the king has to go round, not through"
    check_invariants(plan, cfg)


def test_castling_with_pawns_still_on_the_second_rank(planner, cfg):
    """The realistic case: rank 2 is full, so the king uses the margin ring."""
    game = Game(from_fen(
        "rnbqk2r/pppppppp/8/8/8/8/PPPPPPPP/RNBQK2R w KQkq - 0 1"))
    plan = planner.plan(game.current, parse_san("O-O", game.current), san="O-O")
    rook, king = plan.steps
    assert rook.to_cell == S("f1") and king.to_cell == S("g1")
    crossed = [c for leg in king.route.legs for c in leg.cells()]
    assert S("f1") not in crossed
    assert any(not c.is_square for c in king.route.waypoints), (
        "with rank 2 occupied the king must route through the margin ring"
    )
    # Nothing should have to be moved out of the way to castle.
    assert [s.kind for s in plan.steps] == ["transfer", "transfer"]
    check_invariants(plan, cfg)


def test_queenside_castling_works_too(planner, cfg):
    game = Game(from_fen("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1"))
    plan = planner.plan(game.current, parse_san("O-O-O", game.current),
                        san="O-O-O")
    rook, king = plan.steps
    assert rook.from_cell == S("a1") and rook.to_cell == S("d1")
    assert king.to_cell == S("c1")
    crossed = [c for leg in king.route.legs for c in leg.cells()]
    assert S("d1") not in crossed
    check_invariants(plan, cfg)


def test_promotion_with_nothing_captured_asks_the_operator(planner, cfg):
    game = Game(from_fen("8/4P3/8/8/8/8/8/4K2k w - - 0 1"))
    plan = planner.plan(game.current, parse_san("e8=Q", game.current),
                        san="e8=Q")
    kinds = [s.kind for s in plan.steps]
    assert kinds == ["capture", "manual"]
    assert plan.needs_operator
    assert "by hand" in plan.steps[1].prompt
    check_invariants(plan, cfg)


def test_promotion_reuses_a_captured_queen_when_there_is_one(planner, cfg):
    from chess_tracker.types import Piece
    game = Game(from_fen("8/4P3/8/8/8/8/8/4K2k w - - 0 1"))
    slot = planner.graveyard_order(Color.WHITE)[0]
    plan = planner.plan(
        game.current, parse_san("e8=Q", game.current), san="e8=Q",
        graveyard_used={slot: Piece(Color.WHITE, PieceType.QUEEN)},
    )
    kinds = [s.kind for s in plan.steps]
    assert kinds == ["capture", "spawn"]
    assert not plan.needs_operator
    assert plan.steps[1].from_cell == slot
    assert plan.steps[1].to_cell == S("e8")
    check_invariants(plan, cfg)


def test_chunks_split_at_an_operator_prompt(planner):
    game = Game(from_fen("8/4P3/8/8/8/8/8/4K2k w - - 0 1"))
    plan = planner.plan(game.current, parse_san("e8=Q", game.current),
                        san="e8=Q")
    chunks = plan.chunks()
    # One batch of segments, then a prompt and nothing more to drive.
    assert len(chunks) == 1
    segments, prompt = chunks[0]
    assert segments == plan.segments
    assert prompt is not None and "by hand" in prompt


def test_a_plan_fits_the_board_segment_buffer(planner, cfg):
    from chessboard.protocol import MAX_SEGMENTS
    plan = plan_for(planner, Game(), "Nf3")
    assert len(plan.segments) <= MAX_SEGMENTS


def test_segments_survive_the_wire(planner):
    plan = plan_for(planner, Game(), "Nf3")
    for seg in plan.segments:
        assert Segment.from_wire(seg.to_wire()) == seg


def test_estimates_are_in_a_sane_range(planner):
    plan = plan_for(planner, Game(), "e4")
    assert 1.0 < plan.estimated_seconds < 60.0
    # e2-e4 is two squares, carried at 1x.
    assert plan.carry_mm == pytest.approx(80.0, abs=0.1)
    assert plan.estimated_seconds > plan.carry_mm / 20.0


def test_a_full_random_game_plans_every_move(planner, cfg):
    """The real test: 20 games, every legal move, all invariants checked."""
    random.seed(1234)
    planned = 0
    evacuations = 0
    for _ in range(20):
        game = Game()
        graveyard: dict = {}
        for _ in range(120):
            moves = legal_moves(game.current)
            if not moves:
                break
            move = random.choice(moves)
            san = to_san(move, game.current)
            plan = planner.plan(game.current, move,
                                graveyard_used=dict(graveyard), san=san)
            check_invariants(plan, cfg)
            planned += 1
            evacuations += sum(1 for s in plan.steps if s.kind == "park")
            for step in plan.steps:
                if step.kind == "capture" and not step.to_cell.is_square:
                    piece = (
                        game.current.board.get_piece(
                            Square(step.from_cell.file, step.from_cell.rank))
                        if step.from_cell.is_square
                        else graveyard.get(step.from_cell)
                    )
                    if piece is not None:
                        graveyard[step.to_cell] = piece
                elif step.kind == "spawn" and step.from_cell is not None:
                    graveyard.pop(step.from_cell, None)
            game.make_move(move)
            if game.status() in {GameStatus.CHECKMATE, GameStatus.STALEMATE}:
                break
    assert planned > 1500, f"only planned {planned} moves"
    assert evacuations > 0, "no game needed a piece moved out of the way"


def test_a_full_graveyard_is_reported_clearly(planner, cfg):
    from chess_tracker.types import Piece
    game = Game(from_fen(
        "rnbqkbnr/ppp1pppp/8/3p4/4P3/8/PPPP1PPP/RNBQKBNR w kq - 0 2"))
    full = {
        cell: Piece(Color.BLACK, PieceType.PAWN)
        for cell in planner.graveyard_order(Color.BLACK)
    }
    with pytest.raises(PlanError, match="no free graveyard slot"):
        planner.plan(game.current, parse_san("exd5", game.current),
                     graveyard_used=full, san="exd5")
