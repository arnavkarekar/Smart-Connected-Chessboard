"""A virtual chessboard that speaks the real protocol.

The point of this module is that nothing above it can tell the difference. It
accepts the same commands, enforces the same limits (travel envelope, homing,
the magnet-on speed clamp), moves a simulated head in real time at the
configured millimetres per second, and emits the same progress and ``done``
events. The dashboard animates against it exactly as it would against the
ESP32-S3.

Run it as a TCP server to exercise the real network path::

    python -m chessboard.simulator --port 3232

or let :class:`~chessboard.transport.LoopbackTransport` drive it in-process,
which is what the API server does when ``simulate`` is on.
"""

from __future__ import annotations

import argparse
import asyncio
import math
import time
from typing import Any, Callable

from chessboard import protocol
from chessboard.config import Config, Geometry, Motion
from chessboard.planner import Segment

FIRMWARE_ID = "virtual-1.0.0"
Listener = Callable[[dict[str, Any]], None]


class VirtualBoard:
    """A software stand-in for the ESP32-S3 firmware."""

    def __init__(
        self,
        geometry: Geometry | None = None,
        motion: Motion | None = None,
        *,
        time_scale: float = 1.0,
        start_homed: bool = True,
        fail_after: int | None = None,
        fail_code: str = protocol.E_LIMIT,
    ) -> None:
        self.geo = geometry or Geometry()
        self.motion = motion or Motion()
        #: >1 runs faster than real time; useful in tests.
        self.time_scale = max(time_scale, 1e-6)
        #: Fail the next plan at this segment index, for testing the Pi's
        #: "the board said it did not work" path.
        self.fail_after = fail_after
        self.fail_code = fail_code

        self.x = 0.0
        self.y = 0.0
        self.magnet = False
        self.homed = start_homed
        self.state = "idle"
        self.code: str | None = None
        self.message: str | None = None
        self.speed = "travel"
        self.uid: str | None = None
        self.label: str | None = None
        self.seg = 0
        self.nseg = 0

        self._listeners: list[Listener] = []
        self._task: asyncio.Task[None] | None = None
        self._heartbeat: asyncio.Task[None] | None = None
        self._abort = asyncio.Event()
        self._t0 = time.monotonic()
        self._running = False

    # ----------------------------------------------------------- plumbing

    def attach(self, listener: Listener) -> None:
        self._listeners.append(listener)

    def detach(self, listener: Listener) -> None:
        if listener in self._listeners:
            self._listeners.remove(listener)

    def _emit(self, message: dict[str, Any]) -> None:
        for listener in list(self._listeners):
            listener(message)

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._t0 = time.monotonic()
        self._emit(protocol.event(
            "hello", fw=FIRMWARE_ID, proto=protocol.PROTOCOL_VERSION,
            state=self.snapshot().to_wire(),
        ))
        self._heartbeat = asyncio.create_task(self._beat())

    async def stop(self) -> None:
        self._running = False
        for task in (self._task, self._heartbeat):
            if task is not None and not task.done():
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
        self._task = self._heartbeat = None

    async def _beat(self) -> None:
        try:
            while self._running:
                await asyncio.sleep(1.0)
                self._emit(protocol.event("state", **self.snapshot().to_wire()))
        except asyncio.CancelledError:
            return

    # -------------------------------------------------------------- state

    def snapshot(self) -> protocol.BoardState:
        return protocol.BoardState(
            x=self.x, y=self.y, magnet=self.magnet, homed=self.homed,
            state=self.state, uid=self.uid, label=self.label,
            seg=self.seg, nseg=self.nseg, speed=self.speed,
            code=self.code, message=self.message, firmware=FIRMWARE_ID,
            uptime_ms=int((time.monotonic() - self._t0) * 1000),
        )

    def _push_state(self) -> None:
        self._emit(protocol.event("state", **self.snapshot().to_wire()))

    def _log(self, level: str, text: str) -> None:
        self._emit(protocol.event("log", level=level, msg=text))

    # ----------------------------------------------------------- commands

    async def handle(self, message: dict[str, Any]) -> None:
        req_id = message.get("id")
        cmd = message.get("cmd")
        if not isinstance(req_id, int) or not isinstance(cmd, str):
            self._emit(protocol.err(req_id if isinstance(req_id, int) else 0,
                                    protocol.E_PROTO, "missing id or cmd"))
            return
        handler = getattr(self, f"_cmd_{cmd}", None)
        if handler is None:
            self._emit(protocol.err(req_id, protocol.E_PROTO,
                                    f"unknown command {cmd!r}"))
            return
        try:
            await handler(req_id, message)
        except _Refused as refusal:
            self._emit(protocol.err(req_id, refusal.code, refusal.message))

    async def _cmd_hello(self, req_id: int, msg: dict[str, Any]) -> None:
        if msg.get("proto") != protocol.PROTOCOL_VERSION:
            raise _Refused(protocol.E_PROTO,
                           f"this board speaks protocol {protocol.PROTOCOL_VERSION}")
        self._emit(protocol.ok(req_id, {
            "fw": FIRMWARE_ID,
            "proto": protocol.PROTOCOL_VERSION,
            "simulated": True,
            "max_segments": protocol.MAX_SEGMENTS,
            "envelope": {
                "x": [self.geo.x_min_mm, self.geo.x_max_mm],
                "y": [self.geo.y_min_mm, self.geo.y_max_mm],
            },
            "state": self.snapshot().to_wire(),
        }))

    async def _cmd_status(self, req_id: int, msg: dict[str, Any]) -> None:
        self._emit(protocol.ok(req_id, self.snapshot().to_wire()))

    async def _cmd_release(self, req_id: int, msg: dict[str, Any]) -> None:
        self._require_idle()
        self._log("info", "motors released: the head can be pushed by hand")
        self._emit(protocol.ok(req_id, self.snapshot().to_wire()))

    async def _cmd_set_origin(self, req_id: int, msg: dict[str, Any]) -> None:
        self._require_idle()
        self.x = self.y = 0.0
        self.homed = True
        self.code = self.message = None
        self._log("info", "origin set to the current position")
        self._emit(protocol.ok(req_id, self.snapshot().to_wire()))
        self._push_state()

    async def _cmd_home(self, req_id: int, msg: dict[str, Any]) -> None:
        self._require_idle()
        self._emit(protocol.ok(req_id, {"started": True}))
        self._task = asyncio.create_task(self._run_home())

    async def _cmd_magnet(self, req_id: int, msg: dict[str, Any]) -> None:
        self._require_idle()
        self.magnet = bool(msg.get("on"))
        self._log("info", f"magnet {'on' if self.magnet else 'off'}")
        self._emit(protocol.ok(req_id, {"magnet": self.magnet}))
        self._push_state()

    async def _cmd_goto(self, req_id: int, msg: dict[str, Any]) -> None:
        self._require_idle()
        self._require_homed()
        x, y = float(msg.get("x", 0.0)), float(msg.get("y", 0.0))
        speed = self._clamp_speed(str(msg.get("s", "travel")))
        self._require_in_bounds(x, y)
        self._emit(protocol.ok(req_id, {"started": True}))
        self._task = asyncio.create_task(
            self._run_segments(
                [Segment("move", x, y, speed=speed)], uid=None, label="goto"
            )
        )

    async def _cmd_jog(self, req_id: int, msg: dict[str, Any]) -> None:
        self._require_idle()
        dx, dy = float(msg.get("dx", 0.0)), float(msg.get("dy", 0.0))
        speed = self._clamp_speed(str(msg.get("s", "travel")))
        x, y = self.x + dx, self.y + dy
        if self.homed:
            self._require_in_bounds(x, y)
        self._emit(protocol.ok(req_id, {"started": True}))
        self._task = asyncio.create_task(
            self._run_segments(
                [Segment("move", x, y, speed=speed)], uid=None, label="jog",
                check_bounds=self.homed,
            )
        )

    async def _cmd_abort(self, req_id: int, msg: dict[str, Any]) -> None:
        self._abort.set()
        self.magnet = False
        self._log("warning", "abort requested")
        self._emit(protocol.ok(req_id, {"aborting": True}))

    async def _cmd_config(self, req_id: int, msg: dict[str, Any]) -> None:
        self._require_idle()
        updates = msg.get("motion") or {}
        if not isinstance(updates, dict):
            raise _Refused(protocol.E_PROTO, "motion must be an object")
        applied: dict[str, Any] = {}
        for key, value in updates.items():
            if hasattr(self.motion, key) and isinstance(value, (int, float)):
                object.__setattr__(self.motion, key, float(value))
                applied[key] = float(value)
        self._emit(protocol.ok(req_id, {"applied": applied}))

    async def _cmd_plan(self, req_id: int, msg: dict[str, Any]) -> None:
        self._require_idle()
        self._require_homed()
        raw = msg.get("segs")
        if not isinstance(raw, list) or not raw:
            raise _Refused(protocol.E_PROTO, "segs must be a non-empty array")
        if len(raw) > protocol.MAX_SEGMENTS:
            raise _Refused(
                protocol.E_SEGS,
                f"{len(raw)} segments, the board holds {protocol.MAX_SEGMENTS}",
            )
        try:
            segments = [Segment.from_wire(s) for s in raw]
        except (ValueError, KeyError, TypeError) as exc:
            raise _Refused(protocol.E_PROTO, f"bad segment: {exc}") from exc

        for seg in segments:
            if seg.kind == "move":
                self._require_in_bounds(seg.x, seg.y)

        uid = str(msg.get("uid") or "")
        label = str(msg.get("label") or "plan")
        self._emit(protocol.ok(req_id, {"accepted": len(segments), "uid": uid}))
        self._task = asyncio.create_task(
            self._run_segments(segments, uid=uid, label=label)
        )

    # ------------------------------------------------------------- guards

    def _require_idle(self) -> None:
        if self.state in {"moving", "homing"}:
            raise _Refused(protocol.E_BUSY)

    def _require_homed(self) -> None:
        if not self.homed:
            raise _Refused(protocol.E_NOT_HOMED)

    def _require_in_bounds(self, x: float, y: float) -> None:
        g = self.geo
        if not (g.x_min_mm - 1e-6 <= x <= g.x_max_mm + 1e-6
                and g.y_min_mm - 1e-6 <= y <= g.y_max_mm + 1e-6):
            raise _Refused(
                protocol.E_BOUNDS,
                f"({x:.1f}, {y:.1f}) mm is outside "
                f"x {g.x_min_mm:g}..{g.x_max_mm:g}, y {g.y_min_mm:g}..{g.y_max_mm:g}",
            )

    def _clamp_speed(self, requested: str) -> str:
        """The magnet-on speed clamp, enforced here as it is in firmware.

        Carrying a piece at travel speed throws it off the board, so the board
        itself refuses to do it rather than trusting the Pi to tag every
        segment correctly.
        """
        if self.magnet and requested != "carry":
            self._log("warning", "magnet is on: forcing carry speed")
            return "carry"
        return "carry" if requested == "carry" else "travel"

    # ------------------------------------------------------------ movement

    def _rate_mm_s(self, speed: str) -> float:
        return (
            self.motion.carry_mm_per_s if speed == "carry"
            else self.motion.travel_mm_per_s
        )

    async def _glide(self, x: float, y: float, speed: str) -> bool:
        """Move to (x, y), reporting position as it goes. False if aborted."""
        rate = self._rate_mm_s(speed) * self.time_scale
        dist = math.dist((self.x, self.y), (x, y))
        if dist < 1e-6:
            return True
        self.speed = speed
        duration = dist / rate
        x0, y0 = self.x, self.y
        started = time.monotonic()
        tick = 1.0 / 20.0
        while True:
            if self._abort.is_set():
                return False
            elapsed = time.monotonic() - started
            fraction = min(elapsed / duration, 1.0) if duration > 0 else 1.0
            self.x = x0 + (x - x0) * fraction
            self.y = y0 + (y - y0) * fraction
            if fraction >= 1.0:
                self.x, self.y = x, y
                return True
            await asyncio.sleep(min(tick, max(duration - elapsed, 0.001)))

    async def _run_home(self) -> None:
        self._abort.clear()
        self.state = "homing"
        self.magnet = False
        self.uid = None
        self.label = "home"
        self.seg, self.nseg = 0, 1
        self._push_state()
        self._log("info", "homing")
        try:
            # Drive to the endstop corner, then back off to the origin.
            self.homed = False
            ok = await self._glide(self.geo.x_min_mm, self.geo.y_min_mm, "travel")
            if not ok:
                self.state = "idle"
                self.code, self.message = protocol.E_ABORT, "homing aborted"
                self._emit(protocol.event("done", uid=None, ok=False,
                                          code=protocol.E_ABORT, x=self.x, y=self.y))
                self._push_state()
                return
            self.x = self.y = 0.0
            self.homed = True
            self.state = "idle"
            self.seg = 1
            self.code = self.message = None
            self._log("success", "homed")
            self._emit(protocol.event("done", uid=None, ok=True, x=self.x, y=self.y,
                                      ms=0, label="home"))
            self._push_state()
        finally:
            self.label = None
            self.seg = self.nseg = 0

    async def _run_segments(
        self, segments: list[Segment], *, uid: str | None, label: str,
        check_bounds: bool = True,
    ) -> None:
        self._abort.clear()
        self.state = "moving"
        self.uid = uid
        self.label = label
        self.seg = 0
        self.nseg = len(segments)
        self.code = self.message = None
        self._push_state()
        started = time.monotonic()

        def finish(ok_flag: bool, code: str | None = None, msg: str | None = None) -> None:
            self.state = "error" if code == protocol.E_LIMIT else "idle"
            self.code, self.message = code, msg
            self._emit(protocol.event(
                "done", uid=uid, ok=ok_flag, code=code, msg=msg,
                label=label, seg=self.seg, n=self.nseg,
                x=round(self.x, 2), y=round(self.y, 2),
                ms=int((time.monotonic() - started) * 1000),
            ))
            self.uid = self.label = None
            self.seg = self.nseg = 0
            self._push_state()

        try:
            for index, seg in enumerate(segments, start=1):
                if self._abort.is_set():
                    self.magnet = False
                    finish(False, protocol.E_ABORT, "aborted by the Pi")
                    return
                if self.fail_after is not None and index > self.fail_after:
                    self.fail_after = None
                    self.magnet = False
                    finish(False, self.fail_code,
                           f"simulated fault at segment {index}")
                    return

                if seg.kind == "move":
                    speed = self._clamp_speed(seg.speed)
                    if check_bounds:
                        try:
                            self._require_in_bounds(seg.x, seg.y)
                        except _Refused as refusal:
                            self.magnet = False
                            finish(False, refusal.code, refusal.message)
                            return
                    if not await self._glide(seg.x, seg.y, speed):
                        self.magnet = False
                        finish(False, protocol.E_ABORT, "aborted mid-move")
                        return
                elif seg.kind == "grab":
                    self.magnet = True
                    self._log("info", f"magnet on at ({self.x:.0f}, {self.y:.0f})")
                    await asyncio.sleep(seg.ms / 1000.0 / self.time_scale)
                elif seg.kind == "release":
                    self.magnet = False
                    self._log("info", f"magnet off at ({self.x:.0f}, {self.y:.0f})")
                    await asyncio.sleep(seg.ms / 1000.0 / self.time_scale)
                    tx, ty = self.x + seg.rx, self.y + seg.ry
                    if check_bounds:
                        tx = min(max(tx, self.geo.x_min_mm), self.geo.x_max_mm)
                        ty = min(max(ty, self.geo.y_min_mm), self.geo.y_max_mm)
                    if not await self._glide(tx, ty, "travel"):
                        finish(False, protocol.E_ABORT, "aborted during retreat")
                        return
                elif seg.kind == "dwell":
                    await asyncio.sleep(seg.ms / 1000.0 / self.time_scale)

                self.seg = index
                self._emit(protocol.event(
                    "progress", uid=uid, i=index, n=self.nseg,
                    x=round(self.x, 2), y=round(self.y, 2),
                    magnet=self.magnet, speed=self.speed,
                ))

            if self.magnet:
                # A plan should always put the piece down. If it did not, the
                # board drops it rather than holding a piece indefinitely.
                self.magnet = False
                self._log("warning", "plan ended with the magnet on; released")
            finish(True)
        except asyncio.CancelledError:
            self.magnet = False
            finish(False, protocol.E_ABORT, "cancelled")
            raise
        except Exception as exc:  # pragma: no cover - defensive
            self.magnet = False
            finish(False, protocol.E_STATE, f"internal error: {exc}")


class _Refused(Exception):
    def __init__(self, code: str, message: str | None = None) -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message or protocol.ERROR_TEXT.get(code, code)


# --------------------------------------------------------------- TCP server


async def serve(
    host: str = "0.0.0.0",
    port: int = protocol.DEFAULT_PORT,
    *,
    config: Config | None = None,
    time_scale: float = 1.0,
) -> None:
    """Run the virtual board as a TCP server, one board per connection."""
    cfg = config or Config()

    async def on_client(reader: asyncio.StreamReader,
                        writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        print(f"[sim] {peer} connected")
        board = VirtualBoard(cfg.geometry, cfg.motion, time_scale=time_scale)
        outbox: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        board.attach(outbox.put_nowait)

        async def pump() -> None:
            while True:
                message = await outbox.get()
                writer.write(protocol.encode(message))
                await writer.drain()

        pump_task = asyncio.create_task(pump())
        await board.start()
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                try:
                    await board.handle(protocol.decode(line))
                except protocol.ProtocolError as exc:
                    writer.write(protocol.encode(
                        protocol.err(0, protocol.E_PROTO, str(exc))))
                    await writer.drain()
        except (ConnectionResetError, asyncio.IncompleteReadError):
            pass
        finally:
            pump_task.cancel()
            await board.stop()
            writer.close()
            print(f"[sim] {peer} disconnected")

    server = await asyncio.start_server(on_client, host, port)
    shown = ", ".join(str(s.getsockname()) for s in server.sockets or [])
    print(f"[sim] virtual chessboard listening on {shown}")
    async with server:
        await server.serve_forever()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=protocol.DEFAULT_PORT)
    parser.add_argument("--time-scale", type=float, default=1.0,
                        help="run faster than real time (10 = ten times)")
    args = parser.parse_args(argv)
    try:
        asyncio.run(serve(args.host, args.port, time_scale=args.time_scale))
    except KeyboardInterrupt:
        print("\n[sim] stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
