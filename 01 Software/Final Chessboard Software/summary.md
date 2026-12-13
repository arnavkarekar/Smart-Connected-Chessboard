# Build report — Smart Chessboard software

**Date:** 1 December 2026
**Scope:** Raspberry Pi ↔ ESP32-S3 communication, a mechanism for moving awkward
pieces, carry/travel speed handling, and a web dashboard you play on.
**Result:** all of it, in `Final Chessboard Software/`. Firmware compiles, 105
Pi tests pass, dashboard type-checks and builds, and the whole system was run
end to end in a browser against a virtual board.

---

## 1. What I found before writing anything

Nothing here was invented. I read your existing files first and every physical
number in the software traces back to one of them.

| Source | What I took from it |
| --- | --- |
| `03 Fabrication/Laser Cutting/Chessboard.svg` | 8×8 of **40 mm** squares, playing area at 62…382 mm on a 444 mm plate ⇒ a1 centre at **(82, 82) mm**, 62 mm margin on all four sides |
| `01 Software/Earlier Work/Chessboard Software/working_code.txt` | CoreXY direction mapping (verified on your bench), 200 step/rev × 16 microsteps, 20T pulleys on 2 mm belt ⇒ **80 steps/mm**, 1250 steps/s "1×" rate, 800-step trapezoidal ramp |
| `01 Software/Earlier Work/pcb-software/magnet_move_test/`, `magnet_toggle/` | Pin assignments: A=14/15, B=16/17, EN=18 (active LOW), magnet AIN1=GPIO39, AIN2=GPIO40 (bench mod) |
| `02 Electronics/KiCad/controller/controller.kicad_pcb` | Confirmed those nets, and found `/X_ENDSTOP` (J2.18) and `/Y_ENDSTOP` (J2.10) exist |
| `01 Software/Earlier Work/Chessboard Software/chess_tracker/` | A complete, tested, zero-dependency chess rules engine (1348 lines) — reused as-is rather than rewritten |
| `01 Software/Earlier Work/chessboard-cloud-dashboard/` | Your React 19 / Vite / Tailwind 4 / Radix dashboard — its look, UI kit and `DeviceState` shape |

The one useful consequence of the geometry: **62 mm of margin is wider than one
40 mm square**, so the grid extends by exactly one off-board ring at the same
pitch (cell indices −1…8, centres at 42…402 mm) and every ring cell still sits
inside the plate. That ring became the graveyard and the parking area, and it
made castling solvable without moving anything out of the way.

---

## 2. Decisions you made, and what changed because of them

Four questions mattered enough to ask rather than guess:

1. **Where the code goes** → a new `Final Chessboard Software/` folder. Your
   existing repos are untouched; the dashboard's UI kit was copied, not edited.
2. **Transport** → **WiFi/TCP only**. No serial path was built; the transport
   sits behind an interface so one could be added without touching the protocol.
3. **Knight handling** → lane routing first, evacuate as fallback.
4. **Then, mid-build:** *"make sure that the route of the pieces never go in
   between tiles — that they always go on a straight path through the middle of
   tiles."*

That fourth point **overrode the third**, and for the better. Lane routing
(travelling along half-square boundaries) was no longer allowed, which meant a
blocked knight could no longer slip past anything — so your *original*
description became the primary mechanism rather than a fallback:

> move the pawn out of the way, move the knight, move the pawn back

I rebuilt the router around it before going further. The restriction is now the
single hard rule the whole motion design hangs off, and it is checked as a test
invariant (§6).

---

## 3. What was built

```
Final Chessboard Software/
├── firmware/chessboard_fw/   1 463 lines C++
├── pi/chessboard/            4 335 lines Python  (+ 1 348 vendored chess_tracker)
├── pi/tests/                 1 148 lines, 105 tests
├── dashboard/src/            2 806 lines new TSX  (+ 1 331 copied from your repo)
└── docs/ + README.md           472 lines
```

### 3.1 Firmware — ESP32-S3

A motion server that knows no chess. The Pi works out everything positional;
the board drives segments and reports whether it managed it.

- **Two cores, two jobs.** Motion runs on its own FreeRTOS task pinned to core 1
  so the tight stepping loop is never interrupted; WiFi and the TCP server live
  on core 0. The core-1 idle task is unsubscribed from the watchdog so a tight
  loop doesn't trip it.
- **CoreXY with Bresenham interpolation.** Your bench sketch only did pure-axis
  moves with both motors in lockstep. This generalises to any straight line:
  `dA = (dY − dX)·spm`, `dB = (−dY − dX)·spm`, then the motor with further to go
  steps every tick and the other in proportion. The *cartesian* speed is held
  constant, so the step rate is derived from head distance — a 45° diagonal
  needs √2× the step rate (≈8840 steps/s at 5×), capped by `MAX_STEP_RATE`.
- **`fast_gpio.h`.** `digitalWrite` costs a few µs on an S3, which is most of a
  113 µs step period, so steps use the GPIO set/clear registers directly —
  including the second bank, because the magnet is on GPIO39/40.
- **Safety invariants in firmware, not in the plan.** Travel speed is clamped to
  carry whenever the magnet is on. Bounds are checked before a single step. An
  endstop closing mid-move raises `E_LIMIT`, clears `homed` and goes to `error`.
  Losing the client mid-plan aborts and drops the magnet. A plan that somehow
  ends holding a piece releases it anyway.
- **Homing ships disabled** — see §7.

### 3.2 Protocol

Newline-delimited JSON over TCP on port 3232, board as server, Pi as client. One
reply per request `id`; everything else is an event.

The design decision that matters: **the Pi sends a flat list of four primitives**
(`move`, `grab`, `release`, `dwell`), never chess concepts. A knight evacuation,
a castle, a capture and a promotion are all just different segment lists. That
is what keeps the firmware simple and what answers "how do you tell the board to
move a unique piece".

The other one: `done{ok:true}` keyed by plan `uid` is **the** answer to "did it
work", and the Pi will not advance the game without it.

Full spec, including every command, event, state field and error code:
[`docs/PROTOCOL.md`](docs/PROTOCOL.md).

### 3.3 Pi service

Layered so each piece is testable on its own:

| Module | Job |
| --- | --- |
| `config.py` | Every physical number, loadable from `config.json` / env |
| `geometry.py` | The extended grid, mm coordinates, graveyard slots, retreat vectors |
| `router.py` | Centre-line path finding, and what is in the way |
| `planner.py` | A chess move → a flat segment list |
| `protocol.py` | The wire format |
| `transport.py` | TCP, or loopback to the virtual board |
| `simulator.py` | A virtual board speaking the identical protocol |
| `link.py` | Requests, replies, events, reconnect, "did it work?" |
| `engine.py` | Picks a move for the side you aren't playing |
| `session.py` | One game: validate → plan → run → commit only on success |
| `server.py` | HTTP + WebSocket API |
| `cli.py` | Terminal control, and `plan <move>` to inspect without moving |

**Routing** is a Dijkstra search over the 10×10 extended grid where an edge is a
*straight slide of any length* in one of eight directions — so every leg is a
rank, file or exact diagonal between cell centres, by construction. Cost is
distance + a turn penalty (straight wins ties) + a large penalty per occupied
cell crossed, so a clear route always wins when one exists, and when none does
the search still reports exactly which pieces block it.

- A sliding piece is one leg (chess rules already guarantee the path is clear).
- A knight is two legs — `e4 → e5 → f6`.
- Ordinary moves stay on the 64 squares; the ring is only opened for journeys
  that start or end off the board, and for castling.

**Evacuation**, when a route has blockers: pick a park cell for each (ring
preferred, and only if the route *there and back* are both clear), carry it
aside, re-route, run the real move, then carry each blocker back last-out-first.
Capped at 3 evacuations and recursion depth 1 — a piece clearing the way doesn't
get its own blockers cleared. Beyond that the Pi refuses the move and says why
rather than guessing with the motors.

**Special cases:** captures go to the graveyard *first* so the destination is
empty on arrival; en passant removes the pawn beside the square, not on it;
castling moves the **rook first** then routes the king around it through the
margin ring, so neither is ever carried over the other; promotion sends the pawn
to the graveyard and brings back a captured piece of the right type — and if
none has been captured, the plan **pauses and asks you to place one by hand**,
then resumes.

**Speeds** are enforced at both ends: carry (1×, 1250 steps/s, 15.6 mm/s)
whenever the magnet is on, travel (5×, 78.1 mm/s) only magnet-off. A `release`
is magnet off → 150 ms settle → **retreat at 5× away from the board centre** —
the outward direction snapped to one of the eight grid directions, one square
long, clamped to the envelope.

**The virtual board** implements the board side of the protocol with real-time
motion at the configured mm/s, the same limits, the same magnet clamp, and
optional fault injection. It runs in-process over loopback, or as a standalone
TCP server to exercise the real network path.

### 3.4 Dashboard

A new Vite app that copies your existing one's UI kit, theme tokens and chess
components, so it genuinely matches rather than merely resembling.

- **Play** — drag a piece or type the move (`e4`, `Nf3`, `O-O`, `g1f3`, `e7e8q`).
  Confirmation is on by default, because a move turns motors. The engine takes
  the other side and **the board physically moves both**. Live plan progress,
  move list, captured pieces, PGN export, take-back.
- **Board** — connection (real or virtual), a millimetre-accurate plan view of
  the gantry with the planned route drawn over it, jog pad, magnet, set-origin,
  park-over-a-square for calibration, geometry/speed readout, segment strip
  showing what actually goes on the wire, fault injection, and the log.
- **Settings** — Pi address, appearance, play preferences, and a resync panel
  for when a piece gets knocked over and the Pi's idea of the position no longer
  matches reality.

`BoardContext` is the only thing that talks to the Pi: one WebSocket, auto-
reconnecting, with a chess.js replay of the server's move list so the board can
highlight legal moves locally while the Pi stays the authority.

---

## 4. How the four requirements were met

**"Pi and board need to be able to communicate."** Newline-JSON over TCP, Pi as
client. Plans carry a `uid`; the board streams `progress` and ends with `done`.

**"The board needs to tell the Pi if it was successful."** `done{ok}`. The Pi
commits a move to the game *only* on `ok:true` for that uid. A timeout, a
disconnect, an abort or a tripped endstop are all failures with a reason, and
the position is left exactly as it was. Without piece sensors this handshake is
the only thing keeping the Pi's model and the real board in step, so it is
deliberately strict.

**"A mechanism to communicate how to move unique pieces."** The segment list.
`Nf3` from the opening position comes out as:

```
[clear the way]  move Pg2 aside to <8,1>     g2 → h3 → <8,1>
[move]           Ng1-f3                      g1 → g2 → f3
[put back]       put P back on g2            <8,1> → h3 → g2
```

15 segments, ~30 s, 323 mm carried — exactly the behaviour you described.

**"1× carrying, magnet off and 5× away from the centre to detach."** Implemented
as described, with the magnet⇒carry clamp enforced in firmware so a mis-tagged
segment cannot throw a piece off the board.

**"A dashboard to connect to the board and play against it… manually enter our
move… make it move both sides."** All four, as above.

---

## 5. What I changed mid-build, and why

- **Lane routing → centre-line routing + evacuation**, on your instruction. The
  router was rewritten around straight slides between cell centres.
- **Restricted ordinary moves to the 64 squares.** My first router happily found
  *clear* routes right around the outside of the board (`g1 → <7,−1> → <8,0> →
  <8,2> → f3`). Valid under every stated rule, but 313 mm of slow carry travel
  and it drives through where captured pieces sit. Default is now board-only, so
  a blocked knight evacuates instead; `use_margin_for_routing` turns it back on.
- **Castling order.** Moving the king first means the rook must cross it, and
  vice versa. Rook first, then the king through the ring, avoids both.

---

## 6. Verification

Everything below was actually run, not asserted.

| Check | Result |
| --- | --- |
| `arduino-cli compile --fqbn esp32:esp32:esp32s3 --warnings all` | Clean. 939 861 bytes (71% flash), 51 768 bytes (15% RAM), no warnings in project code |
| `pytest` | **105 passed** — geometry 17, router 12, planner 16, protocol 11, link 12, session 19, server 18 |
| `tsc -p tsconfig.json` | Clean |
| `vite build` | Clean, 641 ms |
| Live browser run | Played `Nf3` (evacuation ran correctly), engine replied `c5` on its own, both executed by the board |

The planner suite is the one that matters most. `test_a_full_random_game_plans_
every_move` plans **every legal move of 20 random full games** (~1 700 plans)
and asserts on each:

- a carried piece only ever stops on a cell centre;
- every carried leg is a rank, file or exact diagonal — *the rule you asked for*;
- nothing is carried at travel speed, and nothing crawls empty;
- no target leaves the travel envelope;
- every release retreats, stays in bounds, and no plan ends holding a piece.

A broader sweep (60 games, 8 102 plans) produced 0 failures, with 114
evacuations, 1 047 captures and 15 promotions exercised.

**The failure path was verified in the browser, not just in tests.** I told the
virtual board to fail the next move, played `e4`, and watched: toast *"That move
did not happen — simulated fault at segment 2"*, machine state `error`, and the
game still showing *White to move*. The position never advanced.

### Bugs found and fixed during verification

1. **Null-uid `done` events never resolved their waiter** — `home`, `goto` and
   `jog` hung forever. Found by the CLI hanging on `square e4`.
2. **FastAPI rejected the SPA fallback route** (`FileResponse | JSONResponse`
   isn't a valid response model). The tests missed it because the route only
   mounts when `dashboard/dist/` exists, which it didn't during testing.
3. **Auto-engine never fired.** `engineMove`'s identity changed on every board
   heartbeat, so the effect re-ran once a second and cancelled its own 400 ms
   timer before it could fire. Fixed with a ref. Found only by watching the real
   page for 25 seconds.
4. Three over-specific test assertions (the planner found shorter valid routes
   than I'd assumed), plus a path-traversal guard on the static file route and
   a handful of unused imports.

---

## 7. Two things to check before powering up

**Homing ships disabled (`ENABLE_HOMING 0`).** The endstop *nets* are real —
`/X_ENDSTOP` on J2.18, `/Y_ENDSTOP` on J2.10 — but the GPIO numbers in
`config.h` (21 and 38) are **inferred** from the ESP32-S3-DevKitC-1 header
order. The only anchor is J2.9 = GPIO39, which your magnet net confirms. Meter
those two pins before enabling it. Until then, park the head in the home corner
and press **Set origin here** — equally accurate, and it cannot drive the gantry
into a rail. (Consistently, the bench magnet-reverse mod on GPIO40 maps to J2.8,
which is unassigned on the PCB and not either endstop.)

**Diagonal clearance is 6.3 mm.** A 22 mm base on a 40 mm pitch passes a
neighbouring piece at 40 mm on an axis but 28.3 mm on a diagonal. It works, but
it's the tight dimension. Set `piece_diameter_mm` to your measured value — the
Board page shows the resulting clearance, and the geometry test fails outright
if it goes negative.

---

## 8. Known limitations

- **The built-in engine is slow** — ~1.5 s per move at level 3, ~750 nodes/s,
  because `chess_tracker` copies board state per legality test. It barely
  matters when a physical move takes 10–30 s, and `stockfish` is auto-detected
  and used instead if it's on the Pi's `PATH`.
- **Take-back refuses castling, promotion and en passant.** Reversing those is
  several transfers whose intermediate positions aren't legal chess; saying no
  is better than quietly getting it wrong. Reset by hand and use **resync**.
- **The firmware's `config` command is read-only.** Geometry is compiled in so
  it can't drift from the laser-cut plate at runtime.
- **One client at a time.** A second connection replaces the first, so a Pi that
  crashed and reconnected isn't locked out by its own dead socket.
- **The hall-sensor quadrants on the PCB are unused.** The protocol and firmware
  have room for them; nothing depends on them existing.

---

## 9. Running it

With no hardware:

```bash
cd pi && python3 -m venv .venv && . .venv/bin/activate && pip install -e '.[server,dev]'
cd ../dashboard && npm install && npm run build
cd ../pi && python -m chessboard.server --simulate --time-scale 20
# → http://localhost:8000
```

With the board: put WiFi credentials in `firmware/chessboard_fw/config.h`, flash
it, then `python -m chessboard.server --host chessboard.local`, set the origin,
and check calibration with **Board → park the head over a square**.

Full instructions in [`README.md`](README.md); the motion design and all the
derived numbers in [`docs/MOTION.md`](docs/MOTION.md); the wire format in
[`docs/PROTOCOL.md`](docs/PROTOCOL.md).
