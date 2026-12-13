"""Chess board: piece positions without movement rules."""

from __future__ import annotations

from chess_tracker.types import Color, Move, Piece, PieceType, Square

# Knight jump offsets
_KNIGHT_OFFSETS: tuple[tuple[int, int], ...] = (
    (1, 2),
    (2, 1),
    (2, -1),
    (1, -2),
    (-1, -2),
    (-2, -1),
    (-2, 1),
    (-1, 2),
)

# King adjacent offsets
_KING_OFFSETS: tuple[tuple[int, int], ...] = (
    (1, 0),
    (1, 1),
    (0, 1),
    (-1, 1),
    (-1, 0),
    (-1, -1),
    (0, -1),
    (1, -1),
)

# Sliding directions
_BISHOP_DIRS: tuple[tuple[int, int], ...] = ((1, 1), (1, -1), (-1, 1), (-1, -1))
_ROOK_DIRS: tuple[tuple[int, int], ...] = ((1, 0), (-1, 0), (0, 1), (0, -1))
_QUEEN_DIRS: tuple[tuple[int, int], ...] = _BISHOP_DIRS + _ROOK_DIRS


class Board:
    """An 8x8 grid of Piece or None. Knows positions, not rules."""

    def __init__(self, grid: list[list[Piece | None]] | None = None) -> None:
        if grid is None:
            self._grid: list[list[Piece | None]] = [
                [None for _ in range(8)] for _ in range(8)
            ]
        else:
            self._grid = grid

    def copy(self) -> Board:
        return Board([row[:] for row in self._grid])

    def get_piece(self, square: Square) -> Piece | None:
        return self._grid[square.rank][square.file]

    def set_piece(self, square: Square, piece: Piece | None) -> None:
        self._grid[square.rank][square.file] = piece

    def apply_move(self, move: Move) -> None:
        """Apply a move on this board in place."""
        self.set_piece(move.from_square, None)

        if move.is_en_passant:
            # Captured pawn is behind the destination relative to mover
            if move.piece.color is Color.WHITE:
                cap_sq = Square(move.to_square.file, move.to_square.rank - 1)
            else:
                cap_sq = Square(move.to_square.file, move.to_square.rank + 1)
            self.set_piece(cap_sq, None)

        if move.is_castle:
            rank = move.from_square.rank
            # King moves two squares toward rook
            if move.to_square.file > move.from_square.file:
                # Kingside: rook h -> f
                self.set_piece(Square(7, rank), None)
                self.set_piece(Square(5, rank), Piece(move.piece.color, PieceType.ROOK))
            else:
                # Queenside: rook a -> d
                self.set_piece(Square(0, rank), None)
                self.set_piece(Square(3, rank), Piece(move.piece.color, PieceType.ROOK))

        if move.promotion is not None:
            self.set_piece(move.to_square, Piece(move.piece.color, move.promotion))
        else:
            self.set_piece(move.to_square, move.piece)

    def undo_move(self, move: Move) -> None:
        """Undo a previously applied move on this board in place."""
        # Remove piece from destination
        self.set_piece(move.to_square, None)

        if move.is_castle:
            rank = move.from_square.rank
            if move.to_square.file > move.from_square.file:
                # Undo kingside: rook f -> h
                self.set_piece(Square(5, rank), None)
                self.set_piece(Square(7, rank), Piece(move.piece.color, PieceType.ROOK))
            else:
                # Undo queenside: rook d -> a
                self.set_piece(Square(3, rank), None)
                self.set_piece(Square(0, rank), Piece(move.piece.color, PieceType.ROOK))

        # Restore moving piece on from-square (un-promote if needed)
        self.set_piece(move.from_square, move.piece)

        if move.is_en_passant:
            if move.piece.color is Color.WHITE:
                cap_sq = Square(move.to_square.file, move.to_square.rank - 1)
            else:
                cap_sq = Square(move.to_square.file, move.to_square.rank + 1)
            assert move.captured is not None
            self.set_piece(cap_sq, move.captured)
        elif move.captured is not None:
            self.set_piece(move.to_square, move.captured)

    def find_king(self, color: Color) -> Square | None:
        for rank in range(8):
            for file in range(8):
                piece = self._grid[rank][file]
                if (
                    piece is not None
                    and piece.color is color
                    and piece.type is PieceType.KING
                ):
                    return Square(file, rank)
        return None

    def is_square_attacked(self, square: Square, by_color: Color) -> bool:
        """Return True if any piece of by_color attacks square."""
        # Pawn attacks
        pawn_dir = 1 if by_color is Color.WHITE else -1
        for df in (-1, 1):
            f, r = square.file - df, square.rank - pawn_dir
            if 0 <= f <= 7 and 0 <= r <= 7:
                piece = self._grid[r][f]
                if (
                    piece is not None
                    and piece.color is by_color
                    and piece.type is PieceType.PAWN
                ):
                    return True

        # Knight attacks
        for df, dr in _KNIGHT_OFFSETS:
            f, r = square.file + df, square.rank + dr
            if 0 <= f <= 7 and 0 <= r <= 7:
                piece = self._grid[r][f]
                if (
                    piece is not None
                    and piece.color is by_color
                    and piece.type is PieceType.KNIGHT
                ):
                    return True

        # King attacks
        for df, dr in _KING_OFFSETS:
            f, r = square.file + df, square.rank + dr
            if 0 <= f <= 7 and 0 <= r <= 7:
                piece = self._grid[r][f]
                if (
                    piece is not None
                    and piece.color is by_color
                    and piece.type is PieceType.KING
                ):
                    return True

        # Bishop / Queen diagonals
        for df, dr in _BISHOP_DIRS:
            if self._sliding_attacker(
                square, df, dr, by_color, (PieceType.BISHOP, PieceType.QUEEN)
            ):
                return True

        # Rook / Queen orthogonals
        for df, dr in _ROOK_DIRS:
            if self._sliding_attacker(
                square, df, dr, by_color, (PieceType.ROOK, PieceType.QUEEN)
            ):
                return True

        return False

    def _sliding_attacker(
        self,
        square: Square,
        df: int,
        dr: int,
        by_color: Color,
        types: tuple[PieceType, ...],
    ) -> bool:
        f, r = square.file + df, square.rank + dr
        while 0 <= f <= 7 and 0 <= r <= 7:
            piece = self._grid[r][f]
            if piece is not None:
                return piece.color is by_color and piece.type in types
            f += df
            r += dr
        return False

    @classmethod
    def starting_position(cls) -> Board:
        board = cls()
        back_rank = [
            PieceType.ROOK,
            PieceType.KNIGHT,
            PieceType.BISHOP,
            PieceType.QUEEN,
            PieceType.KING,
            PieceType.BISHOP,
            PieceType.KNIGHT,
            PieceType.ROOK,
        ]
        for file, ptype in enumerate(back_rank):
            board.set_piece(Square(file, 0), Piece(Color.WHITE, ptype))
            board.set_piece(Square(file, 1), Piece(Color.WHITE, PieceType.PAWN))
            board.set_piece(Square(file, 6), Piece(Color.BLACK, PieceType.PAWN))
            board.set_piece(Square(file, 7), Piece(Color.BLACK, ptype))
        return board

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Board):
            return NotImplemented
        return self._grid == other._grid
