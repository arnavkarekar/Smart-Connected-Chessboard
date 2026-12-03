# Pi ↔ board protocol

One JSON object per line, UTF-8, `\n` terminated, in both directions, over TCP.
The ESP32-S3 runs the server on port **3232**; the Raspberry Pi connects to it.
Only one client at a time — a second connection replaces the first, so a Pi that
crashed and came back is not locked out by its own dead socket.

Protocol version: **1** (`PROTOCOL_VERSION`, checked during the handshake).

## The shape of it

Requests carry a monotonically increasing `id`. Every request gets exactly one
reply with the same `id`. Anything the board says on its own initiative is an
**event** and carries `ev` instead.

```
Pi    → {"id":1,"cmd":"hello","proto":1,"client":"pi"}
board → {"id":1,"ok":true,"r":{"fw":"chessboard-fw 1.0.0","proto":1, ...}}

Pi    → {"id":7,"cmd":"plan","uid":"9f1c","label":"Nf3","segs":[ ... ]}
board → {"id":7,"ok":true,"r":{"accepted":15,"uid":"9f1c"}}
board → {"ev":"progress","uid":"9f1c","i":1,"n":15,"x":322.0,"y":122.0,...}
board → {"ev":"progress","uid":"9f1c","i":2,"n":15, ...}
board → ...
board → {"ev":"done","uid":"9f1c","ok":true,"ms":27410,"x":350.3,"y":93.7}
```

That last message is **the answer to "did it work"**. The Pi does not advance
the game until it arrives with `ok: true` for that exact `uid`. A failure looks
like this, and the Pi leaves the position exactly as it was:

```
board → {"ev":"done","uid":"9f1c","ok":false,"code":"E_LIMIT",
         "msg":"endstop hit during a move; position lost",
         "seg":7,"n":15,"x":291.4,"y":120.0,"ms":12880}
```

## Commands

| `cmd` | Fields | What it does |
| --- | --- | --- |
| `hello` | `proto` | Handshake. Returns firmware, geometry, speeds, envelope, and current state. |
| `status` | — | Current state object. |
| `plan` | `uid`, `label`, `segs[]` | Run a list of segments. This is the only way pieces move. |
| `goto` | `x`, `y`, `s` | Move to an absolute position. |
| `jog` | `dx`, `dy`, `s` | Move relative to where the head is. |
| `magnet` | `on` | Switch the electromagnet. Refused while a plan is running. |
| `home` | — | Run a homing cycle (only if `ENABLE_HOMING` is set in the firmware). |
| `release` | — | Cut the current to the stepper drivers so the head can be pushed by hand. Refused mid-plan: the head coasts on belts, and a carried piece would be dropped. |
| `set_origin` | — | Call the current position the centre of a1. Use this when homing is off: `release` the motors and slide the head onto a1 by hand first. |
| `abort` | — | Stop now. Drops the magnet immediately rather than dragging a piece to a halt. |
| `config` | — | Report the compiled-in motion numbers. Read-only: the geometry must match the laser-cut plate, so it is not changeable at runtime. |

`s` is `"carry"` or `"travel"`. See **Speeds** below.

## Segments

A `plan` carries a flat array of segments. Four kinds cover everything — a
knight, a castle, a capture and an evacuation are all just different segment
lists, which is why the firmware needs to know nothing about chess.

| `t` | Fields | Meaning |
| --- | --- | --- |
| `move` | `x`, `y`, `s` | Go to an absolute position in millimetres, at carry (1×) or travel (5×) speed. |
| `grab` | `ms` | Magnet on, then settle for `ms`. |
| `release` | `ms`, `rx`, `ry` | Magnet off, settle for `ms`, then **retreat** by `(rx, ry)` at travel speed — directed away from the board centre. |
| `dwell` | `ms` | Wait. |

A plan is capped at `MAX_SEGMENTS` (64). Plans that need a human — bringing a
promoted queen on when none has been captured — are split by the Pi and sent in
chunks with a pause between.

### Example: `Nf3` from the opening position

The g2 pawn is in the way, so it is moved aside, the knight goes, and the pawn
goes back. Fifteen segments:

```json
[
  {"t":"move","x":322.0,"y":122.0,"s":"travel"},
  {"t":"grab","ms":180},
  {"t":"move","x":362.0,"y":162.0,"s":"carry"},
  {"t":"move","x":402.0,"y":122.0,"s":"carry"},
  {"t":"release","ms":150,"rx":28.284,"ry":-28.284},

  {"t":"move","x":322.0,"y":82.0,"s":"travel"},
  {"t":"grab","ms":180},
  {"t":"move","x":322.0,"y":122.0,"s":"carry"},
  {"t":"move","x":282.0,"y":162.0,"s":"carry"},
  {"t":"release","ms":150,"rx":28.284,"ry":-28.284},

  {"t":"move","x":402.0,"y":122.0,"s":"travel"},
  {"t":"grab","ms":180},
  {"t":"move","x":362.0,"y":162.0,"s":"carry"},
  {"t":"move","x":322.0,"y":122.0,"s":"carry"},
  {"t":"release","ms":150,"rx":28.284,"ry":-28.284}
]
```

## Events

| `ev` | Fields | When |
| --- | --- | --- |
| `hello` | `fw`, `proto`, `state` | A client connects. |
| `state` | the whole state object | Every second, and after anything changes. |
| `pos` | `x`, `y`, `magnet`, `speed` | Every 100 ms during a long move. |
| `progress` | `uid`, `i`, `n`, `x`, `y`, `magnet`, `speed` | After each segment completes. |
| `done` | `uid`, `ok`, `code`, `msg`, `seg`, `n`, `x`, `y`, `ms` | A plan, home, goto or jog finished or failed. |
| `log` | `level`, `msg` | Anything worth saying. |

`home`, `goto` and `jog` report `done` with a null `uid`.

## State object

```json
{"x":322.0,"y":122.0,"magnet":false,"homed":true,"state":"idle",
 "uid":null,"label":null,"seg":0,"nseg":0,"speed":"travel",
 "code":null,"msg":null,"fw":"1.0.0","up":184210}
```

`state` is one of `idle`, `moving`, `homing`, `error`.

## Error codes

| Code | Meaning |
| --- | --- |
| `E_PROTO` | Malformed line, unknown command, or bad segment. |
| `E_BUSY` | A plan is already running. |
| `E_NOT_HOMED` | The board does not know where it is. Home it, or send `set_origin`. |
| `E_BOUNDS` | The target is outside the travel envelope. Checked before a single step. |
| `E_ABORT` | Stopped by `abort`, or by the client disconnecting mid-plan. |
| `E_LIMIT` | An endstop closed during a move. The step count no longer describes reality, so the board marks itself not homed and goes to `error`. |
| `E_SEGS` | The plan is longer than the board's buffer. |
| `E_STATE` | Not valid right now (e.g. `home` with homing disabled). |

The Pi adds a few of its own for things that never reach the board:
`E_CONNECT`, `E_DISCONNECTED`, `E_TIMEOUT`, `E_OPERATOR`.

## Speeds

Two classes, and the board enforces the rule itself rather than trusting the Pi
to tag every segment correctly:

* **carry — 1×**, 1250 steps/s ≈ **15.6 mm/s**. Used whenever the magnet is on.
* **travel — 5×**, 6250 steps/s ≈ **78.1 mm/s**. Only ever with the magnet off.

If a `move` segment asks for travel speed while the magnet is on, the firmware
clamps it to carry and logs a warning. A piece dragged at 78 mm/s slides off its
magnet.

## Failure handling

* **Disconnect mid-plan.** The board aborts the running plan and drops the
  magnet; the Pi resolves the pending plan as `E_DISCONNECTED` and refuses the
  move. Neither side invents a position.
* **Timeout.** If the board stops reporting, the Pi sends `abort` and treats the
  move as failed.
* **Endstop during a move.** `E_LIMIT`, `homed` goes false, state goes `error`.
  Nothing will move again until the board is homed or the origin is re-set.
* **Plan ends with the magnet on.** The board releases anyway rather than
  holding a piece indefinitely, and logs a warning.
