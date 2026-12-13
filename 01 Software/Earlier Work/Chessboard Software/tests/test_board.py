"""Tests for chess_tracker.board."""

from chess_tracker.board import Board
from chess_tracker.types import Color, Move, Piece, PieceType, Square


def test_starting_position() -> None:
    board = Board.starting_position()
    assert board.get_piece(Square.from_name("e1")) == Piece(Color.WHITE, PieceType.KING)
    assert board.get_piece(Square.from_name("e8")) == Piece(Color.BLACK, PieceType.KING)
    assert board.get_piece(Square.from_name("a2")) == Piece(Color.WHITE, PieceType.PAWN)
    assert board.get_piece(Square.from_name("d8")) == Piece(Color.BLACK, PieceType.QUEEN)
    assert board.get_piece(Square.from_name("e4")) is None


def test_apply_undo_normal_move() -> None:
    board = Board.starting_position()
    move = Move(
        Square.from_name("e2"),
        Square.from_name("e4"),
        Piece(Color.WHITE, PieceType.PAWN),
    )
    board.apply_move(move)
    assert board.get_piece(Square.from_name("e2")) is None
    assert board.get_piece(Square.from_name("e4")) == Piece(Color.WHITE, PieceType.PAWN)
    board.undo_move(move)
    assert board.get_piece(Square.from_name("e2")) == Piece(Color.WHITE, PieceType.PAWN)
    assert board.get_piece(Square.from_name("e4")) is None


def test_apply_undo_capture() -> None:
    board = Board()
    board.set_piece(Square.from_name("e4"), Piece(Color.WHITE, PieceType.KNIGHT))
    board.set_piece(Square.from_name("d6"), Piece(Color.BLACK, PieceType.PAWN))
    move = Move(
        Square.from_name("e4"),
        Square.from_name("d6"),
        Piece(Color.WHITE, PieceType.KNIGHT),
        captured=Piece(Color.BLACK, PieceType.PAWN),
    )
    board.apply_move(move)
    assert board.get_piece(Square.from_name("d6")) == Piece(Color.WHITE, PieceType.KNIGHT)
    board.undo_move(move)
    assert board.get_piece(Square.from_name("e4")) == Piece(Color.WHITE, PieceType.KNIGHT)
    assert board.get_piece(Square.from_name("d6")) == Piece(Color.BLACK, PieceType.PAWN)


def test_apply_undo_castle_kingside() -> None:
    board = Board()
    board.set_piece(Square.from_name("e1"), Piece(Color.WHITE, PieceType.KING))
    board.set_piece(Square.from_name("h1"), Piece(Color.WHITE, PieceType.ROOK))
    move = Move(
        Square.from_name("e1"),
        Square.from_name("g1"),
        Piece(Color.WHITE, PieceType.KING),
        is_castle=True,
    )
    board.apply_move(move)
    assert board.get_piece(Square.from_name("g1")) == Piece(Color.WHITE, PieceType.KING)
    assert board.get_piece(Square.from_name("f1")) == Piece(Color.WHITE, PieceType.ROOK)
    assert board.get_piece(Square.from_name("e1")) is None
    assert board.get_piece(Square.from_name("h1")) is None
    board.undo_move(move)
    assert board.get_piece(Square.from_name("e1")) == Piece(Color.WHITE, PieceType.KING)
    assert board.get_piece(Square.from_name("h1")) == Piece(Color.WHITE, PieceType.ROOK)
    assert board.get_piece(Square.from_name("g1")) is None
    assert board.get_piece(Square.from_name("f1")) is None


def test_apply_undo_en_passant() -> None:
    board = Board()
    board.set_piece(Square.from_name("e5"), Piece(Color.WHITE, PieceType.PAWN))
    board.set_piece(Square.from_name("d5"), Piece(Color.BLACK, PieceType.PAWN))
    move = Move(
        Square.from_name("e5"),
        Square.from_name("d6"),
        Piece(Color.WHITE, PieceType.PAWN),
        captured=Piece(Color.BLACK, PieceType.PAWN),
        is_en_passant=True,
    )
    board.apply_move(move)
    assert board.get_piece(Square.from_name("d6")) == Piece(Color.WHITE, PieceType.PAWN)
    assert board.get_piece(Square.from_name("d5")) is None
    board.undo_move(move)
    assert board.get_piece(Square.from_name("e5")) == Piece(Color.WHITE, PieceType.PAWN)
    assert board.get_piece(Square.from_name("d5")) == Piece(Color.BLACK, PieceType.PAWN)
    assert board.get_piece(Square.from_name("d6")) is None


def test_apply_undo_promotion() -> None:
    board = Board()
    board.set_piece(Square.from_name("e7"), Piece(Color.WHITE, PieceType.PAWN))
    move = Move(
        Square.from_name("e7"),
        Square.from_name("e8"),
        Piece(Color.WHITE, PieceType.PAWN),
        promotion=PieceType.QUEEN,
    )
    board.apply_move(move)
    assert board.get_piece(Square.from_name("e8")) == Piece(Color.WHITE, PieceType.QUEEN)
    board.undo_move(move)
    assert board.get_piece(Square.from_name("e7")) == Piece(Color.WHITE, PieceType.PAWN)
    assert board.get_piece(Square.from_name("e8")) is None


def test_find_king() -> None:
    board = Board.starting_position()
    assert board.find_king(Color.WHITE) == Square.from_name("e1")
    assert board.find_king(Color.BLACK) == Square.from_name("e8")


def test_is_square_attacked() -> None:
    board = Board()
    board.set_piece(Square.from_name("e4"), Piece(Color.WHITE, PieceType.ROOK))
    assert board.is_square_attacked(Square.from_name("e8"), Color.WHITE)
    assert board.is_square_attacked(Square.from_name("a4"), Color.WHITE)
    assert not board.is_square_attacked(Square.from_name("d5"), Color.WHITE)

    board2 = Board()
    board2.set_piece(Square.from_name("e5"), Piece(Color.WHITE, PieceType.PAWN))
    assert board2.is_square_attacked(Square.from_name("d6"), Color.WHITE)
    assert board2.is_square_attacked(Square.from_name("f6"), Color.WHITE)
    assert not board2.is_square_attacked(Square.from_name("e6"), Color.WHITE)
