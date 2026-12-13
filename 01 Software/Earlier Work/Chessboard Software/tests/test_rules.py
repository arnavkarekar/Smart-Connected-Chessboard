"""Tests for chess_tracker.rules."""

from chess_tracker.board import Board
from chess_tracker.rules import (
    is_checkmate,
    is_in_check,
    is_insufficient_material,
    is_stalemate,
    legal_moves,
    pseudo_legal_moves,
)
from chess_tracker.state import CastlingRights, GameState
from chess_tracker.types import Color, Piece, PieceType, Square


def _empty_state(
    side: Color = Color.WHITE,
    rights: CastlingRights | None = None,
    ep: Square | None = None,
) -> GameState:
    return GameState(
        board=Board(),
        side_to_move=side,
        castling_rights=rights or CastlingRights(False, False, False, False),
        en_passant_target=ep,
        halfmove_clock=0,
        fullmove_number=1,
    )


def test_starting_legal_move_count() -> None:
    state = GameState.starting_position()
    assert len(legal_moves(state)) == 20


def test_knight_pseudo_legal() -> None:
    state = _empty_state()
    state.board.set_piece(Square.from_name("b1"), Piece(Color.WHITE, PieceType.KNIGHT))
    moves = pseudo_legal_moves(state, Square.from_name("b1"))
    destinations = {m.to_square.name() for m in moves}
    assert destinations == {"a3", "c3", "d2"}


def test_castling_through_check_rejected() -> None:
    state = _empty_state(rights=CastlingRights(True, False, False, False))
    state.board.set_piece(Square.from_name("e1"), Piece(Color.WHITE, PieceType.KING))
    state.board.set_piece(Square.from_name("h1"), Piece(Color.WHITE, PieceType.ROOK))
    # Black rook attacks f1
    state.board.set_piece(Square.from_name("f8"), Piece(Color.BLACK, PieceType.ROOK))
    moves = legal_moves(state)
    castles = [m for m in moves if m.is_castle]
    assert castles == []


def test_underpromotion_present() -> None:
    state = _empty_state()
    state.board.set_piece(Square.from_name("e7"), Piece(Color.WHITE, PieceType.PAWN))
    state.board.set_piece(Square.from_name("a8"), Piece(Color.BLACK, PieceType.KING))
    state.board.set_piece(Square.from_name("a1"), Piece(Color.WHITE, PieceType.KING))
    moves = legal_moves(state)
    promos = [m for m in moves if m.promotion is not None]
    types = {m.promotion for m in promos}
    assert PieceType.KNIGHT in types
    assert PieceType.ROOK in types
    assert PieceType.BISHOP in types
    assert PieceType.QUEEN in types


def test_en_passant_generation() -> None:
    state = _empty_state(ep=Square.from_name("d6"))
    state.board.set_piece(Square.from_name("e5"), Piece(Color.WHITE, PieceType.PAWN))
    state.board.set_piece(Square.from_name("d5"), Piece(Color.BLACK, PieceType.PAWN))
    state.board.set_piece(Square.from_name("e1"), Piece(Color.WHITE, PieceType.KING))
    state.board.set_piece(Square.from_name("e8"), Piece(Color.BLACK, PieceType.KING))
    moves = legal_moves(state)
    ep_moves = [m for m in moves if m.is_en_passant]
    assert len(ep_moves) == 1
    assert ep_moves[0].to_square == Square.from_name("d6")


def test_stalemate_detection() -> None:
    # Classic: black king a8, white king c7, white queen c6? Actually:
    # White king a6, white queen c6? Standard: Ka8, Qa6, white Kb6 — black to move stalemate
    state = _empty_state(side=Color.BLACK)
    state.board.set_piece(Square.from_name("a8"), Piece(Color.BLACK, PieceType.KING))
    state.board.set_piece(Square.from_name("b6"), Piece(Color.WHITE, PieceType.KING))
    state.board.set_piece(Square.from_name("c7"), Piece(Color.WHITE, PieceType.QUEEN))
    assert is_stalemate(state)
    assert not is_checkmate(state)


def test_insufficient_material() -> None:
    state = _empty_state()
    state.board.set_piece(Square.from_name("e1"), Piece(Color.WHITE, PieceType.KING))
    state.board.set_piece(Square.from_name("e8"), Piece(Color.BLACK, PieceType.KING))
    assert is_insufficient_material(state)

    state.board.set_piece(Square.from_name("c1"), Piece(Color.WHITE, PieceType.BISHOP))
    assert is_insufficient_material(state)


def test_check_detection() -> None:
    state = _empty_state(side=Color.WHITE)
    state.board.set_piece(Square.from_name("e1"), Piece(Color.WHITE, PieceType.KING))
    state.board.set_piece(Square.from_name("e8"), Piece(Color.BLACK, PieceType.KING))
    state.board.set_piece(Square.from_name("e5"), Piece(Color.BLACK, PieceType.ROOK))
    assert is_in_check(state, Color.WHITE)
