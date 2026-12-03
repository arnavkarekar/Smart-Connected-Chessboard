"""Core chess data types."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto


class Color(Enum):
    WHITE = auto()
    BLACK = auto()

    def opposite(self) -> Color:
        return Color.BLACK if self is Color.WHITE else Color.WHITE


class PieceType(Enum):
    KING = auto()
    QUEEN = auto()
    ROOK = auto()
    BISHOP = auto()
    KNIGHT = auto()
    PAWN = auto()


@dataclass(frozen=True, slots=True)
class Square:
    file: int  # 0-7 = a-h
    rank: int  # 0-7 = 1-8

    def __post_init__(self) -> None:
        if not (0 <= self.file <= 7 and 0 <= self.rank <= 7):
            raise ValueError(f"Square out of range: file={self.file}, rank={self.rank}")

    @classmethod
    def from_name(cls, name: str) -> Square:
        if len(name) != 2:
            raise ValueError(f"Invalid square name: {name!r}")
        file_char, rank_char = name[0].lower(), name[1]
        if file_char < "a" or file_char > "h" or rank_char < "1" or rank_char > "8":
            raise ValueError(f"Invalid square name: {name!r}")
        return cls(ord(file_char) - ord("a"), int(rank_char) - 1)

    def name(self) -> str:
        return f"{chr(ord('a') + self.file)}{self.rank + 1}"


@dataclass(frozen=True, slots=True)
class Piece:
    color: Color
    type: PieceType


@dataclass(frozen=True, slots=True)
class Move:
    from_square: Square
    to_square: Square
    piece: Piece
    captured: Piece | None = None
    promotion: PieceType | None = None
    is_castle: bool = False
    is_en_passant: bool = False
