"""Tests for chess_tracker.types."""

import pytest

from chess_tracker.types import Color, Move, Piece, PieceType, Square


def test_color_opposite() -> None:
    assert Color.WHITE.opposite() is Color.BLACK
    assert Color.BLACK.opposite() is Color.WHITE


def test_square_from_name_and_name() -> None:
    assert Square.from_name("a1") == Square(0, 0)
    assert Square.from_name("h8") == Square(7, 7)
    assert Square.from_name("e4") == Square(4, 3)
    assert Square.from_name("e4").name() == "e4"
    assert Square.from_name("A1").name() == "a1"


def test_square_round_trip() -> None:
    for file in range(8):
        for rank in range(8):
            sq = Square(file, rank)
            assert Square.from_name(sq.name()) == sq


def test_square_invalid() -> None:
    with pytest.raises(ValueError):
        Square(-1, 0)
    with pytest.raises(ValueError):
        Square(0, 8)
    with pytest.raises(ValueError):
        Square.from_name("i1")
    with pytest.raises(ValueError):
        Square.from_name("e9")
    with pytest.raises(ValueError):
        Square.from_name("e")


def test_piece_and_move() -> None:
    piece = Piece(Color.WHITE, PieceType.KNIGHT)
    move = Move(
        from_square=Square.from_name("b1"),
        to_square=Square.from_name("c3"),
        piece=piece,
    )
    assert move.captured is None
    assert move.promotion is None
    assert move.is_castle is False
    assert move.is_en_passant is False
