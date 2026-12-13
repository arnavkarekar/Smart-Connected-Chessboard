"""Configuration for the physical chessboard.

Every physical number lives here. Defaults were derived from the project's own
laser-cutting files and the verified ESP32-S3 bench sketches:

  * ``Chessboard Laser Engraving/Chessboard.svg`` -- 8x8 of 40 mm squares with
    their top-left corner at (62, 62) on a 444 x 444 mm plate, so the playing
    area is 320 x 320 mm with a 62 mm margin on all four sides.
  * ``Chessboard Software/working_code.txt`` -- CoreXY, 200 step/rev motors,
    16 microsteps, 20-tooth pulleys on 2 mm pitch belt => 80 microsteps/mm, and
    a verified "1x" step rate of 1250 steps/s (400 us half period).

A 62 mm margin is wider than one 40 mm square, which is why the grid can be
extended by exactly one off-board ring at the same 40 mm pitch: the ring cell
centres sit 40 mm outside the playing area and their 40 mm footprints still
fall inside the plate.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class Geometry:
    """Where the squares are, in millimetres from the homed corner."""

    #: Centre-to-centre distance between neighbouring squares.
    square_mm: float = 40.0
    #: Centre of a1, measured from the machine origin. The origin is set by
    #: sliding the head onto a1 by hand, so these are 0 until calibration
    #: measures them -- a square you can see is the one place zero can be put
    #: exactly, and a corner of the frame corresponds to nothing on the plate.
    a1_center_x_mm: float = 0.0
    a1_center_y_mm: float = 0.0
    #: How many off-board rings of cells surround the 8x8 board. 1 ring gives
    #: cell indices -1..8 on both axes, used for the graveyard and for parking
    #: evacuated pieces.
    margin_rings: int = 1
    #: Travel limits of the gantry, millimetres from a1's centre. With the
    #: origin on a1, travel towards the home corner is negative: the off-board
    #: ring that holds captured pieces sits at -40 mm, so a floor of zero would
    #: put every one of those cells out of reach. a1's centre is 82 mm in from
    #: the corner of a 444 mm plate, so the span is -82 .. 362.
    x_min_mm: float = -82.0
    x_max_mm: float = 362.0
    y_min_mm: float = -82.0
    y_max_mm: float = 362.0
    #: Diameter of a piece's magnetic base. Used only to check that centre-line
    #: travel actually clears neighbouring pieces.
    piece_diameter_mm: float = 22.0
    #: How far the head runs outward after it releases a piece. One square is
    #: plenty to get the magnet clear of the piece it just set down.
    retreat_scale_mm: float = 40.0

    @property
    def min_index(self) -> int:
        return -self.margin_rings

    @property
    def max_index(self) -> int:
        return 7 + self.margin_rings

    @property
    def board_center_x_mm(self) -> float:
        return self.a1_center_x_mm + 3.5 * self.square_mm

    @property
    def board_center_y_mm(self) -> float:
        return self.a1_center_y_mm + 3.5 * self.square_mm

    def clearance_mm(self) -> float:
        """Gap between a carried piece and a piece on an adjacent square.

        Centre-line travel passes neighbouring square centres at exactly one
        square pitch, so the gap is ``pitch - diameter``. Diagonal travel
        passes at ``pitch / sqrt(2)``, which is the tighter of the two.
        """
        return self.square_mm * 0.7071 - self.piece_diameter_mm


@dataclass(frozen=True, slots=True)
class Motion:
    """Step rates and the two speed classes."""

    steps_per_mm: float = 80.0
    #: "1x": the rate the bench sketch proved, used whenever the magnet is on.
    carry_steps_per_s: float = 1250.0
    #: Travel is this many times faster than carry, used only magnet-off.
    travel_multiplier: float = 5.0
    #: Steps spent ramping in and out of the target rate.
    ramp_steps: int = 800
    #: Step rate a move starts and ends at.
    start_steps_per_s: float = 312.0
    #: Settling time after the magnet switches state, milliseconds.
    grab_settle_ms: int = 180
    release_settle_ms: int = 150
    #: How far the head retreats, away from the board centre, after releasing.
    retreat_mm: float = 40.0

    @property
    def travel_steps_per_s(self) -> float:
        return self.carry_steps_per_s * self.travel_multiplier

    @property
    def carry_mm_per_s(self) -> float:
        return self.carry_steps_per_s / self.steps_per_mm

    @property
    def travel_mm_per_s(self) -> float:
        return self.travel_steps_per_s / self.steps_per_mm


@dataclass(frozen=True, slots=True)
class BoardConnection:
    """How to reach the ESP32-S3 over WiFi."""

    host: str = "chessboard.local"
    port: int = 3232
    connect_timeout_s: float = 6.0
    #: A plan is abandoned if the board reports nothing for this long.
    plan_timeout_s: float = 240.0
    #: Reconnect backoff bounds, seconds.
    reconnect_min_s: float = 1.0
    reconnect_max_s: float = 20.0


@dataclass(frozen=True, slots=True)
class Routing:
    """Knobs for the path planner."""

    #: "auto"  -- centre-line routes first, evacuate blockers when none is clear
    #: "route" -- never evacuate; fail if no clear centre-line route exists
    #: "evacuate" -- always clear the straight corridor and move blockers aside
    strategy: str = "auto"
    #: Prefer the off-board ring over real squares when parking a blocker.
    #: Off: the ring is at the outer end of the travel, close to the frame,
    #: and a piece only moved aside for a moment does not need to go there.
    #: An empty square is just as good and keeps the head over the board.
    #: Captures still go to the ring -- that is where the graveyard is.
    prefer_margin_parking: bool = False
    #: Let ordinary moves detour through the off-board ring. Off by default: it
    #: finds clear routes right around the board, but they are long, slow and
    #: run through where captured pieces sit. With it off, a blocked knight
    #: moves the piece in its way aside instead.
    use_margin_for_routing: bool = False
    #: Give up rather than relocate more than this many pieces for one move.
    max_evacuations: int = 3
    #: Cost added per 90-degree turn, in millimetres, so straight wins ties.
    turn_penalty_mm: float = 25.0
    #: Cost of routing through an occupied cell. Large, so a clear route always
    #: wins, but finite, so the search can still report what is in the way.
    blocker_penalty_mm: float = 10_000.0


@dataclass(frozen=True, slots=True)
class EngineConfig:
    """The opponent that plays the side you are not playing."""

    #: 1 (random-ish) .. 5 (slowest, strongest). Search depth is derived.
    level: int = 3
    #: Hard cap on thinking time, seconds.
    max_seconds: float = 5.0


@dataclass(frozen=True, slots=True)
class Config:
    geometry: Geometry = field(default_factory=Geometry)
    motion: Motion = field(default_factory=Motion)
    board: BoardConnection = field(default_factory=BoardConnection)
    routing: Routing = field(default_factory=Routing)
    engine: EngineConfig = field(default_factory=EngineConfig)
    #: Where the HTTP/WebSocket API listens.
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    #: Use the built-in virtual board instead of a real TCP connection.
    simulate: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Config:
        sections = {
            "geometry": Geometry,
            "motion": Motion,
            "board": BoardConnection,
            "routing": Routing,
            "engine": EngineConfig,
        }
        kwargs: dict[str, Any] = {}
        for key, value in data.items():
            if key in sections:
                if not isinstance(value, dict):
                    raise ValueError(f"config section {key!r} must be an object")
                known = {f for f in sections[key].__dataclass_fields__}
                unknown = set(value) - known
                if unknown:
                    raise ValueError(f"unknown {key} keys: {sorted(unknown)}")
                kwargs[key] = sections[key](**value)
            elif key in cls.__dataclass_fields__:
                kwargs[key] = value
            else:
                raise ValueError(f"unknown config key: {key!r}")
        return cls(**kwargs)

    @classmethod
    def load(cls, path: str | os.PathLike[str] | None = None) -> Config:
        """Load config.json if present, then apply CHESSBOARD_* overrides."""
        cfg = cls()
        candidate = Path(path) if path else Path(
            os.environ.get("CHESSBOARD_CONFIG", "config.json")
        )
        if candidate.is_file():
            cfg = cls.from_dict(json.loads(candidate.read_text()))

        host = os.environ.get("CHESSBOARD_HOST")
        port = os.environ.get("CHESSBOARD_PORT")
        if host or port:
            cfg = replace(
                cfg,
                board=replace(
                    cfg.board,
                    host=host or cfg.board.host,
                    port=int(port) if port else cfg.board.port,
                ),
            )
        sim = os.environ.get("CHESSBOARD_SIMULATE")
        if sim is not None:
            cfg = replace(cfg, simulate=sim.strip().lower() not in {"0", "false", "no"})
        api_port = os.environ.get("CHESSBOARD_API_PORT")
        if api_port:
            cfg = replace(cfg, api_port=int(api_port))
        return cfg
