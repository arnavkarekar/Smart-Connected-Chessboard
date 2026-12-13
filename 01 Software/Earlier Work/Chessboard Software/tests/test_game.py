"""Tests for chess_tracker.game."""

from chess_tracker.game import Game, GameStatus, IllegalMoveError
from chess_tracker.notation import parse_san
from chess_tracker.state import CastlingRights, GameState
from chess_tracker.board import Board
from chess_tracker.types import Color, Piece, PieceType, Square
import pytest


def test_fools_mate() -> None:
    game = Game()
    for san in ["f3", "e5", "g4", "Qh4#"]:
        game.make_move(parse_san(san, game.current))
    assert game.status() is GameStatus.CHECKMATE
    assert game.result() == "0-1"


def test_undo_restores_state() -> None:
    game = Game()
    fen_before = game.current.side_to_move
    game.make_move(parse_san("e4", game.current))
    game.undo_move()
    assert game.current.side_to_move is fen_before
    assert game.move_history == []


def test_illegal_move_raises() -> None:
    game = Game()
    from chess_tracker.types import Move

    bad = Move(
        Square.from_name("e2"),
        Square.from_name("e5"),
        Piece(Color.WHITE, PieceType.PAWN),
    )
    with pytest.raises(IllegalMoveError):
        game.make_move(bad)


def test_threefold_repetition() -> None:
    game = Game()
    # Knights out and back repeatedly
    sequence = ["Nf3", "Nf6", "Ng1", "Ng8", "Nf3", "Nf6", "Ng1", "Ng8"]
    for san in sequence:
        game.make_move(parse_san(san, game.current))
    # After returning to start twice more... need three occurrences of same position
    # Start is occurrence 1. After Ng8 first cycle back = 2. After second = 3.
    assert game.is_draw()
    assert game.status() is GameStatus.DRAW
    assert game.result() == "1/2-1/2"


def test_fifty_move_rule() -> None:
    board = Board()
    board.set_piece(Square.from_name("e1"), Piece(Color.WHITE, PieceType.KING))
    board.set_piece(Square.from_name("e8"), Piece(Color.BLACK, PieceType.KING))
    board.set_piece(Square.from_name("a1"), Piece(Color.WHITE, PieceType.ROOK))
    state = GameState(
        board=board,
        side_to_move=Color.WHITE,
        castling_rights=CastlingRights(False, False, False, False),
        en_passant_target=None,
        halfmove_clock=99,
        fullmove_number=50,
    )
    game = Game(state)
    game.make_move(parse_san("Ra2", game.current))
    assert game.current.halfmove_clock == 100
    assert game.is_draw()
