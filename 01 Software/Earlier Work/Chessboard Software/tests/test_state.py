"""Tests for chess_tracker.state."""

from chess_tracker.state import CastlingRights, GameState
from chess_tracker.types import Color, Move, Piece, PieceType, Square


def test_starting_state() -> None:
    state = GameState.starting_position()
    assert state.side_to_move is Color.WHITE
    assert state.en_passant_target is None
    assert state.halfmove_clock == 0
    assert state.fullmove_number == 1
    assert state.castling_rights.K and state.castling_rights.Q
    assert state.castling_rights.k and state.castling_rights.q


def test_double_pawn_push_sets_en_passant() -> None:
    state = GameState.starting_position()
    move = Move(
        Square.from_name("e2"),
        Square.from_name("e4"),
        Piece(Color.WHITE, PieceType.PAWN),
    )
    new_state = state.apply(move)
    assert new_state.en_passant_target == Square.from_name("e3")
    assert new_state.side_to_move is Color.BLACK
    assert new_state.halfmove_clock == 0
    assert new_state.fullmove_number == 1


def test_non_pawn_increments_halfmove() -> None:
    state = GameState.starting_position()
    move = Move(
        Square.from_name("b1"),
        Square.from_name("c3"),
        Piece(Color.WHITE, PieceType.KNIGHT),
    )
    new_state = state.apply(move)
    assert new_state.halfmove_clock == 1
    assert new_state.en_passant_target is None


def test_black_move_increments_fullmove() -> None:
    state = GameState.starting_position()
    state = state.apply(
        Move(
            Square.from_name("e2"),
            Square.from_name("e4"),
            Piece(Color.WHITE, PieceType.PAWN),
        )
    )
    state = state.apply(
        Move(
            Square.from_name("e7"),
            Square.from_name("e5"),
            Piece(Color.BLACK, PieceType.PAWN),
        )
    )
    assert state.fullmove_number == 2
    assert state.side_to_move is Color.WHITE


def test_king_move_clears_castling() -> None:
    state = GameState.starting_position()
    # Clear path: move knight and bishop out, then king — simplify with empty board rights
    from chess_tracker.board import Board

    board = Board()
    board.set_piece(Square.from_name("e1"), Piece(Color.WHITE, PieceType.KING))
    board.set_piece(Square.from_name("h1"), Piece(Color.WHITE, PieceType.ROOK))
    state = GameState(
        board=board,
        side_to_move=Color.WHITE,
        castling_rights=CastlingRights(),
        en_passant_target=None,
        halfmove_clock=0,
        fullmove_number=1,
    )
    move = Move(
        Square.from_name("e1"),
        Square.from_name("e2"),
        Piece(Color.WHITE, PieceType.KING),
    )
    new_state = state.apply(move)
    assert not new_state.castling_rights.K
    assert not new_state.castling_rights.Q
    assert new_state.castling_rights.k
    assert new_state.castling_rights.q


def test_rook_move_clears_one_side() -> None:
    from chess_tracker.board import Board

    board = Board()
    board.set_piece(Square.from_name("a1"), Piece(Color.WHITE, PieceType.ROOK))
    board.set_piece(Square.from_name("e1"), Piece(Color.WHITE, PieceType.KING))
    state = GameState(
        board=board,
        side_to_move=Color.WHITE,
        castling_rights=CastlingRights(),
        en_passant_target=None,
        halfmove_clock=0,
        fullmove_number=1,
    )
    move = Move(
        Square.from_name("a1"),
        Square.from_name("a2"),
        Piece(Color.WHITE, PieceType.ROOK),
    )
    new_state = state.apply(move)
    assert not new_state.castling_rights.Q
    assert new_state.castling_rights.K


def test_capture_resets_halfmove() -> None:
    from chess_tracker.board import Board

    board = Board()
    board.set_piece(Square.from_name("e4"), Piece(Color.WHITE, PieceType.KNIGHT))
    board.set_piece(Square.from_name("d6"), Piece(Color.BLACK, PieceType.PAWN))
    state = GameState(
        board=board,
        side_to_move=Color.WHITE,
        castling_rights=CastlingRights(False, False, False, False),
        en_passant_target=None,
        halfmove_clock=10,
        fullmove_number=5,
    )
    move = Move(
        Square.from_name("e4"),
        Square.from_name("d6"),
        Piece(Color.WHITE, PieceType.KNIGHT),
        captured=Piece(Color.BLACK, PieceType.PAWN),
    )
    new_state = state.apply(move)
    assert new_state.halfmove_clock == 0
