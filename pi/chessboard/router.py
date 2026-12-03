"""Finding a path for a carried piece.

The one hard rule: a carried piece only ever travels along the **centre lines**
of the grid. A leg of a route runs from one cell centre to another along a
rank, a file, or an exact 45 degree diagonal. The head never drives between
cells, so a piece is always over the middle of a tile or over the middle of the
line joining two tile centres.

That turns path-finding into a small graph search. The nodes are grid cells;
an edge is a straight slide of any length in one of the eight directions. A
bishop's move is one leg. A knight's move is two (``g1 -> g3 -> f3``), or more
if those cells are busy. When no leg sequence is free of other pieces, the
search still returns the cheapest one and reports exactly which pieces are in
the way, so the planner can move them aside and put them back.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field

from chessboard.config import Routing
from chessboard.geometry import DIRECTIONS, BoardMap, Cell

#: Longest single slide considered, in cells. Ten covers the whole grid.
_MAX_SLIDE = 10


@dataclass(frozen=True, slots=True)
class Leg:
    """One straight slide between two cell centres."""

    start: Cell
    end: Cell

    @property
    def direction(self) -> tuple[int, int]:
        df = self.end.file - self.start.file
        dr = self.end.rank - self.start.rank
        n = max(abs(df), abs(dr)) or 1
        return (df // n, dr // n)

    @property
    def steps(self) -> int:
        return max(
            abs(self.end.file - self.start.file),
            abs(self.end.rank - self.start.rank),
        )

    def cells(self, include_start: bool = False) -> list[Cell]:
        """Every cell the leg passes over, in order."""
        df, dr = self.direction
        out = [self.start] if include_start else []
        cur = self.start
        for _ in range(self.steps):
            cur = cur.offset(df, dr)
            out.append(cur)
        return out


@dataclass(slots=True)
class Route:
    """A centre-line path from one cell to another."""

    #: Turn points, starting at the origin and ending at the destination.
    waypoints: list[Cell]
    #: Occupied cells the route passes over, in travel order. Empty means the
    #: route is clear and the piece can be carried straight through.
    blockers: list[Cell] = field(default_factory=list)
    #: Path length in millimetres, excluding penalties.
    length_mm: float = 0.0

    @property
    def is_clear(self) -> bool:
        return not self.blockers

    @property
    def legs(self) -> list[Leg]:
        return [
            Leg(a, b) for a, b in zip(self.waypoints, self.waypoints[1:])
        ]

    @property
    def start(self) -> Cell:
        return self.waypoints[0]

    @property
    def end(self) -> Cell:
        return self.waypoints[-1]

    def describe(self) -> str:
        return " -> ".join(c.label() for c in self.waypoints)


def _aligned(a: Cell, b: Cell) -> tuple[int, int] | None:
    """The direction from a to b if they share a rank, file or diagonal."""
    df, dr = b.file - a.file, b.rank - a.rank
    if df == 0 and dr == 0:
        return None
    if df == 0 or dr == 0 or abs(df) == abs(dr):
        n = max(abs(df), abs(dr))
        return (df // n, dr // n)
    return None


def straight_route(a: Cell, b: Cell, square_mm: float) -> Route | None:
    """The single-leg route from a to b, if one exists."""
    if _aligned(a, b) is None:
        return None
    return Route(waypoints=[a, b], length_mm=_leg_length(a, b, square_mm))


def _leg_length(a: Cell, b: Cell, square_mm: float) -> float:
    return math.hypot(b.file - a.file, b.rank - a.rank) * square_mm


def find_route(
    bmap: BoardMap,
    start: Cell,
    goal: Cell,
    occupied: set[Cell],
    routing: Routing,
    *,
    blocker_penalty_mm: float | None = None,
    allow_margin: bool = False,
    forbidden: frozenset[Cell] = frozenset(),
    max_legs: int = 4,
) -> Route | None:
    """Cheapest centre-line route from ``start`` to ``goal``.

    ``occupied`` is the set of cells holding a piece, not counting the piece
    being moved (so ``start`` itself is ignored) and not counting ``goal``,
    which the caller must have cleared already.

    Crossing an occupied cell costs ``blocker_penalty_mm``, which defaults to
    the large value in ``routing``. Because that dwarfs any real path length, a
    clear route always wins when one exists; when none does, the search returns
    the cheapest obstructed route and lists what blocks it. Lowering the
    penalty (``Routing.strategy == "evacuate"``) makes the search prefer the
    geometrically shortest route and simply move the blockers out of the way.
    """
    if not bmap.contains(start) or not bmap.contains(goal):
        return None
    if start == goal:
        return Route(waypoints=[start])

    if start in forbidden or goal in forbidden:
        return None

    penalty = (
        routing.blocker_penalty_mm
        if blocker_penalty_mm is None
        else blocker_penalty_mm
    )
    square_mm = bmap.geo.square_mm
    busy = (occupied - {start}) - {goal}

    def usable(cell: Cell) -> bool:
        """Cells a route may travel over.

        The off-board margin ring is reserved for the graveyard and for parking
        evacuated pieces. Letting ordinary moves detour through it finds clear
        routes all the way around the board, which works but is slow and puts
        the head where captured pieces live, so by default a route stays on the
        64 squares unless one of its endpoints is itself a margin cell.
        """
        if not bmap.contains(cell):
            return False
        # Cells the head may not pass under at all. An occupied cell can be
        # crossed, because the planner moves what is on it out of the way
        # first; a forbidden one cannot, because nothing is going to move it.
        if cell in forbidden:
            return False
        if cell.is_square or allow_margin:
            return True
        return cell in (start, goal)

    # State: (cell, index into DIRECTIONS of the leg that arrived here, legs so
    # far). Tracking the arrival direction lets a turn be charged for.
    start_state = (start, -1, 0)
    best: dict[tuple[Cell, int], float] = {(start, -1): 0.0}
    prev: dict[tuple[Cell, int, int], tuple[Cell, int, int] | None] = {start_state: None}
    heap: list[tuple[float, int, Cell, int, int]] = [(0.0, 0, start, -1, 0)]
    counter = 1
    goal_state: tuple[Cell, int, int] | None = None

    while heap:
        cost, _, cell, in_dir, legs = heapq.heappop(heap)
        key = (cell, in_dir)
        if cost > best.get(key, math.inf) + 1e-9:
            continue
        if cell == goal:
            goal_state = (cell, in_dir, legs)
            break
        if legs >= max_legs:
            continue

        for d_idx, (df, dr) in enumerate(DIRECTIONS):
            turn = routing.turn_penalty_mm if in_dir not in (-1, d_idx) else 0.0
            unit = math.hypot(df, dr) * square_mm
            cur = cell
            crossed = 0
            for step in range(1, _MAX_SLIDE + 1):
                cur = cur.offset(df, dr)
                if not usable(cur):
                    break
                if cur in busy:
                    # A route may pass over an occupied cell -- the planner
                    # evacuates it first -- but may never stop on one.
                    crossed += 1
                    continue
                new_cost = cost + turn + unit * step + penalty * crossed
                nkey = (cur, d_idx)
                if new_cost + 1e-9 < best.get(nkey, math.inf):
                    best[nkey] = new_cost
                    state = (cur, d_idx, legs + 1)
                    prev[state] = (cell, in_dir, legs)
                    heapq.heappush(heap, (new_cost, counter, cur, d_idx, legs + 1))
                    counter += 1

    if goal_state is None:
        return None

    # Walk the predecessor chain back to the start.
    chain: list[Cell] = []
    state: tuple[Cell, int, int] | None = goal_state
    while state is not None:
        chain.append(state[0])
        state = prev.get(state)
    waypoints = list(reversed(chain))

    route = Route(waypoints=waypoints)
    route.length_mm = sum(
        _leg_length(a, b, square_mm) for a, b in zip(waypoints, waypoints[1:])
    )
    seen: set[Cell] = set()
    for leg in route.legs:
        for c in leg.cells():
            if c in busy and c not in seen:
                seen.add(c)
                route.blockers.append(c)
    return route


def plan_route(
    bmap: BoardMap,
    start: Cell,
    goal: Cell,
    occupied: set[Cell],
    routing: Routing,
    *,
    allow_margin: bool | None = None,
    forbidden: frozenset[Cell] = frozenset(),
) -> Route | None:
    """Pick a route according to the configured strategy.

    * ``auto``     -- a clear route if one exists, otherwise the cheapest
                      obstructed route so its blockers can be moved aside.
    * ``route``    -- a clear route or nothing.
    * ``evacuate`` -- the geometrically shortest route, moving whatever is in
                      the way. Always two legs for a knight.
    """
    strategy = routing.strategy
    if allow_margin is None:
        # A journey that starts or ends off the board (a capture heading for the
        # graveyard, a piece being parked) is allowed to use the ring.
        allow_margin = routing.use_margin_for_routing or not (
            start.is_square and goal.is_square
        )

    if strategy == "evacuate":
        # Make obstruction cheap so distance decides, but not free, so an
        # equally short clear route still wins.
        return find_route(
            bmap, start, goal, occupied, routing,
            blocker_penalty_mm=routing.turn_penalty_mm,
            allow_margin=allow_margin, forbidden=forbidden,
        )

    route = find_route(
        bmap, start, goal, occupied, routing, allow_margin=allow_margin,
        forbidden=forbidden,
    )
    if route is None:
        return None
    if strategy == "route" and not route.is_clear:
        return None
    return route
