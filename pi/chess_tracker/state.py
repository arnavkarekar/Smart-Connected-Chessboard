"""Game state: board plus side to move, rights, clocks."""

from __future__ import annotations

from dataclasses import dataclass

from chess_tracker.board import Board
from chess_tracker.types import Color, Move, PieceType, Square


@dataclass(frozen=True, slots=True)
class CastlingRights:
    white_kingside: bool = True
    white_queenside: bool = True
    black_kingside: bool = True
    black_queenside: bool = True

    @property
    def K(self) -> bool:
        return self.white_kingside

    @property
    def Q(self) -> bool:
        return self.white_queenside

    @property
    def k(self) -> bool:
        return self.black_kingside

    @property
    def q(self) -> bool:
        return self.black_queenside

    def with_cleared(self, **kwargs: bool) -> CastlingRights:
        return CastlingRights(
            white_kingside=kwargs.get("white_kingside", self.white_kingside),
            white_queenside=kwargs.get("white_queenside", self.white_queenside),
            black_kingside=kwargs.get("black_kingside", self.black_kingside),
            black_queenside=kwargs.get("black_queenside", self.black_queenside),
        )


@dataclass(slots=True)
class GameState:
    board: Board
    side_to_move: Color
    castling_rights: CastlingRights
    en_passant_target: Square | None
    halfmove_clock: int
    fullmove_number: int

    @classmethod
    def starting_position(cls) -> GameState:
        return cls(
            board=Board.starting_position(),
            side_to_move=Color.WHITE,
            castling_rights=CastlingRights(),
            en_passant_target=None,
            halfmove_clock=0,
            fullmove_number=1,
        )

    def apply(self, move: Move) -> GameState:
        """Return a new GameState with every field updated for move."""
        new_board = self.board.copy()
        new_board.apply_move(move)

        rights = self.castling_rights
        rights = _update_castling_rights(rights, move)

        en_passant: Square | None = None
        if (
            move.piece.type is PieceType.PAWN
            and abs(move.to_square.rank - move.from_square.rank) == 2
        ):
            mid_rank = (move.from_square.rank + move.to_square.rank) // 2
            en_passant = Square(move.from_square.file, mid_rank)

        halfmove = self.halfmove_clock + 1
        if move.piece.type is PieceType.PAWN or move.captured is not None:
            halfmove = 0

        fullmove = self.fullmove_number
        if self.side_to_move is Color.BLACK:
            fullmove += 1

        return GameState(
            board=new_board,
            side_to_move=self.side_to_move.opposite(),
            castling_rights=rights,
            en_passant_target=en_passant,
            halfmove_clock=halfmove,
            fullmove_number=fullmove,
        )


def _update_castling_rights(rights: CastlingRights, move: Move) -> CastlingRights:
    wk, wq = rights.white_kingside, rights.white_queenside
    bk, bq = rights.black_kingside, rights.black_queenside

    # King move clears both sides for that color
    if move.piece.type is PieceType.KING:
        if move.piece.color is Color.WHITE:
            wk, wq = False, False
        else:
            bk, bq = False, False

    # Rook move clears that side
    if move.piece.type is PieceType.ROOK:
        if move.from_square == Square(0, 0):
            wq = False
        elif move.from_square == Square(7, 0):
            wk = False
        elif move.from_square == Square(0, 7):
            bq = False
        elif move.from_square == Square(7, 7):
            bk = False

    # Capturing a rook on its home square clears that side's right
    if move.captured is not None and move.captured.type is PieceType.ROOK and not move.is_en_passant:
        to = move.to_square
        if to == Square(0, 0):
            wq = False
        elif to == Square(7, 0):
            wk = False
        elif to == Square(0, 7):
            bq = False
        elif to == Square(7, 7):
            bk = False

    return CastlingRights(wk, wq, bk, bq)
