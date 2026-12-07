"""HTTP + WebSocket API for the dashboard.

A thin shell over :class:`~chessboard.session.GameSession`. Every endpoint
either reads a snapshot or asks the session to do something; the session owns
all the state and all the rules about when the game may advance.

The WebSocket at ``/ws`` pushes the same events the session publishes
internally -- state, plan, progress, device, log, prompt -- so the dashboard
never has to poll.

Run it with::

    python -m chessboard.server --simulate
    python -m chessboard.server --host 192.168.1.50      # a real board
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import dataclasses
import json
import math
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Literal

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from chessboard import protocol
from chessboard.config import Config, Geometry
from chess_tracker.types import Color
from chessboard.geometry import BoardMap, Cell, describe as describe_geometry
from chessboard.link import BoardError, BoardLink
from chessboard.planner import Planner
from chessboard.session import GameSession, MoveRejected
from chessboard.simulator import VirtualBoard
from chessboard.transport import LoopbackTransport, TcpTransport, Transport


# ------------------------------------------------------------ request bodies


def _methods_for(app: FastAPI, path: str) -> set[str]:
    """Methods the API does accept at ``path``, for a useful 405."""
    out: set[str] = set()
    for route in app.routes:
        if getattr(route, "path", None) == path:
            out |= set(getattr(route, "methods", None) or ())
    return out


class NewGameBody(BaseModel):
    white: str = Field(default="human", pattern="^(human|engine)$")
    black: str = Field(default="engine", pattern="^(human|engine)$")
    level: int | None = Field(default=None, ge=1, le=5)
    fen: str | None = None


class MoveBody(BaseModel):
    move: str = Field(min_length=2, max_length=10)


class ConnectBody(BaseModel):
    host: str | None = None
    port: int | None = Field(default=None, ge=1, le=65535)
    simulate: bool | None = None
    #: Run the virtual board faster than real time, for testing.
    time_scale: float | None = Field(default=None, gt=0, le=1000)


class JogBody(BaseModel):
    dx: float = Field(ge=-500, le=500)
    dy: float = Field(ge=-500, le=500)
    speed: str = Field(default="travel", pattern="^(carry|travel)$")


class GotoBody(BaseModel):
    x: float
    y: float
    speed: str = Field(default="travel", pattern="^(carry|travel)$")


class MagnetBody(BaseModel):
    on: bool


class SquareBody(BaseModel):
    square: str = Field(min_length=2, max_length=2)
    speed: str = Field(default="travel", pattern="^(carry|travel)$")


class ConfirmBody(BaseModel):
    confirmed: bool = True


class DryRunBody(BaseModel):
    dry_run: bool


class ResyncBody(BaseModel):
    fen: str | None = None


class EngineBody(BaseModel):
    level: int = Field(ge=1, le=5)


class ManualBody(BaseModel):
    """Manual mode: which colour you move by hand, or null to turn it off."""

    hand_side: Literal["white", "black"] | None = None


class MovePieceBody(BaseModel):
    """Sandbox: pick a piece up here and put it down there."""

    from_square: str = Field(min_length=2, max_length=2, alias="from")
    to_square: str = Field(min_length=2, max_length=2, alias="to")

    model_config = {"populate_by_name": True}


class CalibrationBody(BaseModel):
    """The three numbers you can calibrate without reflashing the firmware.

    Anything absent is left alone, so the dashboard can send one field at a
    time. ``steps_per_mm`` is deliberately **not** here: the millimetre to
    step conversion happens on the ESP32, so changing the Pi's copy would
    move nothing and quietly disagree with the board.
    """

    a1_center_x_mm: float | None = Field(default=None, ge=0, le=1000)
    a1_center_y_mm: float | None = Field(default=None, ge=0, le=1000)
    square_mm: float | None = Field(default=None, gt=1, le=200)
    piece_diameter_mm: float | None = Field(default=None, gt=0, le=200)
    #: Write the result to config.json so it survives a restart.
    persist: bool = True


class CornersBody(BaseModel):
    """The measured centres of the four corner squares, in machine millimetres.

    You drive the head to each corner square's centre by eye and record where
    it is; four points pin down the origin, the pitch on each axis and how far
    the plate is rotated relative to the gantry.
    """

    a1: tuple[float, float]
    h1: tuple[float, float]
    a8: tuple[float, float]
    h8: tuple[float, float]
    #: Apply the fit. False just returns the arithmetic, so the UI can show
    #: what would happen before anything changes.
    apply: bool = True
    persist: bool = True


#: Files and ranks between the corner squares' centres: a1 to h1 is 7 squares.
CORNER_SPAN = 7


def fit_corners(a1, h1, a8, h8) -> dict[str, Any]:
    """Least-squares-ish fit of origin, pitch and rotation from four corners.

    The geometry model is axis-aligned with one pitch, so the two measured
    pitches are averaged and any disagreement is reported rather than modelled:
    an X pitch that differs from Y, or a non-zero rotation, is a mechanical
    problem on the plate or the belts, and quietly absorbing it into the
    numbers would hide it.
    """
    (ax, ay), (bx, by), (cx, cy), (dx, dy) = a1, h1, a8, h8

    # Two independent measurements of each pitch: the two opposite edges.
    pitch_x = ((bx - ax) + (dx - cx)) / (2 * CORNER_SPAN)
    pitch_y = ((cy - ay) + (dy - by)) / (2 * CORNER_SPAN)

    # How far the board's own axes lean away from the gantry's.
    rise = ((by - ay) + (dy - cy)) / 2      # along a1 -> h1, should be 0
    run = ((cx - ax) + (dx - bx)) / 2       # along a1 -> a8, should be 0
    span_x = ((bx - ax) + (dx - cx)) / 2
    span_y = ((cy - ay) + (dy - by)) / 2
    rot_x = math.degrees(math.atan2(rise, span_x)) if span_x else 0.0
    rot_y = math.degrees(math.atan2(run, span_y)) if span_y else 0.0

    pitch = (pitch_x + pitch_y) / 2
    # Each corner implies an a1 centre; average them so no corner dominates.
    origin_x = (ax + (bx - CORNER_SPAN * pitch) + cx
                + (dx - CORNER_SPAN * pitch)) / 4
    origin_y = (ay + by + (cy - CORNER_SPAN * pitch)
                + (dy - CORNER_SPAN * pitch)) / 4

    # How far each measured corner sits from where the fitted model puts it.
    residuals = {}
    for name, (mx, my), (fi, fj) in (
        ("a1", a1, (0, 0)), ("h1", h1, (CORNER_SPAN, 0)),
        ("a8", a8, (0, CORNER_SPAN)), ("h8", h8, (CORNER_SPAN, CORNER_SPAN)),
    ):
        ex = origin_x + fi * pitch
        ey = origin_y + fj * pitch
        residuals[name] = round(math.hypot(mx - ex, my - ey), 2)

    return {
        "a1_center_x_mm": round(origin_x, 2),
        "a1_center_y_mm": round(origin_y, 2),
        "square_mm": round(pitch, 3),
        "pitch_x_mm": round(pitch_x, 3),
        "pitch_y_mm": round(pitch_y, 3),
        "rotation_x_deg": round(rot_x, 3),
        "rotation_y_deg": round(rot_y, 3),
        "residuals_mm": residuals,
        "worst_residual_mm": round(max(residuals.values()), 2),
    }


# ------------------------------------------------------------------- the app


class Service:
    """Holds the one session and the one link for the lifetime of the server."""

    def __init__(self, config: Config,
                 config_path: str | os.PathLike[str] | None = None) -> None:
        self.cfg = config
        #: Where :meth:`persist_calibration` writes. Mirrors Config.load's own
        #: resolution order so the UI edits the same file the server read.
        self.config_path = Path(
            config_path or os.environ.get("CHESSBOARD_CONFIG", "config.json")
        )
        self.board: VirtualBoard | None = None
        self.time_scale = 1.0
        self.link = BoardLink(self._make_transport, config.board)
        self.session = GameSession(config, self.link)
        self.sockets: set[WebSocket] = set()
        self.session.subscribe(self._broadcast)

    def _make_transport(self) -> Transport:
        if self.cfg.simulate:
            self.board = VirtualBoard(
                self.cfg.geometry, self.cfg.motion, time_scale=self.time_scale
            )
            return LoopbackTransport(self.board)
        self.board = None
        return TcpTransport(
            self.cfg.board.host, self.cfg.board.port,
            timeout=self.cfg.board.connect_timeout_s,
        )

    def _broadcast(self, message: dict[str, Any]) -> None:
        if not self.sockets:
            return
        payload = json.dumps(message, default=str)
        for socket in list(self.sockets):
            asyncio.create_task(self._send(socket, payload))

    async def _send(self, socket: WebSocket, payload: str) -> None:
        try:
            await socket.send_text(payload)
        except Exception:
            self.sockets.discard(socket)

    # ----------------------------------------------------------- calibration

    def calibration_wire(self) -> dict[str, Any]:
        """Everything the calibration panel needs, including what it cannot edit."""
        geo = self.cfg.geometry
        return {
            "a1_center_x_mm": geo.a1_center_x_mm,
            "a1_center_y_mm": geo.a1_center_y_mm,
            "piece_diameter_mm": geo.piece_diameter_mm,
            "square_mm": geo.square_mm,
            "diagonal_clearance_mm": round(geo.clearance_mm(), 2),
            "h8_center_mm": [
                geo.a1_center_x_mm + 7 * geo.square_mm,
                geo.a1_center_y_mm + 7 * geo.square_mm,
            ],
            "unreachable_cells": describe_geometry(geo)["unreachable_cells"],
            # Read-only: these live in the firmware's config.h and only a
            # reflash can change them.
            "steps_per_mm": self.cfg.motion.steps_per_mm,
            "config_path": str(self.config_path),
            "config_exists": self.config_path.is_file(),
        }

    def nominal_square_mm(self) -> float:
        """The pitch the plate was cut at, for judging a measured pitch.

        The firmware compiles in the geometry from the laser-cutting files and
        reports it on connect, so prefer that; otherwise use the design
        default, which came from the same files.
        """
        info = self.session.device_wire().get("info") or {}
        reported = info.get("square_mm")
        if isinstance(reported, (int, float)) and reported > 0:
            return float(reported)
        field = Geometry.__dataclass_fields__["square_mm"]
        return float(field.default)

    def apply_calibration(self, **changes: float) -> None:
        """Swap in new geometry and rebuild everything derived from it.

        The planner caches a :class:`BoardMap` and the graveyard slots, so it
        has to be rebuilt or the dashboard would show new numbers while moves
        were still planned against the old ones.
        """
        geo = dataclasses.replace(self.cfg.geometry, **changes)
        self.cfg = dataclasses.replace(self.cfg, geometry=geo)
        self.session.cfg = self.cfg
        self.session.planner = Planner(self.cfg)

    def persist_calibration(self) -> Path:
        """Merge the calibrated numbers into config.json, leaving the rest alone.

        Writes through a temporary file so an interrupted write cannot leave a
        half-written config behind, and validates the merged document before
        replacing anything.
        """
        path = self.config_path
        data: dict[str, Any] = {}
        if path.is_file():
            loaded = json.loads(path.read_text())
            if not isinstance(loaded, dict):
                raise ValueError(f"{path} does not contain a JSON object")
            data = loaded
        section = data.setdefault("geometry", {})
        if not isinstance(section, dict):
            raise ValueError(f"{path}: 'geometry' must be an object")
        geo = self.cfg.geometry
        section["a1_center_x_mm"] = geo.a1_center_x_mm
        section["a1_center_y_mm"] = geo.a1_center_y_mm
        section["square_mm"] = geo.square_mm
        section["piece_diameter_mm"] = geo.piece_diameter_mm
        # Refuse to write anything the server could not load again.
        Config.from_dict(data)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n")
        tmp.replace(path)
        return path

    def snapshot(self) -> dict[str, Any]:
        return {
            "game": self.session.state_wire(),
            "device": self.session.device_wire(),
            "geometry": describe_geometry(self.cfg.geometry),
            "motion": {
                "steps_per_mm": self.cfg.motion.steps_per_mm,
                "carry_steps_per_s": self.cfg.motion.carry_steps_per_s,
                "travel_steps_per_s": self.cfg.motion.travel_steps_per_s,
                "travel_multiplier": self.cfg.motion.travel_multiplier,
                "carry_mm_per_s": round(self.cfg.motion.carry_mm_per_s, 2),
                "travel_mm_per_s": round(self.cfg.motion.travel_mm_per_s, 2),
            },
            "routing": dataclasses.asdict(self.cfg.routing),
            "calibration": self.calibration_wire(),
            "connection": {
                "host": self.cfg.board.host,
                "port": self.cfg.board.port,
                "simulate": self.cfg.simulate,
                "time_scale": self.time_scale,
            },
            "logs": [entry.to_wire() for entry in self.session.logs[-120:]],
        }


def create_app(config: Config | None = None,
               config_path: str | os.PathLike[str] | None = None) -> FastAPI:
    cfg = config or Config.load(config_path)
    service = Service(cfg, config_path)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # Try to reach the board at startup, but a server that cannot find it
        # must still come up: the dashboard is how you fix the address.
        with contextlib.suppress(BoardError, Exception):
            await service.link.start()
        try:
            yield
        finally:
            await service.link.stop()

    app = FastAPI(title="Smart Chessboard", version="1.0.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.service = service

    def wrap(call):
        """Turn session refusals into clean 409s with a machine-readable code."""
        try:
            return call()
        except MoveRejected as exc:
            raise HTTPException(
                status_code=409,
                detail={"code": exc.code, "message": exc.reason, **exc.detail},
            ) from exc
        except BoardError as exc:
            raise HTTPException(
                status_code=503,
                detail={"code": exc.code, "message": exc.message},
            ) from exc

    async def awrap(coro):
        try:
            return await coro
        except MoveRejected as exc:
            raise HTTPException(
                status_code=409,
                detail={"code": exc.code, "message": exc.reason, **exc.detail},
            ) from exc
        except BoardError as exc:
            raise HTTPException(
                status_code=503,
                detail={"code": exc.code, "message": exc.message},
            ) from exc

    # ------------------------------------------------------------ meta

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "ok": True,
            "protocol": protocol.PROTOCOL_VERSION,
            "connected": service.link.connected,
            "simulated": service.cfg.simulate,
        }

    @app.get("/api/state")
    async def state() -> dict[str, Any]:
        return service.snapshot()

    @app.get("/api/config")
    async def get_config() -> dict[str, Any]:
        return service.cfg.to_dict()

    # ------------------------------------------------------- calibration

    @app.get("/api/calibration")
    async def get_calibration() -> dict[str, Any]:
        return service.calibration_wire()

    @app.post("/api/calibration")
    async def set_calibration(body: CalibrationBody) -> dict[str, Any]:
        if service.session.busy:
            raise HTTPException(409, detail={
                "code": "busy",
                "message": "a move is running; calibrating now would move the "
                           "goalposts mid-plan",
            })
        changes = {
            key: value
            for key, value in (
                ("a1_center_x_mm", body.a1_center_x_mm),
                ("a1_center_y_mm", body.a1_center_y_mm),
                ("square_mm", body.square_mm),
                ("piece_diameter_mm", body.piece_diameter_mm),
            )
            if value is not None
        }
        if not changes:
            raise HTTPException(422, detail={
                "code": "nothing_to_do",
                "message": "send at least one of a1_center_x_mm, "
                           "a1_center_y_mm or piece_diameter_mm",
            })
        before = service.calibration_wire()
        service.apply_calibration(**changes)

        saved_to: str | None = None
        if body.persist:
            try:
                saved_to = str(service.persist_calibration())
            except (OSError, ValueError) as exc:
                # The live numbers are already applied and still correct; only
                # the write failed, so say so rather than rolling back.
                service.session.log(
                    "error", "session",
                    f"calibration applied but not saved: {exc}",
                )
                raise HTTPException(500, detail={
                    "code": "not_saved",
                    "message": f"calibration applied but config.json could not "
                               f"be written: {exc}",
                }) from exc

        now = service.calibration_wire()
        changed = ", ".join(
            f"{key} {before[key]} -> {now[key]}" for key in changes
        )
        service.session.log("info", "session", f"calibration: {changed}")
        if now["diagonal_clearance_mm"] <= 0:
            service.session.log(
                "warning", "session",
                f"diagonal clearance is now {now['diagonal_clearance_mm']} mm: "
                "a carried piece will foul its neighbours",
            )
        service._broadcast({"type": "snapshot", **service.snapshot()})
        return {"calibration": now, "saved_to": saved_to,
                "geometry": describe_geometry(service.cfg.geometry)}

    @app.post("/api/calibration/corners")
    async def calibrate_corners(body: CornersBody) -> dict[str, Any]:
        if service.session.busy:
            raise HTTPException(409, detail={
                "code": "busy", "message": "a move is running"})

        fit = fit_corners(body.a1, body.h1, body.a8, body.h8)

        # Catch corners captured in the wrong order before writing nonsense.
        for axis, value in (("X", fit["pitch_x_mm"]), ("Y", fit["pitch_y_mm"])):
            if value <= 0:
                raise HTTPException(422, detail={
                    "code": "corners_reversed",
                    "message": f"the {axis} pitch came out as {value} mm. h1 "
                               f"must be to the +X side of a1 and a8 to the "
                               f"+Y side; it looks like two corners were "
                               f"captured the wrong way round.",
                })
            if not 5.0 <= value <= 200.0:
                raise HTTPException(422, detail={
                    "code": "implausible_pitch",
                    "message": f"the {axis} pitch came out as {value} mm, "
                               f"which is not a chessboard. Check that each "
                               f"corner was captured over the right square.",
                })

        # Compare against the pitch the plate was CUT at, not the pitch
        # currently configured -- after one calibration that is itself a
        # measurement, and measuring a measurement says nothing. The board
        # reports its compiled-in square_mm; fall back to the design default.
        nominal = service.nominal_square_mm()
        warnings: list[str] = []
        if abs(fit["pitch_x_mm"] - fit["pitch_y_mm"]) > 0.2:
            warnings.append(
                f"the X and Y pitches disagree ({fit['pitch_x_mm']} vs "
                f"{fit['pitch_y_mm']} mm). One pitch is stored, so the average "
                f"is used; a real difference means the belts or the plate, not "
                f"a number."
            )
        if max(abs(fit["rotation_x_deg"]), abs(fit["rotation_y_deg"])) > 0.3:
            warnings.append(
                f"the plate is rotated about {fit['rotation_x_deg']}deg "
                f"relative to the gantry. That cannot be corrected here: "
                f"square it up on the frame, or pieces near the far corners "
                f"will be off even when the fit is good."
            )
        if abs(fit["square_mm"] - nominal) > 0.1:
            off = (fit["square_mm"] / nominal - 1) * 100 if nominal else 0
            warnings.append(
                f"the measured pitch is {fit['square_mm']} mm against a "
                f"{nominal} mm plate ({off:+.1f}%). The plate is what it is, "
                f"so this is the gantry's scale: check steps/mm in the "
                f"firmware's config.h."
            )
        if fit["worst_residual_mm"] > 1.5:
            warnings.append(
                f"the four corners do not sit on one grid: the worst is "
                f"{fit['worst_residual_mm']} mm from the fit. Re-capture "
                f"them; one was probably not over its centre."
            )

        applied = False
        saved_to: str | None = None
        if body.apply:
            service.apply_calibration(
                a1_center_x_mm=fit["a1_center_x_mm"],
                a1_center_y_mm=fit["a1_center_y_mm"],
                square_mm=fit["square_mm"],
            )
            applied = True
            if body.persist:
                try:
                    saved_to = str(service.persist_calibration())
                except (OSError, ValueError) as exc:
                    raise HTTPException(500, detail={
                        "code": "not_saved",
                        "message": f"calibration applied but config.json could "
                                   f"not be written: {exc}",
                    }) from exc
            service.session.log(
                "success", "session",
                f"calibrated from four corners: a1 at "
                f"({fit['a1_center_x_mm']}, {fit['a1_center_y_mm']}) mm, "
                f"pitch {fit['square_mm']} mm",
            )
            for text in warnings:
                service.session.log("warning", "session", text)
            service._broadcast({"type": "snapshot", **service.snapshot()})

        return {
            "fit": fit,
            "warnings": warnings,
            "applied": applied,
            "saved_to": saved_to,
            "calibration": service.calibration_wire(),
        }

    # ------------------------------------------------------ the connection

    @app.post("/api/board/connect")
    async def connect(body: ConnectBody) -> dict[str, Any]:
        if service.session.busy:
            raise HTTPException(409, detail={
                "code": "busy", "message": "a move is running"})
        if body.simulate is not None:
            service.cfg = dataclasses.replace(service.cfg, simulate=body.simulate)
        if body.host or body.port:
            service.cfg = dataclasses.replace(
                service.cfg,
                board=dataclasses.replace(
                    service.cfg.board,
                    host=body.host or service.cfg.board.host,
                    port=body.port or service.cfg.board.port,
                ),
            )
        if body.time_scale is not None:
            service.time_scale = body.time_scale
        service.link.settings = service.cfg.board
        await service.link.stop()
        try:
            await service.link.start()
        except BoardError as exc:
            raise HTTPException(503, detail={
                "code": exc.code, "message": exc.message}) from exc
        service.session.log(
            "success", "session",
            "connected to "
            + ("the virtual board" if service.cfg.simulate
               else f"{service.cfg.board.host}:{service.cfg.board.port}"),
        )
        return service.snapshot()

    @app.post("/api/board/disconnect")
    async def disconnect() -> dict[str, Any]:
        await service.link.stop()
        service.session.log("info", "session", "disconnected")
        return service.snapshot()

    @app.post("/api/board/home")
    async def home() -> dict[str, Any]:
        result = await awrap(service.link.home())
        service.session.log(
            "success" if result.ok else "error", "board",
            f"homing {'done' if result.ok else result.summary}",
        )
        return {"result": result.to_wire(), "device": service.session.device_wire()}

    @app.post("/api/board/release")
    async def release() -> dict[str, Any]:
        await awrap(service.link.release())
        service.session.log("info", "board",
                            "motors released: the head can be pushed by hand")
        return {"device": service.session.device_wire()}

    @app.post("/api/board/set-origin")
    async def set_origin() -> dict[str, Any]:
        await awrap(service.link.set_origin())
        service.session.log("info", "board", "origin set to the current position")
        return {"device": service.session.device_wire()}

    @app.post("/api/board/jog")
    async def jog(body: JogBody) -> dict[str, Any]:
        result = await awrap(service.link.jog(body.dx, body.dy, body.speed))
        return {"result": result.to_wire(), "device": service.session.device_wire()}

    @app.post("/api/board/goto")
    async def goto(body: GotoBody) -> dict[str, Any]:
        result = await awrap(service.link.goto(body.x, body.y, body.speed))
        return {"result": result.to_wire(), "device": service.session.device_wire()}

    @app.post("/api/board/goto-square")
    async def goto_square(body: SquareBody) -> dict[str, Any]:
        try:
            cell = Cell.from_square_name(body.square)
        except ValueError as exc:
            raise HTTPException(422, detail={
                "code": "bad_square", "message": str(exc)}) from exc
        x, y = BoardMap(service.cfg.geometry).center(cell)
        result = await awrap(service.link.goto(x, y, body.speed))
        return {"result": result.to_wire(), "device": service.session.device_wire()}

    @app.post("/api/board/magnet")
    async def magnet(body: MagnetBody) -> dict[str, Any]:
        await awrap(service.link.set_magnet(body.on))
        return {"device": service.session.device_wire()}

    @app.post("/api/board/abort")
    async def abort() -> dict[str, Any]:
        await awrap(service.link.abort())
        service.session.log("warning", "board", "abort sent")
        return {"device": service.session.device_wire()}

    @app.post("/api/board/fault")
    async def inject_fault(after: int = 1) -> dict[str, Any]:
        """Make the virtual board fail the next plan, to exercise recovery."""
        if service.board is None:
            raise HTTPException(409, detail={
                "code": "not_simulated",
                "message": "faults can only be injected into the virtual board",
            })
        service.board.fail_after = max(0, after)
        service.session.log("warning", "session",
                            f"virtual board will fail after segment {after}")
        return {"fail_after": service.board.fail_after}

    # -------------------------------------------------------------- the game

    @app.post("/api/game/new")
    async def new_game(body: NewGameBody) -> dict[str, Any]:
        wrap(lambda: service.session.reset(
            white=body.white, black=body.black, level=body.level, fen=body.fen,
        ))
        return service.snapshot()

    @app.post("/api/game/move")
    async def move(body: MoveBody) -> dict[str, Any]:
        record = await awrap(service.session.play(body.move))
        return {"move": record.to_wire(), "game": service.session.state_wire()}

    @app.post("/api/game/move-piece")
    async def move_piece(body: MovePieceBody) -> dict[str, Any]:
        record = await awrap(
            service.session.move_piece(body.from_square, body.to_square)
        )
        return {"move": record.to_wire(), "game": service.session.state_wire()}

    @app.post("/api/game/manual")
    async def manual(body: ManualBody) -> dict[str, Any]:
        session = service.session
        if session.busy:
            raise HTTPException(409, detail={
                "code": "busy",
                "message": "a move is running; wait for it to finish",
            })
        session.hand_side = (
            None if body.hand_side is None
            else (Color.WHITE if body.hand_side == "white" else Color.BLACK)
        )
        if session.hand_side is None:
            session.log("info", "game",
                        "manual mode off: the gantry moves both sides")
        else:
            session.log("warning", "game",
                        f"manual mode: you move {body.hand_side} by hand. The "
                        "gantry will not touch those pieces or pass under them.")
        service.session._publish("state", state=session.state_wire())
        return {"game": session.state_wire()}

    @app.post("/api/board/park")
    async def park() -> dict[str, Any]:
        cell = await awrap(service.session.park_head())
        return {"parked_on": cell.label() if cell else None,
                "device": service.session.device_wire()}

    @app.post("/api/game/preview")
    async def preview(body: MoveBody) -> dict[str, Any]:
        return wrap(lambda: service.session.preview(body.move))

    @app.post("/api/game/engine-move")
    async def engine_move() -> dict[str, Any]:
        record = await awrap(service.session.play_engine_move())
        return {"move": record.to_wire(), "game": service.session.state_wire()}

    @app.post("/api/game/autoplay")
    async def autoplay() -> dict[str, Any]:
        service.session.start_autoplay()
        return {"started": True, "game": service.session.state_wire()}

    @app.post("/api/game/engine")
    async def set_level(body: EngineBody) -> dict[str, Any]:
        service.session.engine.cfg = dataclasses.replace(
            service.session.engine.cfg, level=body.level
        )
        service.session.log("info", "engine", f"level set to {body.level}")
        return {"engine": service.session.engine.describe()}

    @app.post("/api/game/undo")
    async def undo() -> dict[str, Any]:
        result = await awrap(service.session.undo())
        return {**result, "game": service.session.state_wire()}

    @app.post("/api/game/resync")
    async def resync(body: ResyncBody) -> dict[str, Any]:
        result = wrap(lambda: service.session.resync(body.fen))
        return {**result, "game": service.session.state_wire()}

    @app.post("/api/game/confirm")
    async def confirm(body: ConfirmBody) -> dict[str, Any]:
        wrap(lambda: service.session.confirm_prompt(body.confirmed))
        return {"confirmed": body.confirmed}

    @app.post("/api/game/dry-run")
    async def dry_run(body: DryRunBody) -> dict[str, Any]:
        service.session.dry_run = body.dry_run
        service.session.log(
            "warning" if body.dry_run else "info", "session",
            "dry run on: plans are built but the gantry is not driven"
            if body.dry_run else "dry run off",
        )
        return {"dry_run": service.session.dry_run}

    @app.get("/api/game/pgn", response_class=PlainTextResponse)
    async def pgn() -> str:
        return service.session.pgn()

    # ------------------------------------------------------------- websocket

    @app.websocket("/ws")
    async def websocket(socket: WebSocket) -> None:
        await socket.accept()
        service.sockets.add(socket)
        try:
            await socket.send_text(json.dumps(
                {"type": "snapshot", **service.snapshot()}, default=str
            ))
            while True:
                # The client does not need to send anything; this keeps the
                # connection open and notices when it goes away.
                await socket.receive_text()
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            service.sockets.discard(socket)

    # ------------------------------------------------------- static frontend

    dist = Path(__file__).resolve().parents[2] / "dashboard" / "dist"
    if dist.is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False, response_model=None)
        async def spa(path: str) -> FileResponse:
            # Serve a built asset if it exists, otherwise index.html so the
            # client-side router handles the route.
            #
            # Anything under /api belongs to the API, so a miss there is a
            # genuine 404 and has to say so in JSON. Falling through to the
            # HTML shell turned every mistyped endpoint and every wrong method
            # into a 200 whose body was a web page, which a client parsing
            # JSON cannot tell from success.
            if path == "api" or path.startswith("api/"):
                allowed = _methods_for(app, "/" + path) - {"GET", "HEAD"}
                if allowed:
                    raise HTTPException(
                        status_code=405,
                        detail=f"use {', '.join(sorted(allowed))} for this endpoint",
                        headers={"Allow": ", ".join(sorted(allowed | {"OPTIONS"}))},
                    )
                raise HTTPException(status_code=404, detail="no such endpoint")
            candidate = (dist / path).resolve()
            if path and candidate.is_file() and candidate.is_relative_to(dist):
                return FileResponse(candidate)
            return FileResponse(dist / "index.html")

    return app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Smart chessboard API server")
    parser.add_argument("--host", help="board address (implies a real board)")
    parser.add_argument("--port", type=int, help="board port")
    parser.add_argument("--simulate", action="store_true",
                        help="use the built-in virtual board")
    parser.add_argument("--time-scale", type=float, default=1.0,
                        help="run the virtual board faster than real time")
    parser.add_argument("--api-host", default=None)
    parser.add_argument("--api-port", type=int, default=None)
    parser.add_argument("--config", default=None)
    args = parser.parse_args(argv)

    cfg = Config.load(args.config)
    if args.host or args.port:
        cfg = dataclasses.replace(
            cfg,
            simulate=False,
            board=dataclasses.replace(
                cfg.board,
                host=args.host or cfg.board.host,
                port=args.port or cfg.board.port,
            ),
        )
    if args.simulate:
        cfg = dataclasses.replace(cfg, simulate=True)
    if args.api_host:
        cfg = dataclasses.replace(cfg, api_host=args.api_host)
    if args.api_port:
        cfg = dataclasses.replace(cfg, api_port=args.api_port)

    try:
        import uvicorn
    except ImportError:
        print("uvicorn is not installed. Run: pip install -e '.[server]'")
        return 1

    app = create_app(cfg, args.config)
    app.state.service.time_scale = args.time_scale
    target = ("the virtual board" if cfg.simulate
              else f"{cfg.board.host}:{cfg.board.port}")
    print(f"Smart chessboard API on http://{cfg.api_host}:{cfg.api_port}  "
          f"(board: {target})")
    uvicorn.run(app, host=cfg.api_host, port=cfg.api_port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
