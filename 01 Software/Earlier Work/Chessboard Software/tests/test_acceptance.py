"""Acceptance tests for the chess tracker library."""

from chess_tracker.board import Board
from chess_tracker.game import Game, GameStatus
from chess_tracker.notation import from_fen, from_pgn, parse_san, to_fen, to_pgn
from chess_tracker.rules import is_stalemate, legal_moves
from chess_tracker.state import CastlingRights, GameState
from chess_tracker.types import Color, Piece, PieceType, Square


def perft(state: GameState, depth: int) -> int:
    if depth == 0:
        return 1
    total = 0
    for move in legal_moves(state):
        total += perft(state.apply(move), depth - 1)
    return total


def test_perft_starting_position() -> None:
    state = GameState.starting_position()
    assert perft(state, 1) == 20
    assert perft(state, 2) == 400
    assert perft(state, 3) == 8902
    assert perft(state, 4) == 197281


def test_perft_kiwipete() -> None:
    fen = "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1"
    state = from_fen(fen)
    assert perft(state, 1) == 48
    assert perft(state, 2) == 2039
    assert perft(state, 3) == 97862


def test_fen_round_trip_equals_state() -> None:
    fen = "rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8"
    state = from_fen(fen)
    restored = from_fen(to_fen(state))
    assert to_fen(restored) == to_fen(state)
    assert restored.board == state.board
    assert restored.side_to_move == state.side_to_move
    assert restored.castling_rights == state.castling_rights
    assert restored.en_passant_target == state.en_passant_target
    assert restored.halfmove_clock == state.halfmove_clock
    assert restored.fullmove_number == state.fullmove_number


def test_pgn_round_trip_identical_moves() -> None:
    game = Game()
    for san in ["d4", "d5", "c4", "e6", "Nc3", "Nf6", "Bg5", "Be7"]:
        game.make_move(parse_san(san, game.current))
    restored = from_pgn(to_pgn(game))
    assert [
        (m.from_square, m.to_square, m.promotion) for m in restored.move_history
    ] == [
        (m.from_square, m.to_square, m.promotion) for m in game.move_history
    ]


def test_fools_mate() -> None:
    game = Game()
    for san in ["f3", "e5", "g4", "Qh4#"]:
        game.make_move(parse_san(san, game.current))
    assert game.status() is GameStatus.CHECKMATE
    assert game.result() == "0-1"


def test_stalemate() -> None:
    state = GameState(
        board=Board(),
        side_to_move=Color.BLACK,
        castling_rights=CastlingRights(False, False, False, False),
        en_passant_target=None,
        halfmove_clock=0,
        fullmove_number=1,
    )
    state.board.set_piece(Square.from_name("a8"), Piece(Color.BLACK, PieceType.KING))
    state.board.set_piece(Square.from_name("b6"), Piece(Color.WHITE, PieceType.KING))
    state.board.set_piece(Square.from_name("c7"), Piece(Color.WHITE, PieceType.QUEEN))
    assert is_stalemate(state)
    game = Game(state)
    assert game.status() is GameStatus.STALEMATE
    assert game.result() == "1/2-1/2"


def test_threefold_repetition() -> None:
    game = Game()
    for san in ["Nf3", "Nf6", "Ng1", "Ng8", "Nf3", "Nf6", "Ng1", "Ng8"]:
        game.make_move(parse_san(san, game.current))
    assert game.is_draw()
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
    assert game.current.halfmove_clock >= 100
    assert game.is_draw()


def test_en_passant() -> None:
    game = Game()
    for san in ["e4", "a6", "e5", "d5"]:
        game.make_move(parse_san(san, game.current))
    assert game.current.en_passant_target == Square.from_name("d6")
    game.make_move(parse_san("exd6", game.current))
    assert game.current.board.get_piece(Square.from_name("d5")) is None
    assert game.current.board.get_piece(Square.from_name("d6")) == Piece(
        Color.WHITE, PieceType.PAWN
    )


def test_castling_through_check_rejected() -> None:
    state = GameState(
        board=Board(),
        side_to_move=Color.WHITE,
        castling_rights=CastlingRights(True, False, False, False),
        en_passant_target=None,
        halfmove_clock=0,
        fullmove_number=1,
    )
    state.board.set_piece(Square.from_name("e1"), Piece(Color.WHITE, PieceType.KING))
    state.board.set_piece(Square.from_name("h1"), Piece(Color.WHITE, PieceType.ROOK))
    state.board.set_piece(Square.from_name("f3"), Piece(Color.BLACK, PieceType.ROOK))
    state.board.set_piece(Square.from_name("e8"), Piece(Color.BLACK, PieceType.KING))
    castles = [m for m in legal_moves(state) if m.is_castle]
    assert castles == []


def test_underpromotion() -> None:
    state = from_fen("4k3/P7/8/8/8/8/8/4K3 w - - 0 1")
    moves = [m for m in legal_moves(state) if m.promotion is PieceType.KNIGHT]
    assert len(moves) == 1
    game = Game(state)
    game.make_move(parse_san("a8=N", game.current))
    assert game.current.board.get_piece(Square.from_name("a8")) == Piece(
        Color.WHITE, PieceType.KNIGHT
    )
