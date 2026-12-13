"""The Pi <-> board wire protocol.

One JSON object per line, UTF-8, ``\\n`` terminated, in both directions. The
board runs a TCP server; the Pi connects to it. Lines are short enough that a
single ``recv`` almost always carries whole messages, and long enough to read
in a terminal when something goes wrong.

Requests carry a monotonically increasing ``id``; every request gets exactly
one reply with the same ``id``. Anything the board says on its own initiative
is an *event* and carries ``ev`` instead of ``id``.

    Pi   -> {"id":7,"cmd":"plan","uid":"9f1c","label":"Nf3","segs":[...]}
    board-> {"id":7,"ok":true,"r":{"accepted":15}}
    board-> {"ev":"progress","uid":"9f1c","i":1,"n":15,"x":322.0,"y":82.0}
    board-> ...
    board-> {"ev":"done","uid":"9f1c","ok":true,"ms":27410,"x":293.7,"y":133.7}

That last message is the answer to "did it work". ``ok:false`` carries a
``code`` and the segment index it stopped on, so the Pi knows the board's
physical state did not reach the position the move implies and can refuse to
commit the move.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

PROTOCOL_VERSION = 1
DEFAULT_PORT = 3232

# --------------------------------------------------------------- error codes

E_PROTO = "E_PROTO"            # malformed line or unknown command
E_BUSY = "E_BUSY"              # a plan is already running
E_NOT_HOMED = "E_NOT_HOMED"    # motion needs a known origin first
E_BOUNDS = "E_BOUNDS"          # target outside the travel envelope
E_ABORT = "E_ABORT"            # stopped by an abort command
E_LIMIT = "E_LIMIT"            # an endstop triggered unexpectedly
E_SEGS = "E_SEGS"              # plan longer than the firmware buffer
E_RANGE = "E_RANGE"            # a field was out of range
E_STATE = "E_STATE"            # command not valid in the current state

ERROR_TEXT = {
    E_PROTO: "The board could not understand that message.",
    E_BUSY: "The board is already running a plan.",
    E_NOT_HOMED: "The board has not been homed, so it does not know where it is.",
    E_BOUNDS: "That position is outside the gantry's travel limits.",
    E_ABORT: "The move was aborted.",
    E_LIMIT: "An endstop triggered during the move; the gantry may have lost its position.",
    E_SEGS: "The plan has more segments than the board can hold.",
    E_RANGE: "A value in that command was out of range.",
    E_STATE: "The board cannot do that right now.",
}

#: The firmware's segment buffer. Plans longer than this are rejected, so the
#: Pi splits them (see MovePlan.chunks) or the operator simplifies the move.
MAX_SEGMENTS = 64


class ProtocolError(ValueError):
    """A line could not be parsed as a protocol message."""


def encode(message: dict[str, Any]) -> bytes:
    """Serialise one message, including its newline."""
    return (json.dumps(message, separators=(",", ":")) + "\n").encode("utf-8")


def decode(line: bytes | str) -> dict[str, Any]:
    """Parse one line into a message dict."""
    if isinstance(line, bytes):
        try:
            line = line.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProtocolError(f"line is not UTF-8: {exc}") from exc
    line = line.strip()
    if not line:
        raise ProtocolError("empty line")
    try:
        data = json.loads(line)
    except json.JSONDecodeError as exc:
        raise ProtocolError(f"not JSON: {exc.msg}") from exc
    if not isinstance(data, dict):
        raise ProtocolError("message must be a JSON object")
    return data


# ----------------------------------------------------------------- requests


def request(req_id: int, cmd: str, **fields: Any) -> dict[str, Any]:
    return {"id": req_id, "cmd": cmd, **fields}


def hello(req_id: int, client: str = "pi") -> dict[str, Any]:
    return request(req_id, "hello", proto=PROTOCOL_VERSION, client=client)


def status(req_id: int) -> dict[str, Any]:
    return request(req_id, "status")


def home(req_id: int) -> dict[str, Any]:
    return request(req_id, "home")


def release(req_id: int) -> dict[str, Any]:
    """Cut the current to the stepper drivers so the head can be pushed.

    Refused while a plan is running: on a belt machine the head coasts, and a
    carried piece would be dropped.
    """
    return request(req_id, "release")


def set_origin(req_id: int) -> dict[str, Any]:
    """Declare the current position to be the centre of a1.

    There are no endstops fitted, so the operator releases the motors, slides
    the head onto a1 by eye and the Pi sends this. a1 rather than a corner of
    the frame because a square you can see is the one place zero can be put
    exactly; everything else is measured from it, including the off-board ring,
    which is why travel towards the home corner is negative.
    """
    return request(req_id, "set_origin")


def goto(req_id: int, x: float, y: float, speed: str = "travel") -> dict[str, Any]:
    return request(req_id, "goto", x=round(x, 3), y=round(y, 3), s=speed)


def jog(req_id: int, dx: float, dy: float, speed: str = "travel") -> dict[str, Any]:
    return request(req_id, "jog", dx=round(dx, 3), dy=round(dy, 3), s=speed)


def magnet(req_id: int, on: bool) -> dict[str, Any]:
    return request(req_id, "magnet", on=bool(on))


def plan(req_id: int, uid: str, label: str, segments: list[dict[str, Any]]) -> dict[str, Any]:
    return request(req_id, "plan", uid=uid, label=label, segs=segments)


def abort(req_id: int) -> dict[str, Any]:
    return request(req_id, "abort")


def configure(req_id: int, **motion: Any) -> dict[str, Any]:
    """Push step rates and scaling to the board so both sides agree."""
    return request(req_id, "config", motion=motion)


# ------------------------------------------------------------------ replies


def ok(req_id: int, result: Any = None) -> dict[str, Any]:
    msg: dict[str, Any] = {"id": req_id, "ok": True}
    if result is not None:
        msg["r"] = result
    return msg


def err(req_id: int, code: str, message: str | None = None) -> dict[str, Any]:
    return {
        "id": req_id,
        "ok": False,
        "code": code,
        "msg": message or ERROR_TEXT.get(code, code),
    }


# ------------------------------------------------------------------- events


def event(name: str, **fields: Any) -> dict[str, Any]:
    return {"ev": name, **fields}


def is_event(message: dict[str, Any]) -> bool:
    return "ev" in message


def is_reply(message: dict[str, Any]) -> bool:
    return "id" in message and "cmd" not in message


# -------------------------------------------------------------- board state


@dataclass(slots=True)
class BoardState:
    """The board's view of itself, as carried by ``status`` and ``state``."""

    x: float = 0.0
    y: float = 0.0
    magnet: bool = False
    homed: bool = False
    #: idle | moving | homing | error | offline
    state: str = "offline"
    #: uid of the plan in progress, if any
    uid: str | None = None
    label: str | None = None
    seg: int = 0
    nseg: int = 0
    speed: str = "travel"
    code: str | None = None
    message: str | None = None
    firmware: str | None = None
    uptime_ms: int = 0

    @property
    def busy(self) -> bool:
        return self.state in {"moving", "homing"}

    @property
    def progress(self) -> float:
        return self.seg / self.nseg if self.nseg else 0.0

    def to_wire(self) -> dict[str, Any]:
        return {
            "x": round(self.x, 2),
            "y": round(self.y, 2),
            "magnet": self.magnet,
            "homed": self.homed,
            "state": self.state,
            "uid": self.uid,
            "label": self.label,
            "seg": self.seg,
            "nseg": self.nseg,
            "speed": self.speed,
            "code": self.code,
            "msg": self.message,
            "fw": self.firmware,
            "up": self.uptime_ms,
        }

    @classmethod
    def from_wire(cls, d: dict[str, Any]) -> BoardState:
        return cls(
            x=float(d.get("x", 0.0)),
            y=float(d.get("y", 0.0)),
            magnet=bool(d.get("magnet", False)),
            homed=bool(d.get("homed", False)),
            state=str(d.get("state", "offline")),
            uid=d.get("uid"),
            label=d.get("label"),
            seg=int(d.get("seg", 0)),
            nseg=int(d.get("nseg", 0)),
            speed=str(d.get("speed", "travel")),
            code=d.get("code"),
            message=d.get("msg"),
            firmware=d.get("fw"),
            uptime_ms=int(d.get("up", 0)),
        )
