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

    def under_tile(self, x: float, y: float, tol: float = 1e-6) -> bool:
        """Is this point still underneath the 8x8 playing area?

        The envelope is wider than the board -- it has to be, or the graveyard
        ring would be out of reach -- but the far end of that travel is where
        the carriage meets the frame. Staying under a tile keeps a comfortable
        margin from the limits on every side, which is why it is worth
        preferring even when the envelope would allow more.
        """
        g = self.geo
        half = g.square_mm / 2.0
        x0 = g.a1_center_x_mm - half
        x1 = g.a1_center_x_mm + g.square_mm * 7.0 + half
        y0 = g.a1_center_y_mm - half
        y1 = g.a1_center_y_mm + g.square_mm * 7.0 + half
        return (x0 - tol <= x <= x1 + tol) and (y0 - tol <= y <= y1 + tol)

    # -------------------------------------------------------------- retreats

    def retreat_offset(
        self, cell: Cell, occupied: Collection[Cell] = (),
    ) -> tuple[float, float]:
        """Where to run after releasing a piece.

        It runs at travel speed, carrying nothing, and has two jobs: get the
        magnet off the piece it just set down, and stop somewhere harmless.
        Three things decide the direction, in this order.

        **Stay under a tile.** A retreat that leaves the playing area heads for
        the part of the travel where the carriage meets the frame, and running
        into the end of travel is what damages a motor. Under a tile there is
        a wide margin on every side, so this outranks everything else.

        **Keep off other pieces.** A full retreat is one square long, so it
        lands the magnet on the neighbouring cell -- and a piece standing there
        gets a magnet parked on top of it. Where the neighbour is occupied the
        retreat stops half way instead, between the two, touching neither.

        **Then go as far as it can, outward.** With room on all sides that is
        a full square away from the middle of the board: what it has always
        done, and still the best place to wait.
        """
        cx, cy = self.center(cell)
        bx, by = self.board_center()
        dx, dy = cx - bx, cy - by
        span = math.hypot(dx, dy)
        out_x, out_y = (dx / span, dy / span) if span else (0.0, -1.0)

        taken = set(occupied)
        best: tuple[tuple[int, int, float, float], float, float] | None = None
        for step_x, step_y in _OCTANTS:
            norm = math.hypot(step_x, step_y)
            ux, uy = step_x / norm, step_y / norm
            neighbour = Cell(cell.file + step_x, cell.rank + step_y)
            clear = neighbour not in taken
            # Half way when a piece is standing in the landing spot.
            reach = self.geo.retreat_scale_mm * (1.0 if clear else 0.5)
            for scale in (1.0, 0.75, 0.5, 0.25):
                rx, ry = ux * reach * scale, uy * reach * scale
                if not self.in_envelope(cx + rx, cy + ry):
                    continue
                key = (
                    1 if self.under_tile(cx + rx, cy + ry) else 0,
                    1 if clear else 0,
                    round(math.hypot(rx, ry), 3),
                    round(ux * out_x + uy * out_y, 6),
                )
                if best is None or key > best[0]:
                    best = (key, rx, ry)

        if best is not None:
            return (round(best[1], 3), round(best[2], 3))

        # Nothing fits at all: edge inward rather than stay on the piece.
        tx, ty = self.clamp(cx - out_x * self.geo.square_mm * 0.5,
                            cy - out_y * self.geo.square_mm * 0.5)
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

        It waits under an empty *tile*, not out on the ring. The ring would
        always be clear of pieces, but it sits at the outer end of the travel,
        near the frame, and that is where a motor gets hurt. An empty square
        is clear of pieces too and leaves a wide margin from the limits on
        every side, so during a game the head never leaves the board.

        The nearest free square wins, because the less it travels to go and
        wait, the less there is to go wrong. a1 is kept out of it even when
        empty: it is where the origin gets set, and finding the head sat on it
        is exactly the thing that makes you wonder whether the board is where
        it thinks it is.
        """
        taken = set(occupied) | {Cell(0, 0)}
        here = near if near is not None else self.board_center()

        def nearest(cells: list[Cell]) -> Cell | None:
            free = [
                c for c in cells
                if c not in taken and self.in_envelope(*self.center(c))
            ]
            if not free:
                return None
            return min(free, key=lambda c: math.dist(self.center(c), here))

        squares = [c for c in self.cells() if c.is_square]
        # The ring is only a fallback, and a board with 64 squares and at most
        # 32 pieces never needs it.
        return nearest(squares) or nearest(margin_ring(self.geo))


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
