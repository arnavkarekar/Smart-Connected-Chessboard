"""The Pi's side of the conversation with the board.

:class:`BoardLink` owns the transport, matches replies to requests, keeps a
cached :class:`~chessboard.protocol.BoardState`, reconnects when the WiFi drops,
and -- the part the rest of the system cares about -- runs a plan and reports
whether the board actually completed it.

``run_plan`` is deliberately strict. It returns a :class:`PlanResult` with
``ok`` set only when the board sent ``done`` with ``ok: true`` for that exact
plan uid. A timeout, a disconnect mid-plan, an endstop trip or an abort all
come back as failures with a reason, because the caller has to decide whether
the physical position still matches the game it thinks is being played.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from chessboard import protocol
from chessboard.config import BoardConnection
from chessboard.planner import MovePlan, Segment
from chessboard.protocol import BoardState
from chessboard.transport import Transport, TransportError

EventHandler = Callable[[dict[str, Any]], Awaitable[None] | None]


class BoardError(RuntimeError):
    """The board refused a command or could not be reached."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(slots=True)
class PlanResult:
    """What came of asking the board to run a plan."""

    uid: str
    ok: bool
    code: str | None = None
    message: str | None = None
    #: Index of the last segment the board confirmed.
    segment: int = 0
    segment_count: int = 0
    duration_ms: int = 0
    x: float = 0.0
    y: float = 0.0

    @property
    def summary(self) -> str:
        if self.ok:
            return f"completed {self.segment_count} segments in {self.duration_ms} ms"
        where = (
            f" at segment {self.segment} of {self.segment_count}"
            if self.segment_count else ""
        )
        return f"{self.code or 'failed'}{where}: {self.message or 'no detail'}"

    def to_wire(self) -> dict[str, Any]:
        return {
            "uid": self.uid, "ok": self.ok, "code": self.code,
            "message": self.message, "segment": self.segment,
            "segment_count": self.segment_count,
            "duration_ms": self.duration_ms, "summary": self.summary,
        }


@dataclass(slots=True)
class _Pending:
    future: asyncio.Future[dict[str, Any]]
    cmd: str


class BoardLink:
    """A supervised connection to one chessboard."""

    def __init__(
        self,
        transport_factory: Callable[[], Transport],
        settings: BoardConnection | None = None,
    ) -> None:
        self._make_transport = transport_factory
        self.settings = settings or BoardConnection()
        self.state = BoardState()
        self.info: dict[str, Any] = {}
        self.last_error: str | None = None
        self.connected_at: float | None = None

        self._transport: Transport | None = None
        self._reader: asyncio.Task[None] | None = None
        self._supervisor: asyncio.Task[None] | None = None
        self._pending: dict[int, _Pending] = {}
        self._next_id = 1
        self._handlers: list[EventHandler] = []
        self._plan_waiters: dict[str, asyncio.Future[PlanResult]] = {}
        self._progress: dict[str, tuple[int, int]] = {}
        self._want_connected = False
        self._connect_lock = asyncio.Lock()

    # ------------------------------------------------------------- lifecycle

    @property
    def connected(self) -> bool:
        return self._transport is not None and self._transport.connected

    def on_event(self, handler: EventHandler) -> None:
        """Register a callback for every event and state change."""
        self._handlers.append(handler)

    async def start(self) -> None:
        """Connect, and keep reconnecting until :meth:`stop` is called."""
        self._want_connected = True
        if self._supervisor is None or self._supervisor.done():
            self._supervisor = asyncio.create_task(self._supervise())
        await self._wait_connected(self.settings.connect_timeout_s)

    async def stop(self) -> None:
        self._want_connected = False
        if self._supervisor is not None:
            self._supervisor.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._supervisor
            self._supervisor = None
        await self._teardown("disconnected by request")

    async def _wait_connected(self, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.connected and self.info:
                return
            if not self._want_connected:
                return
            await asyncio.sleep(0.05)
        if not self.connected:
            raise BoardError(
                "E_CONNECT",
                self.last_error or f"no answer from the board within {timeout:g}s",
            )

    async def _supervise(self) -> None:
        backoff = self.settings.reconnect_min_s
        while self._want_connected:
            try:
                await self._connect_once()
                backoff = self.settings.reconnect_min_s
                # _connect_once returns when the reader stops, i.e. the link
                # dropped. Fall through and retry.
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_error = str(exc)
                await self._emit_local("link", level="error", msg=str(exc))
            if not self._want_connected:
                return
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, self.settings.reconnect_max_s)

    async def _connect_once(self) -> None:
        async with self._connect_lock:
            transport = self._make_transport()
            await transport.connect()
            self._transport = transport
            self.connected_at = time.time()
            self.last_error = None
        await self._emit_local("link", level="success",
                               msg=f"connected over {transport.name}")

        self._reader = asyncio.create_task(self._read_loop(transport))
        try:
            reply = await self._request(protocol.hello, timeout=5.0)
            self.info = reply.get("r") or {}
            if isinstance(self.info.get("state"), dict):
                self.state = BoardState.from_wire(self.info["state"])
            await self._emit_local(
                "link", level="info",
                msg=f"board firmware {self.info.get('fw', 'unknown')}",
            )
        except Exception as exc:
            self.last_error = f"handshake failed: {exc}"
            await self._teardown(self.last_error)
            raise
        await self._reader

    async def _teardown(self, reason: str) -> None:
        transport, self._transport = self._transport, None
        if self._reader is not None and not self._reader.done():
            self._reader.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._reader
        self._reader = None
        if transport is not None:
            await transport.close()

        failure = BoardError("E_DISCONNECTED", reason)
        for pending in self._pending.values():
            if not pending.future.done():
                pending.future.set_exception(failure)
        self._pending.clear()
        for uid, waiter in self._plan_waiters.items():
            if not waiter.done():
                seg, nseg = self._progress.get(uid, (0, 0))
                waiter.set_result(PlanResult(
                    uid=uid, ok=False, code="E_DISCONNECTED",
                    message=reason, segment=seg, segment_count=nseg,
                ))
        self._plan_waiters.clear()
        self.state = BoardState(state="offline")
        await self._emit_local("link", level="warning", msg=reason)

    # -------------------------------------------------------------- reading

    async def _read_loop(self, transport: Transport) -> None:
        try:
            while True:
                message = await transport.receive()
                if message is None:
                    break
                await self._dispatch(message)
        except asyncio.CancelledError:
            raise
        except TransportError as exc:
            self.last_error = str(exc)
        finally:
            if self._transport is transport:
                await self._teardown(self.last_error or "the board closed the link")

    async def _dispatch(self, message: dict[str, Any]) -> None:
        if protocol.is_event(message):
            await self._on_event(message)
            return
        req_id = message.get("id")
        pending = self._pending.pop(req_id, None) if isinstance(req_id, int) else None
        if pending is None:
            # An error with id 0 is the board complaining about a line it could
            # not parse at all.
            await self._on_event(protocol.event("log", level="error",
                                                msg=str(message)))
            return
        if not pending.future.done():
            pending.future.set_result(message)

    async def _on_event(self, message: dict[str, Any]) -> None:
        name = message.get("ev")
        if name == "state":
            self.state = BoardState.from_wire(message)
        elif name == "hello":
            if isinstance(message.get("state"), dict):
                self.state = BoardState.from_wire(message["state"])
        elif name == "pos":
            # Position-only tick the firmware sends while a long move runs.
            self.state.x = float(message.get("x", self.state.x))
            self.state.y = float(message.get("y", self.state.y))
            if "magnet" in message:
                self.state.magnet = bool(message["magnet"])
            if "speed" in message:
                self.state.speed = str(message["speed"])
        elif name == "progress":
            uid = message.get("uid")
            if isinstance(uid, str):
                self._progress[uid] = (int(message.get("i", 0)),
                                       int(message.get("n", 0)))
            self.state.x = float(message.get("x", self.state.x))
            self.state.y = float(message.get("y", self.state.y))
            self.state.seg = int(message.get("i", self.state.seg))
            self.state.nseg = int(message.get("n", self.state.nseg))
            if "magnet" in message:
                self.state.magnet = bool(message["magnet"])
            if "speed" in message:
                self.state.speed = str(message["speed"])
        elif name == "done":
            await self._on_done(message)
        await self._fanout(message)

    async def _on_done(self, message: dict[str, Any]) -> None:
        uid = message.get("uid")
        self.state.x = float(message.get("x", self.state.x))
        self.state.y = float(message.get("y", self.state.y))
        # home, goto and jog report done with a null uid; they are waited on
        # under the empty key.
        key = uid if isinstance(uid, str) and uid else ""
        waiter = self._plan_waiters.pop(key, None)
        seg, nseg = self._progress.pop(key, (0, 0))
        if waiter is None or waiter.done():
            return
        waiter.set_result(PlanResult(
            uid=key,
            ok=bool(message.get("ok")),
            code=message.get("code"),
            message=message.get("msg"),
            segment=int(message.get("seg", seg) or seg),
            segment_count=int(message.get("n", nseg) or nseg),
            duration_ms=int(message.get("ms", 0)),
            x=float(message.get("x", 0.0)),
            y=float(message.get("y", 0.0)),
        ))

    async def _fanout(self, message: dict[str, Any]) -> None:
        for handler in list(self._handlers):
            try:
                result = handler(message)
                if asyncio.iscoroutine(result):
                    await result
            except Exception:  # pragma: no cover - a bad listener must not
                pass           # take the link down

    async def _emit_local(self, name: str, **fields: Any) -> None:
        await self._fanout(protocol.event(name, **fields))

    # ------------------------------------------------------------- requests

    async def _request(
        self,
        builder: Callable[..., dict[str, Any]],
        *args: Any,
        timeout: float = 10.0,
        **kwargs: Any,
    ) -> dict[str, Any]:
        transport = self._transport
        if transport is None or not transport.connected:
            raise BoardError("E_DISCONNECTED", "not connected to the board")
        req_id = self._next_id
        self._next_id += 1
        message = builder(req_id, *args, **kwargs)
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[req_id] = _Pending(future, str(message.get("cmd")))
        try:
            await transport.send(message)
        except TransportError as exc:
            self._pending.pop(req_id, None)
            raise BoardError("E_DISCONNECTED", str(exc)) from exc
        try:
            reply = await asyncio.wait_for(future, timeout)
        except asyncio.TimeoutError as exc:
            self._pending.pop(req_id, None)
            raise BoardError(
                "E_TIMEOUT",
                f"the board did not answer {message.get('cmd')} within {timeout:g}s",
            ) from exc
        if not reply.get("ok", False):
            raise BoardError(
                str(reply.get("code", protocol.E_PROTO)),
                str(reply.get("msg", "the board refused the command")),
            )
        return reply

    # ------------------------------------------------------------- commands

    async def refresh(self) -> BoardState:
        reply = await self._request(protocol.status, timeout=5.0)
        self.state = BoardState.from_wire(reply.get("r") or {})
        return self.state

    async def home(self) -> PlanResult:
        await self._request(protocol.home, timeout=5.0)
        return await self._await_plan(None, timeout=120.0, label="home")

    async def release(self) -> BoardState:
        reply = await self._request(protocol.release, timeout=5.0)
        self.state = BoardState.from_wire(reply.get("r") or {})
        return self.state

    async def set_origin(self) -> BoardState:
        reply = await self._request(protocol.set_origin, timeout=5.0)
        self.state = BoardState.from_wire(reply.get("r") or {})
        return self.state

    async def set_magnet(self, on: bool) -> None:
        await self._request(protocol.magnet, on, timeout=5.0)

    async def jog(self, dx: float, dy: float, speed: str = "travel") -> PlanResult:
        await self._request(protocol.jog, dx, dy, speed, timeout=5.0)
        return await self._await_plan(None, timeout=60.0, label="jog")

    async def goto(self, x: float, y: float, speed: str = "travel") -> PlanResult:
        await self._request(protocol.goto, x, y, speed, timeout=5.0)
        return await self._await_plan(None, timeout=120.0, label="goto")

    async def abort(self) -> None:
        await self._request(protocol.abort, timeout=5.0)

    async def send_segments(
        self, uid: str, label: str, segments: list[Segment],
        timeout: float | None = None,
    ) -> PlanResult:
        """Run one batch of segments and wait for the board's verdict."""
        if not segments:
            return PlanResult(uid=uid, ok=True, segment_count=0)
        if len(segments) > protocol.MAX_SEGMENTS:
            return PlanResult(
                uid=uid, ok=False, code=protocol.E_SEGS,
                message=f"{len(segments)} segments exceeds the board's "
                        f"{protocol.MAX_SEGMENTS}-segment buffer",
                segment_count=len(segments),
            )
        loop = asyncio.get_running_loop()
        waiter: asyncio.Future[PlanResult] = loop.create_future()
        self._plan_waiters[uid] = waiter
        self._progress[uid] = (0, len(segments))
        try:
            await self._request(
                protocol.plan, uid, label, [s.to_wire() for s in segments],
                timeout=10.0,
            )
        except BoardError as exc:
            self._plan_waiters.pop(uid, None)
            self._progress.pop(uid, None)
            return PlanResult(uid=uid, ok=False, code=exc.code, message=exc.message,
                              segment_count=len(segments))
        return await self._await_plan(
            uid, timeout=timeout or self.settings.plan_timeout_s, label=label,
            waiter=waiter,
        )

    async def run_plan(
        self,
        plan: MovePlan,
        *,
        on_prompt: Callable[[str], Awaitable[bool]] | None = None,
    ) -> PlanResult:
        """Run a whole move, pausing for the operator where the plan says to.

        Returns the first failure, or success once every chunk is done. A plan
        that needs the operator and has no ``on_prompt`` to ask stops with
        ``E_OPERATOR`` rather than silently skipping the manual step.
        """
        chunks = plan.chunks()
        last = PlanResult(uid=plan.uid, ok=True)
        for index, (segments, prompt) in enumerate(chunks):
            if segments:
                label = plan.label if len(chunks) == 1 else f"{plan.label} [{index + 1}/{len(chunks)}]"
                last = await self.send_segments(plan.uid, label, segments)
                if not last.ok:
                    return last
            if prompt is not None:
                if on_prompt is None:
                    return PlanResult(
                        uid=plan.uid, ok=False, code="E_OPERATOR",
                        message=prompt,
                    )
                if not await on_prompt(prompt):
                    return PlanResult(
                        uid=plan.uid, ok=False, code="E_OPERATOR",
                        message=f"operator did not confirm: {prompt}",
                    )
        return last

    async def _await_plan(
        self, uid: str | None, *, timeout: float, label: str,
        waiter: asyncio.Future[PlanResult] | None = None,
    ) -> PlanResult:
        key = uid or ""
        if waiter is None:
            loop = asyncio.get_running_loop()
            waiter = loop.create_future()
            self._plan_waiters[key] = waiter
        try:
            return await asyncio.wait_for(waiter, timeout)
        except asyncio.TimeoutError:
            self._plan_waiters.pop(key, None)
            with contextlib.suppress(Exception):
                await self.abort()
            seg, nseg = self._progress.pop(key, (0, 0))
            return PlanResult(
                uid=key, ok=False, code="E_TIMEOUT",
                message=f"the board stopped reporting during {label} "
                        f"(waited {timeout:g}s); aborted",
                segment=seg, segment_count=nseg,
            )

    # --------------------------------------------------------------- status

    def describe(self) -> dict[str, Any]:
        return {
            "connected": self.connected,
            "transport": self._transport.name if self._transport else None,
            "connected_at": self.connected_at,
            "last_error": self.last_error,
            "info": self.info,
            "state": self.state.to_wire(),
        }
