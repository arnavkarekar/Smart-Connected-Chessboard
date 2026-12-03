"""Moving protocol lines between the Pi and the board.

Two implementations, one interface:

* :class:`TcpTransport` -- a real WiFi connection to the ESP32-S3.
* :class:`LoopbackTransport` -- wires the Pi straight to the in-process
  :class:`~chessboard.simulator.VirtualBoard`, so the whole stack runs with no
  hardware attached.

Everything above this layer only sees ``send`` and an async iterator of
messages, so swapping one for the other changes nothing else.
"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from typing import Any, AsyncIterator

from chessboard import protocol


class TransportError(ConnectionError):
    """The link to the board failed."""


class Transport(ABC):
    """A bidirectional stream of protocol messages."""

    name: str = "transport"

    @abstractmethod
    async def connect(self) -> None: ...

    @abstractmethod
    async def send(self, message: dict[str, Any]) -> None: ...

    @abstractmethod
    async def receive(self) -> dict[str, Any] | None:
        """Next message, or ``None`` once the link is closed."""

    @abstractmethod
    async def close(self) -> None: ...

    @property
    @abstractmethod
    def connected(self) -> bool: ...

    async def messages(self) -> AsyncIterator[dict[str, Any]]:
        while True:
            msg = await self.receive()
            if msg is None:
                return
            yield msg


class TcpTransport(Transport):
    """Line protocol over a TCP connection to the board's WiFi server."""

    name = "tcp"

    def __init__(self, host: str, port: int = protocol.DEFAULT_PORT,
                 timeout: float = 6.0) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._lock = asyncio.Lock()

    @property
    def connected(self) -> bool:
        return self._writer is not None and not self._writer.is_closing()

    async def connect(self) -> None:
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port), self.timeout
            )
        except asyncio.TimeoutError as exc:
            raise TransportError(
                f"{self.host}:{self.port} did not answer within {self.timeout:g}s"
            ) from exc
        except OSError as exc:
            raise TransportError(f"cannot reach {self.host}:{self.port}: {exc}") from exc

    async def send(self, message: dict[str, Any]) -> None:
        writer = self._writer
        if writer is None or writer.is_closing():
            raise TransportError("not connected to the board")
        async with self._lock:
            writer.write(protocol.encode(message))
            try:
                await writer.drain()
            except OSError as exc:
                raise TransportError(f"send failed: {exc}") from exc

    async def receive(self) -> dict[str, Any] | None:
        reader = self._reader
        if reader is None:
            return None
        while True:
            try:
                line = await reader.readline()
            except (OSError, asyncio.IncompleteReadError) as exc:
                raise TransportError(f"read failed: {exc}") from exc
            if not line:
                return None
            try:
                return protocol.decode(line)
            except protocol.ProtocolError:
                # A half-line or a stray debug print from the firmware. Skip it
                # rather than tearing the link down.
                continue

    async def close(self) -> None:
        writer, self._writer, self._reader = self._writer, None, None
        if writer is not None and not writer.is_closing():
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass


class LoopbackTransport(Transport):
    """Connects directly to an in-process board, with no sockets involved."""

    name = "loopback"

    def __init__(self, board: Any) -> None:
        self.board = board
        self._inbox: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._open = False

    @property
    def connected(self) -> bool:
        return self._open

    async def connect(self) -> None:
        self._open = True
        self.board.attach(self._emit)
        await self.board.start()

    def _emit(self, message: dict[str, Any]) -> None:
        if self._open:
            self._inbox.put_nowait(message)

    async def send(self, message: dict[str, Any]) -> None:
        if not self._open:
            raise TransportError("loopback transport is closed")
        await self.board.handle(message)

    async def receive(self) -> dict[str, Any] | None:
        return await self._inbox.get()

    async def close(self) -> None:
        if not self._open:
            return
        self._open = False
        self.board.detach(self._emit)
        await self.board.stop()
        self._inbox.put_nowait(None)
