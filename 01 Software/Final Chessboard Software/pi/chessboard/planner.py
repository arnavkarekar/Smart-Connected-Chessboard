"""Turning a chess move into a list of geometric segments for the board.

This is the module that answers "how do you move *this* piece". The Pi works
out everything positional -- which piece, by what route, what has to get out of
the way, where a captured piece goes -- and hands the board a flat list of
primitive segments. The firmware never needs to know what a knight is.

Four primitives cover every case:

===========  ====================================================
``move``     go to an absolute (x, y) in millimetres, at ``carry``
             (1x, magnet on) or ``travel`` (5x, magnet off) speed
``grab``     magnet on, then settle
``release``  magnet off, settle, then retreat at travel speed in
             the given direction -- away from the board centre
``dwell``    wait
===========  ====================================================

A plain move is one transfer: travel to the piece, grab, carry along the
route, release. A capture is two transfers. Castling is two. A knight whose
L-route is blocked becomes park / transfer / restore -- the piece in the way is
carried aside, the knight moves, and the piece goes back.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from typing import Iterable, Literal

from chess_tracker.state import GameState
from chess_tracker.types import Color, Move, Piece, PieceType, Square

from chessboard.config import Config
from chessboard.geometry import BoardMap, Cell, graveyard_slots, square_cell
from chessboard.router import Route, plan_route

Speed = Literal["carry", "travel"]
StepKind = Literal["transfer", "park", "restore", "capture", "spawn", "manual"]

PIECE_LETTER = {
    PieceType.KING: "K",
    PieceType.QUEEN: "Q",
    PieceType.ROOK: "R",
    PieceType.BISHOP: "B",
    PieceType.KNIGHT: "N",
    PieceType.PAWN: "P",
}


class PlanError(RuntimeError):
    """A move cannot be executed on the physical board."""


# --------------------------------------------------------------------- types


@dataclass(frozen=True, slots=True)
class Segment:
    """One primitive instruction for the board."""

    kind: Literal["move", "grab", "release", "dwell"]
    x: float = 0.0
    y: float = 0.0
    speed: Speed = "travel"
    ms: int = 0
    #: Retreat offset for ``release``, millimetres, relative to the drop point.
    rx: float = 0.0
    ry: float = 0.0

    def to_wire(self) -> dict[str, object]:
        if self.kind == "move":
            return {"t": "move", "x": round(self.x, 3), "y": round(self.y, 3),
                    "s": self.speed}
        if self.kind == "grab":
            return {"t": "grab", "ms": self.ms}
        if self.kind == "release":
            return {"t": "release", "ms": self.ms,
                    "rx": round(self.rx, 3), "ry": round(self.ry, 3)}
        return {"t": "dwell", "ms": self.ms}

    @classmethod
    def from_wire(cls, d: dict[str, object]) -> Segment:
        t = str(d.get("t", ""))
        if t == "move":
            return cls("move", float(d["x"]), float(d["y"]),
                       speed="carry" if d.get("s") == "carry" else "travel")
        if t == "grab":
            return cls("grab", ms=int(d.get("ms", 0)))
        if t == "release":
            return cls("release", ms=int(d.get("ms", 0)),
                       rx=float(d.get("rx", 0.0)), ry=float(d.get("ry", 0.0)))
        if t == "dwell":
            return cls("dwell", ms=int(d.get("ms", 0)))
        raise ValueError(f"unknown segment type: {t!r}")


@dataclass(slots=True)
class PlanStep:
    """A group of segments that accomplishes one human-meaningful thing."""

    kind: StepKind
    label: str
    segments: list[Segment] = field(default_factory=list)
    from_cell: Cell | None = None
    to_cell: Cell | None = None
    route: Route | None = None
    #: For ``manual`` steps: what the operator has to do before carrying on.
    prompt: str | None = None

    def to_wire(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "label": self.label,
            "from": self.from_cell.label() if self.from_cell else None,
            "to": self.to_cell.label() if self.to_cell else None,
            "route": [c.label() for c in self.route.waypoints] if self.route else [],
            "waypoints_mm": [],
            "segments": [s.to_wire() for s in self.segments],
            "prompt": self.prompt,
        }


@dataclass(slots=True)
class MovePlan:
    """Everything the board must do to play one chess move."""

    uid: str
    san: str
    label: str
    steps: list[PlanStep] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    estimated_seconds: float = 0.0
    carry_mm: float = 0.0
    travel_mm: float = 0.0

    @property
    def segments(self) -> list[Segment]:
        return [s for step in self.steps for s in step.segments]

    @property
    def needs_operator(self) -> bool:
        return any(s.kind == "manual" for s in self.steps)

    def chunks(self) -> list[tuple[list[Segment], str | None]]:
        """Split into runs of segments separated by operator prompts.

        The board can only be handed segments. A plan that needs a human to put
        a promoted queen on the board is therefore sent in pieces: run the
        segments up to the prompt, wait for the operator to confirm in the
        dashboard, then send the rest.
        """
        out: list[tuple[list[Segment], str | None]] = []
        current: list[Segment] = []
        for step in self.steps:
            if step.kind == "manual":
                out.append((current, step.prompt))
                current = []
            else:
                current.extend(step.segments)
        if current or not out:
            out.append((current, None))
        return out

    def to_wire(self) -> dict[str, object]:
        return {
            "uid": self.uid,
            "san": self.san,
            "label": self.label,
            "steps": [s.to_wire() for s in self.steps],
            "notes": self.notes,
            "estimated_seconds": round(self.estimated_seconds, 2),
            "carry_mm": round(self.carry_mm, 1),
            "travel_mm": round(self.travel_mm, 1),
            "needs_operator": self.needs_operator,
            "segment_count": len(self.segments),
        }


# ------------------------------------------------------------------- builder


class Planner:
    """Builds :class:`MovePlan` objects for a given physical configuration."""

    def __init__(self, config: Config) -> None:
        self.cfg = config
        self.bmap = BoardMap(config.geometry)
        self._graveyard = graveyard_slots(config.geometry)

    # ------------------------------------------------------------ occupancy

    def occupancy(self, state: GameState) -> dict[Cell, Piece]:
        out: dict[Cell, Piece] = {}
        for rank in range(8):
            for file in range(8):
                piece = state.board.get_piece(Square(file, rank))
                if piece is not None:
                    out[Cell(file, rank)] = piece
        return out

    def graveyard_occupancy(self, taken: Iterable[Cell]) -> set[Cell]:
        return set(taken)

    # ----------------------------------------------------------------- plan

    def plan(
        self,
        state: GameState,
        move: Move,
        *,
        head_mm: tuple[float, float] | None = None,
        graveyard_used: dict[Cell, Piece] | None = None,
        san: str = "",
        hand_side: Color | None = None,
    ) -> MovePlan:
        """Plan ``move`` against the position ``state`` (before the move).

        ``hand_side`` is manual mode: the colour a human moves by hand. Those
        pieces have magnets in them like any other, so the head must not pass
        under them -- it would drag them -- and it must never pick one up. They
        become cells the route has to go around rather than through, and a
        capture asks for the piece to be lifted off by hand.
        """
        occ: dict[Cell, Piece] = self.occupancy(state)
        occ.update(graveyard_used or {})
        untouchable = frozenset(
            cell for cell, piece in occ.items()
            if hand_side is not None and piece.color is hand_side
        )
        ctx = _Context(
            planner=self,
            occ=occ,
            head=head_mm or self.bmap.board_center(),
            untouchable=untouchable,
        )

        src = square_cell(move.from_square)
        dst = square_cell(move.to_square)
        mover = move.piece
        label = f"{PIECE_LETTER[mover.type]}{src.label()}-{dst.label()}"
        plan = MovePlan(uid=uuid.uuid4().hex[:12], san=san or label, label=label)

        # 1. A captured piece leaves the board before anything else moves, so
        #    the destination square is empty when the mover arrives.
        if move.is_en_passant:
            back = -1 if mover.color is Color.WHITE else 1
            victim_cell = Cell(dst.file, dst.rank + back)
        elif move.captured is not None:
            victim_cell = dst
        else:
            victim_cell = None

        if victim_cell is not None:
            victim = ctx.occ.get(victim_cell)
            if victim is None:
                raise PlanError(
                    f"expected a piece on {victim_cell.label()} to capture"
                )
            if hand_side is not None and victim.color is hand_side:
                # The gantry does not touch this side's pieces, so the capture
                # is a request rather than a movement. It leaves the board in
                # your hand, not on the graveyard ring, so nothing records it
                # there either.
                name = f"{victim.color.name.lower()} {victim.type.name.lower()}"
                plan.steps.append(PlanStep(
                    kind="manual",
                    label=f"take the {name} off {victim_cell.label()} by hand",
                    prompt=(
                        f"{san or label} captures the {name} on "
                        f"{victim_cell.label()}. Lift it off the board, then "
                        "confirm."
                    ),
                    from_cell=victim_cell,
                ))
                plan.notes.append(
                    f"Manual mode: take the {name} off {victim_cell.label()} "
                    "yourself; the gantry will not touch it."
                )
                # It is off the board from here on, so the mover can land there
                # and routes may cross the square.
                del ctx.occ[victim_cell]
                ctx.untouchable = ctx.untouchable - {victim_cell}
                victim_cell = None
            else:
                slot = ctx.free_graveyard_slot(victim.color)
                ctx.transfer(
                    plan, victim_cell, slot, victim,
                    kind="capture",
                    label=f"capture "
                          f"{PIECE_LETTER[victim.type]}{victim_cell.label()}"
                          f" -> graveyard {slot.label()}",
                )

        # 2. Castling moves the rook first. The rook's rank is guaranteed clear
        #    by the castling rules, and getting it home before the king means
        #    neither piece has to be carried over the other.
        if move.is_castle:
            rank = src.rank
            kingside = dst.file > src.file
            rook_from = Cell(7 if kingside else 0, rank)
            rook_to = Cell(5 if kingside else 3, rank)
            rook = ctx.occ.get(rook_from)
            if rook is None:
                raise PlanError(f"no rook on {rook_from.label()} to castle with")
            ctx.transfer(
                plan, rook_from, rook_to, rook,
                label=f"rook {rook_from.label()}-{rook_to.label()}",
            )
            # The king now has the rook sitting between it and its destination,
            # so it goes around through the off-board ring instead.
            ctx.transfer(
                plan, src, dst, mover,
                label=f"king {src.label()}-{dst.label()}",
                allow_margin=True,
            )
            plan.notes.append(
                "Castling: rook first, then the king routes through the "
                "off-board margin so it never crosses the rook."
            )
        # 3. A promoting pawn comes off the board and the new piece goes on.
        elif move.promotion is not None:
            slot = ctx.free_graveyard_slot(mover.color)
            ctx.transfer(
                plan, src, slot, mover,
                kind="capture",
                label=f"promoted pawn {src.label()} -> graveyard {slot.label()}",
            )
            ctx.spawn_promoted(plan, mover.color, move.promotion, dst)
        else:
            ctx.transfer(plan, src, dst, mover, label=label)

        ctx.finish(plan)
        return plan

    # --------------------------------------------------------------- helpers

    def graveyard_order(self, color: Color) -> list[Cell]:
        return self._graveyard["white" if color is Color.WHITE else "black"]


@dataclass(slots=True)
class _Context:
    """Mutable scratch state while a single plan is being built."""

    planner: Planner
    occ: dict[Cell, Piece]
    head: tuple[float, float]
    #: Cells the gantry may not pass under or touch, because a human owns the
    #: pieces standing on them. Set in manual mode.
    untouchable: frozenset[Cell] = frozenset()
    carry_mm: float = 0.0
    travel_mm: float = 0.0
    seconds: float = 0.0

    @property
    def cfg(self) -> Config:
        return self.planner.cfg

    @property
    def bmap(self) -> BoardMap:
        return self.planner.bmap

    # ----------------------------------------------------------- graveyard

    def free_graveyard_slot(self, color: Color) -> Cell:
        for cell in self.planner.graveyard_order(color):
            if cell not in self.occ:
                return cell
        raise PlanError(
            f"no free graveyard slot for a {color.name.lower()} piece; "
            "clear some captured pieces off the board"
        )

    def find_graveyard_piece(self, color: Color, kind: PieceType) -> Cell | None:
        """A piece of this type already off the board, newest first."""
        order = self.planner.graveyard_order(color)
        for cell in reversed(order):
            piece = self.occ.get(cell)
            if piece is not None and piece.color is color and piece.type is kind:
                return cell
        return None

    # ------------------------------------------------------------ segments

    def _emit_move(self, step: PlanStep, x: float, y: float, speed: Speed) -> None:
        if not self.bmap.in_envelope(x, y):
            raise PlanError(
                f"({x:.1f}, {y:.1f}) mm is outside the gantry's travel envelope"
            )
        dist = math.dist(self.head, (x, y))
        if dist < 1e-6:
            return
        motion = self.cfg.motion
        rate = motion.carry_mm_per_s if speed == "carry" else motion.travel_mm_per_s
        if speed == "carry":
            self.carry_mm += dist
        else:
            self.travel_mm += dist
        self.seconds += dist / rate
        self.head = (x, y)
        step.segments.append(Segment("move", x, y, speed=speed))

    def _emit_grab(self, step: PlanStep) -> None:
        ms = self.cfg.motion.grab_settle_ms
        self.seconds += ms / 1000.0
        step.segments.append(Segment("grab", ms=ms))

    def _emit_release(self, step: PlanStep, cell: Cell) -> None:
        motion = self.cfg.motion
        # Everything except the piece being set down right here: the head has
        # to come off it without landing on one of its neighbours.
        around = {c for c in self.occ if c != cell}
        rx, ry = self.bmap.retreat_offset(cell, around)
        cx, cy = self.bmap.center(cell)
        self.seconds += motion.release_settle_ms / 1000.0
        retreat = math.hypot(rx, ry)
        self.travel_mm += retreat
        self.seconds += retreat / motion.travel_mm_per_s
        self.head = (cx + rx, cy + ry)
        step.segments.append(
            Segment("release", ms=motion.release_settle_ms, rx=rx, ry=ry)
        )

    # ------------------------------------------------------------ transfers

    def transfer(
        self,
        plan: MovePlan,
        src: Cell,
        dst: Cell,
        piece: Piece,
        *,
        label: str,
        kind: StepKind = "transfer",
        allow_margin: bool | None = None,
        depth: int = 0,
    ) -> None:
        """Carry one piece from ``src`` to ``dst``, clearing the way first."""
        if self.occ.get(src) is None:
            raise PlanError(f"nothing on {src.label()} to move")
        if dst in self.occ:
            raise PlanError(
                f"{dst.label()} is occupied by "
                f"{PIECE_LETTER[self.occ[dst].type]}; it must be cleared first"
            )

        route = plan_route(
            self.bmap, src, dst, set(self.occ), self.cfg.routing,
            allow_margin=allow_margin, forbidden=self.untouchable,
        )
        if route is None:
            raise PlanError(
                f"no centre-line route from {src.label()} to {dst.label()}"
                + (
                    " with evacuation disabled"
                    if self.cfg.routing.strategy == "route"
                    else ""
                )
            )

        parked: list[tuple[Cell, Cell, Piece]] = []
        if route.blockers:
            if depth >= 1:
                raise PlanError(
                    f"clearing the way to {dst.label()} would need pieces moved "
                    "out of the way of pieces being moved out of the way"
                )
            if len(route.blockers) > self.cfg.routing.max_evacuations:
                raise PlanError(
                    f"{len(route.blockers)} pieces block "
                    f"{src.label()}-{dst.label()}; the limit is "
                    f"{self.cfg.routing.max_evacuations}"
                )
            protected = {src, dst} | {
                c for leg in route.legs for c in leg.cells(include_start=True)
            }
            for blocker in route.blockers:
                park = self.choose_park(blocker, protected, src=src, dst=dst)
                moved = self.occ[blocker]
                self.transfer(
                    plan, blocker, park, moved,
                    kind="park",
                    label=f"move {PIECE_LETTER[moved.type]}{blocker.label()} "
                          f"aside to {park.label()}",
                    depth=depth + 1,
                )
                parked.append((blocker, park, moved))
                protected.add(park)
            plan.notes.append(
                f"{src.label()}-{dst.label()} is blocked by "
                + ", ".join(b.label() for b, _, _ in parked)
                + "; moved aside and put back afterwards."
            )
            # Re-route now that the way is clear, so the carried leg is exact.
            route = plan_route(
                self.bmap, src, dst, set(self.occ), self.cfg.routing,
                allow_margin=allow_margin, forbidden=self.untouchable,
            )
            if route is None or not route.is_clear:
                raise PlanError(
                    f"still no clear route from {src.label()} to {dst.label()} "
                    "after clearing the way"
                )

        step = PlanStep(kind=kind, label=label, from_cell=src, to_cell=dst,
                        route=route)
        sx, sy = self.bmap.center(src)
        self._emit_move(step, sx, sy, "travel")
        self._emit_grab(step)
        for cell in route.waypoints[1:]:
            cx, cy = self.bmap.center(cell)
            self._emit_move(step, cx, cy, "carry")
        self._emit_release(step, dst)
        plan.steps.append(step)

        del self.occ[src]
        self.occ[dst] = piece

        # Put the evacuated pieces back, last one out first.
        for blocker, park, moved in reversed(parked):
            self.transfer(
                plan, park, blocker, moved,
                kind="restore",
                label=f"put {PIECE_LETTER[moved.type]} back on {blocker.label()}",
                depth=depth + 1,
            )

    def choose_park(
        self, blocker: Cell, protected: set[Cell], *, src: Cell, dst: Cell,
    ) -> Cell:
        """Where to put a piece that is in the way.

        Candidates are scored on which side of the board edge they are
        (``routing.prefer_margin_parking``, off by default, so a piece moved
        aside for a moment stays on a square and the head stays over the
        board), how far the detour is, and whether the piece can get back
        afterwards. A park spot is only accepted if the route to it is
        completely clear -- clearing the way for a piece that is itself
        clearing the way gets out of hand fast.

        The route home is checked against the board **as it will be when the
        piece goes home**, not as it is now: by then the piece this is all for
        has left ``src`` and is standing on ``dst``. Checking against the board
        as it is now reads one square as blocked that will be clear and, worse,
        one as clear that will be blocked -- and a park spot the piece cannot
        get back from fails the whole move late, after the gantry has already
        carried things around.
        """
        occupied = set(self.occ)
        prefer_margin = self.cfg.routing.prefer_margin_parking
        candidates: list[tuple[tuple[int, float], Cell]] = []

        pool: list[Cell] = []
        for cell in self.bmap.cells():
            if cell in occupied or cell in protected:
                continue
            pool.append(cell)
        # Nearest first keeps the search cheap and the detours short.
        bx, by = self.bmap.center(blocker)
        pool.sort(key=lambda c: math.dist(self.bmap.center(c), (bx, by)))

        for cell in pool[:40]:
            # Check the route under the same rule the move itself will use.
            # A square-to-square park is not allowed through the ring, so
            # approving it here with the ring available would hand back a spot
            # the transfer then cannot reach without clearing the way again.
            margin_ok = self.cfg.routing.use_margin_for_routing or not (
                blocker.is_square and cell.is_square
            )
            out = plan_route(
                self.bmap, blocker, cell, occupied, self.cfg.routing,
                allow_margin=margin_ok, forbidden=self.untouchable,
            )
            if out is None or not out.is_clear:
                continue
            # src empties, dst fills, this piece is the one on the move, and
            # every other blocker is assumed to be home again by then.
            later = (occupied - {blocker, src}) | {cell, dst}
            back = plan_route(
                self.bmap, cell, blocker, later, self.cfg.routing,
                allow_margin=margin_ok, forbidden=self.untouchable,
            )
            if back is None or not back.is_clear:
                continue
            rank = 0 if (cell.is_square is False) == prefer_margin else 1
            candidates.append(((rank, out.length_mm + back.length_mm), cell))
            if len(candidates) >= 6:
                break

        if not candidates:
            raise PlanError(
                f"nowhere to park the piece on {blocker.label()}: every nearby "
                "cell is occupied or needed by the move"
            )
        candidates.sort(key=lambda item: item[0])
        return candidates[0][1]

    def spawn_promoted(
        self, plan: MovePlan, color: Color, kind: PieceType, dst: Cell
    ) -> None:
        """Bring the promoted piece onto ``dst``."""
        source = self.find_graveyard_piece(color, kind)
        name = f"{color.name.lower()} {kind.name.lower()}"
        if source is None:
            plan.steps.append(
                PlanStep(
                    kind="manual",
                    label=f"place a {name} on {dst.label()}",
                    prompt=(
                        f"No {name} has been captured yet, so there is none to "
                        f"bring back. Put a {name} on {dst.label()} by hand, "
                        "then confirm."
                    ),
                    to_cell=dst,
                )
            )
            plan.notes.append(
                f"Promotion needs a {name} placed by hand on {dst.label()}."
            )
            self.occ[dst] = Piece(color, kind)
            return
        self.transfer(
            plan, source, dst, Piece(color, kind),
            kind="spawn",
            label=f"bring the {name} from {source.label()} to {dst.label()}",
        )

    # ----------------------------------------------------------------- done

    def finish(self, plan: MovePlan) -> None:
        plan.carry_mm = self.carry_mm
        plan.travel_mm = self.travel_mm
        plan.estimated_seconds = self.seconds
