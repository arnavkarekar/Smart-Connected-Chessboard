"""Tests for chess_tracker.notation."""

from chess_tracker.game import Game
from chess_tracker.notation import from_fen, from_pgn, parse_san, to_fen, to_pgn, to_san
from chess_tracker.state import GameState
from chess_tracker.types import PieceType


def test_fen_round_trip_start() -> None:
    state = GameState.starting_position()
    assert to_fen(state) == "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
    restored = from_fen(to_fen(state))
    assert to_fen(restored) == to_fen(state)
    assert restored.side_to_move is state.side_to_move
    assert restored.halfmove_clock == state.halfmove_clock
    assert restored.fullmove_number == state.fullmove_number
    assert restored.en_passant_target == state.en_passant_target
    assert restored.castling_rights == state.castling_rights
    assert restored.board == state.board


def test_fen_round_trip_kiwipete() -> None:
    fen = "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1"
    state = from_fen(fen)
    assert to_fen(state) == fen
    restored = from_fen(to_fen(state))
    assert to_fen(restored) == fen


def test_san_disambiguation() -> None:
    # Two white knights on b1 and f3 can both reach d2
    state = from_fen("4k3/8/8/8/8/5N2/8/1N2K3 w - - 0 1")
    from chess_tracker.rules import legal_moves
    from chess_tracker.types import Square

    move = next(
        m
        for m in legal_moves(state)
        if m.from_square == Square.from_name("b1")
        and m.to_square == Square.from_name("d2")
    )
    san = to_san(move, state)
    assert san == "Nbd2"
    assert parse_san(san, state) == move
    assert parse_san("Nfd2", state).from_square == Square.from_name("f3")


def test_pgn_round_trip() -> None:
    game = Game()
    sans = ["e4", "e5", "Nf3", "Nc6", "Bb5", "a6"]
    for san in sans:
        game.make_move(parse_san(san, game.current))
    pgn = to_pgn(game)
    restored = from_pgn(pgn)
    assert len(restored.move_history) == len(game.move_history)
    for a, b in zip(game.move_history, restored.move_history, strict=True):
        assert a.from_square == b.from_square
        assert a.to_square == b.to_square
        assert a.piece.type == b.piece.type
        assert a.promotion == b.promotion


def test_san_promotion_and_castle() -> None:
    state = from_fen("4k3/P7/8/8/8/8/8/4K2R w K - 0 1")
    move = parse_san("a8=N", state)
    assert move.promotion is PieceType.KNIGHT
    san = to_san(move, state)
    assert "=N" in san

    state2 = from_fen("4k3/8/8/8/8/8/8/4K2R w K - 0 1")
    castle = parse_san("O-O", state2)
    assert castle.is_castle
    assert to_san(castle, state2).startswith("O-O")
