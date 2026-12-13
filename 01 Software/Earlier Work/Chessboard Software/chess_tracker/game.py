"""Game controller: make/undo moves, status, and result."""

from __future__ import annotations

from enum import Enum, auto

from chess_tracker.rules import (
    is_checkmate,
    is_in_check,
    is_insufficient_material,
    is_stalemate,
    legal_moves,
)
from chess_tracker.state import GameState
from chess_tracker.types import Color, Move


class IllegalMoveError(ValueError):
    """Raised when a move is not among the legal moves."""


class GameStatus(Enum):
    IN_PROGRESS = auto()
    CHECK = auto()
    CHECKMATE = auto()
    STALEMATE = auto()
    DRAW = auto()


class Game:
    """Tracks a chess game: state, history, and outcome."""

    def __init__(self, state: GameState | None = None) -> None:
        self.current: GameState = state if state is not None else GameState.starting_position()
        self.move_history: list[Move] = []
        self.past_states: list[GameState] = []
        self._position_keys: list[str] = [_position_key(self.current)]

    def make_move(self, move: Move) -> None:
        legal = legal_moves(self.current)
        if move not in legal:
            # Match by essential fields in case of identity issues
            if not any(_moves_equal(move, m) for m in legal):
                raise IllegalMoveError(f"Illegal move: {move}")
            # Use the canonical legal move object
            for m in legal:
                if _moves_equal(move, m):
                    move = m
                    break

        self.past_states.append(self.current)
        self.move_history.append(move)
        self.current = self.current.apply(move)
        self._position_keys.append(_position_key(self.current))

    def undo_move(self) -> None:
        if not self.move_history:
            raise ValueError("No move to undo")
        self.move_history.pop()
        self.current = self.past_states.pop()
        self._position_keys.pop()

    def status(self) -> GameStatus:
        if is_checkmate(self.current):
            return GameStatus.CHECKMATE
        if is_stalemate(self.current):
            return GameStatus.STALEMATE
        if self.is_draw():
            return GameStatus.DRAW
        if is_in_check(self.current, self.current.side_to_move):
            return GameStatus.CHECK
        return GameStatus.IN_PROGRESS

    def is_draw(self) -> bool:
        if is_stalemate(self.current):
            return True
        if self.current.halfmove_clock >= 100:
            return True
        if is_insufficient_material(self.current):
            return True
        if self._threefold_repetition():
            return True
        return False

    def result(self) -> str:
        status = self.status()
        if status is GameStatus.CHECKMATE:
            # Side to move is checkmated, so the other side won
            if self.current.side_to_move is Color.WHITE:
                return "0-1"
            return "1-0"
        if status is GameStatus.STALEMATE or status is GameStatus.DRAW:
            return "1/2-1/2"
        return "*"

    def _threefold_repetition(self) -> bool:
        key = self._position_keys[-1]
        return self._position_keys.count(key) >= 3


def _moves_equal(a: Move, b: Move) -> bool:
    return (
        a.from_square == b.from_square
        and a.to_square == b.to_square
        and a.piece == b.piece
        and a.captured == b.captured
        and a.promotion == b.promotion
        and a.is_castle == b.is_castle
        and a.is_en_passant == b.is_en_passant
    )


def _position_key(state: GameState) -> str:
    """FEN-like key for threefold: placement, side, castling, EP."""
    # Lazy import to avoid circular dependency at module load for notation
    from chess_tracker.notation import position_key

    return position_key(state)
