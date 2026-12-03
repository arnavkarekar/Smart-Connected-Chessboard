"""The extended board grid, and the millimetre coordinates of its cells.

The gantry only ever stops on a *cell centre*. Cells with both indices in
0..7 are the 64 playing squares; cells outside that range belong to the
off-board margin ring and are used for the graveyard (captured pieces) and for
temporarily parking a piece that is in the way.

All travel runs along the centre lines of this grid -- along a rank, along a
file, or along an exact 45 degree diagonal -- never between cells. See
``router.py``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Collection, Iterator

from chessboard.config import Geometry

FILE_NAMES = "abcdefgh"

#: The eight directions a piece may travel in: four orthogonal, four diagonal.
DIRECTIONS: tuple[tuple[int, int], ...] = (
    (1, 0),
    (-1, 0),
    (0, 1),
    (0, -1),
    (1, 1),
    (1, -1),
    (-1, 1),
    (-1, -1),
)


#: The same eight directions, indexed by octant of atan2, for retreat vectors.
_OCTANTS: tuple[tuple[int, int], ...] = (
    (1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1),
)


@dataclass(frozen=True, slots=True, order=True)
class Cell:
    """A position on the extended grid. ``file``/``rank`` may be negative."""

    file: int
    rank: int

    def __str__(self) -> str:
        return self.label()

    def label(self) -> str:
        """``"e4"`` for a playing square, ``"<-1,3>"`` for a margin cell."""
        if self.is_square:
            return f"{FILE_NAMES[self.file]}{self.rank + 1}"
        return f"<{self.file},{self.rank}>"

    @property
    def is_square(self) -> bool:
        """True if this cell is one of the 64 playing squares."""
        return 0 <= self.file <= 7 and 0 <= self.rank <= 7

    @classmethod
    def from_square_name(cls, name: str) -> Cell:
        name = name.strip().lower()
        if len(name) != 2 or name[0] not in FILE_NAMES or not name[1].isdigit():
            raise ValueError(f"not a square name: {name!r}")
        rank = int(name[1]) - 1
        if not 0 <= rank <= 7:
            raise ValueError(f"not a square name: {name!r}")
        return cls(FILE_NAMES.index(name[0]), rank)

    def offset(self, df: int, dr: int) -> Cell:
        return Cell(self.file + df, self.rank + dr)


def square_cell(square) -> Cell:
    """Convert a ``chess_tracker.Square`` to a grid cell."""
    return Cell(square.file, square.rank)


class BoardMap:
    """Converts between grid cells and millimetre coordinates."""

    def __init__(self, geometry: Geometry) -> None:
        self.geo = geometry

    # ---------------------------------------------------------------- bounds

    def contains(self, cell: Cell) -> bool:
        lo, hi = self.geo.min_index, self.geo.max_index
        return lo <= cell.file <= hi and lo <= cell.rank <= hi

    def cells(self) -> Iterator[Cell]:
        lo, hi = self.geo.min_index, self.geo.max_index
        for rank in range(lo, hi + 1):
            for file in range(lo, hi + 1):
                yield Cell(file, rank)

    # ----------------------------------------------------------- coordinates

    def center(self, cell: Cell) -> tuple[float, float]:
        """Millimetre coordinates of a cell centre, from the homed corner."""
        return (
            self.geo.a1_center_x_mm + self.geo.square_mm * cell.file,
            self.geo.a1_center_y_mm + self.geo.square_mm * cell.rank,
        )

    def board_center(self) -> tuple[float, float]:
        return (self.geo.board_center_x_mm, self.geo.board_center_y_mm)

    def in_envelope(self, x: float, y: float, tol: float = 1e-6) -> bool:
        g = self.geo
        return (
            g.x_min_mm - tol <= x <= g.x_max_mm + tol
            and g.y_min_mm - tol <= y <= g.y_max_mm + tol
        )

    def clamp(self, x: float, y: float) -> tuple[float, float]:
        g = self.geo
        return (
            min(max(x, g.x_min_mm), g.x_max_mm),
            min(max(y, g.y_min_mm), g.y_max_mm),
        )

    def unreachable(self) -> list[Cell]:
        """Cells whose centre falls outside the gantry's travel envelope."""
        return [c for c in self.cells() if not self.in_envelope(*self.center(c))]

    # -------------------------------------------------------------- retreats

    def retreat_offset(
        self, cell: Cell, occupied: Collection[Cell] = (),
    ) -> tuple[float, float]:
        """Where to run after releasing a piece: clear of everything near it.

        The head carries nothing at this point, but the magnet is directly
        over the piece it has just set down, and it has to get off it without
        parking on top of one of its neighbours. A retreat is one square long,
        so whichever of the eight directions it takes lands the magnet on the
        neighbouring cell -- and if a piece is standing there, the magnet
        arrives on top of it and can drag it when the next move starts.

        So the direction is chosen by what is actually around the piece:
        empty neighbours first, and among those the one pointing furthest from
        the middle of the board, which keeps the head out of the busy part and
        matches what it used to do when nothing was in the way.
        """
        cx, cy = self.center(cell)
        bx, by = self.board_center()
        dx, dy = cx - bx, cy - by
        if abs(dx) < 1e-9 and abs(dy) < 1e-9:
            dx, dy = 0.0, -1.0  # dead centre: just head for the near edge
        outward = math.hypot(dx, dy)
        ox_hat, oy_hat = (dx / outward, dy / outward) if outward else (0.0, -1.0)

        taken = set(occupied)
        candidates: list[tuple[int, float, float, float]] = []
        for step_x, step_y in _OCTANTS:
            norm = math.hypot(step_x, step_y)
            ux, uy = step_x / norm, step_y / norm
            # One square along this direction is where the magnet ends up.
            neighbour = Cell(cell.file + step_x, cell.rank + step_y)
            for scale in (1.0, 0.75, 0.5):
                rx = ux * self.geo.retreat_scale_mm * scale
                ry = uy * self.geo.retreat_scale_mm * scale
                if self.in_envelope(cx + rx, cy + ry):
                    break
            else:
                continue
            clear = 0 if neighbour in taken else 1
            # Ties go to the most outward direction, as before.
            alignment = ux * ox_hat + uy * oy_hat
            candidates.append((clear, alignment, rx, ry))

        if candidates:
            _, _, rx, ry = max(candidates, key=lambda c: (c[0], c[1]))
            return (round(rx, 3), round(ry, 3))

        # Fully boxed in by the envelope: retreat inward rather than not at all.
        tx, ty = self.clamp(cx - ox_hat * self.geo.square_mm * 0.5,
                            cy - oy_hat * self.geo.square_mm * 0.5)
        return (round(tx - cx, 3), round(ty - cy, 3))


    # ----------------------------------------------------------- resting

    def rest_cell(
        self,
        occupied: Collection[Cell] = (),
        near: tuple[float, float] | None = None,
    ) -> Cell | None:
        """An empty cell to leave the head on between moves.

        The head has to wait somewhere, and waiting on an occupied square is
        the one choice with consequences: the magnet sits over a piece, and if
        it is energised by accident -- or the next move starts with a diagonal
        that clips it -- that piece moves when nobody asked it to. a1 is the
        worst of them, because that is where the origin is set and where a
        rook stands at the start of a game.

        The off-board ring is preferred over an empty square: it is never part
        of the playing area, so it stays clear however the game goes. The ring
        doubles as the graveyard, but it has 36 cells against at most 30
        captured pieces, so some of it is always free.
        """
        taken = set(occupied)
        here = near if near is not None else self.board_center()

        def nearest(cells: list[Cell]) -> Cell | None:
            free = [
                c for c in cells
                if c not in taken and self.in_envelope(*self.center(c))
            ]
            if not free:
                return None
            return min(free, key=lambda c: math.dist(self.center(c), here))

        return nearest(margin_ring(self.geo)) or nearest(list(self.cells()))


def margin_ring(geo: Geometry) -> list[Cell]:
    """The off-board cells, ordered outer ring first, corners first.

    Corners come first and each side is filled from its ends inward, so that
    graveyard pieces pile up at the extremities and leave the middle of each
    ring lane -- the part a route is most likely to need -- clear for longest.
    """
    lo, hi = geo.min_index, geo.max_index
    ring: list[Cell] = []
    for r in range(1, geo.margin_rings + 1):
        a, b = -r, 7 + r
        side: list[Cell] = []
        side += [Cell(a, a), Cell(b, a), Cell(a, b), Cell(b, b)]  # corners
        span = list(range(a + 1, b))
        ends = sorted(span, key=lambda i: -abs(i - 3.5))  # outside-in
        for i in ends:
            side += [Cell(i, a), Cell(i, b), Cell(a, i), Cell(b, i)]
        ring += [c for c in side if lo <= c.file <= hi and lo <= c.rank <= hi]
    seen: set[Cell] = set()
    return [c for c in ring if not (c in seen or seen.add(c))]


def graveyard_slots(geo: Geometry) -> dict[str, list[Cell]]:
    """Parking slots for captured pieces, one ordered list per colour.

    Pieces taken *from* white go to the low side of the ring, pieces taken from
    black to the high side, so the two heaps never contend for a slot. Each
    side gets 18 slots on a one-ring board and at most 15 are ever needed.
    """
    ring = margin_ring(geo)
    white = [c for c in ring if c.file < 0 or c.rank < 0]
    black = [c for c in ring if c not in set(white)]
    return {"white": white, "black": black}


def describe(geo: Geometry) -> dict[str, object]:
    """A summary of the physical setup, for the UI and for logs."""
    bm = BoardMap(geo)
    gy = graveyard_slots(geo)
    return {
        "square_mm": geo.square_mm,
        "a1_center_mm": [geo.a1_center_x_mm, geo.a1_center_y_mm],
        "board_center_mm": list(bm.board_center()),
        "cell_index_range": [geo.min_index, geo.max_index],
        "envelope_mm": {
            "x": [geo.x_min_mm, geo.x_max_mm],
            "y": [geo.y_min_mm, geo.y_max_mm],
        },
        "piece_diameter_mm": geo.piece_diameter_mm,
        "diagonal_clearance_mm": round(geo.clearance_mm(), 2),
        "graveyard_capacity": {k: len(v) for k, v in gy.items()},
        "unreachable_cells": [c.label() for c in bm.unreachable()],
    }
