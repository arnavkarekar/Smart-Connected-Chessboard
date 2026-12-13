# Final Chessboard Software

Software for the magnetic chessboard: an ESP32-S3 driving a CoreXY gantry and an
electromagnet, a Raspberry Pi that decides what to move and where, and a web
dashboard you play on.

Three pieces, one job each:

```
dashboard/   React + Vite. You enter the moves; it shows the gantry live.
     │  HTTP + WebSocket
pi/          Python. Rules, path planning, the board link, the API.
     │  TCP, newline JSON, port 3232
firmware/    ESP32-S3. Steps motors and switches a magnet. Knows no chess.
```

![How a move gets from the dashboard to the board](docs/images/architecture.svg)

The board has no piece sensors, so two things follow and the whole design hangs
off them:

1. **You enter every move.** Drag it on the dashboard or type it. The Pi keeps
   the position.
2. **The game only advances when the board says the pieces actually moved.** A
   move is validated, planned into segments, run, and committed *only* after the
   board answers `done ok:true`. A stall, a dropped connection or a tripped
   endstop all mean the move is rejected and the position stays as it was.

The board physically moves **both sides** — yours and the engine's.

## How pieces are moved

Every piece is carried by a magnet under the board, and every carry runs along
square centres, never between squares. When something is in the way, the Pi
moves it aside and puts it back. These routes come straight from
`pi/chessboard/planner.py`:

| Blocked knight | Capture | Castling |
| :---: | :---: | :---: |
| ![Nf3: the g2 pawn steps aside, the knight moves, the pawn goes back](docs/images/route-knight.svg) | ![exd5: the captured pawn goes to the graveyard first](docs/images/route-capture.svg) | ![O-O: rook first, then the king goes around through the off-board ring](docs/images/route-castle.svg) |

The 62 mm margin around the squares is wider than one square, so the software
treats it as one extra ring of cells. Captured pieces wait there, blockers are
parked there, and the king uses it to castle around its rook.

![Board geometry: 40 mm squares, a1 as origin, graveyard ring](docs/images/board-geometry.svg)

## Running it with no hardware

Everything works against a built-in virtual board that speaks the same protocol,
moves at the same millimetres per second, and emits the same events.

```bash
cd pi
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[server,dev]'

cd ../dashboard && npm install && npm run build

cd ../pi && python -m chessboard.server --simulate
# → http://localhost:8000
```

`--time-scale 20` runs the virtual gantry twenty times faster, which is a lot
less tedious when a real move takes 30 seconds.

For frontend work, run the two separately — Vite proxies `/api` and `/ws` to
port 8000, so no CORS and nothing to configure:

```bash
cd pi        && python -m chessboard.server --simulate --time-scale 20
cd dashboard && npm run dev     # → http://localhost:5173
```

## Running it with the real board

1. Put your WiFi credentials in `firmware/chessboard_fw/config.h`. Leave them
   empty and the board brings up an access point called `chessboard` instead.
2. Flash it:
   ```bash
   arduino-cli lib install ArduinoJson@7.2.0
   arduino-cli compile --fqbn esp32:esp32:esp32s3 firmware/chessboard_fw
   arduino-cli upload  --fqbn esp32:esp32:esp32s3 -p /dev/ttyACM0 firmware/chessboard_fw
   ```
   The serial console prints the IP it got.
3. Start the Pi against it:
   ```bash
   python -m chessboard.server --host chessboard.local
   ```
   or connect from the dashboard's **Board** page.
4. **Calibrate**, on the **Board** page's *Calibration* panel.

   1. **Put the origin on a1.** Press *Release motors*, slide the head by hand
      until the magnet sits in the middle of a1, and press *Set origin here*.
      That spot becomes a1 and the board's zero. Needed again after every
      power-up; the firmware refuses to move until it is done.
   2. **Record the four corners.** Turn on *Arrow keys* and drive the head over
      the centre of a1, h1, a8 and h8 in turn, recording each. Steps run from
      40 mm down to 0.5 mm. Then *Apply all four*.
   3. **Check it.** Send the head to a few squares and watch where it lands.
   4. **Piece base.** Calipers on a real base. It does not affect motion — it
      drives the diagonal clearance figure, which goes negative before a
      carried piece starts clipping its neighbours.

   The origin goes on **a1 rather than a corner of the frame** because a square
   you can see is the one place zero can be put exactly. The consequence is
   that travel towards the home corner is **negative**: the off-board ring that
   holds captured pieces sits at −40 mm, so the envelope runs −82…362 mm rather
   than 0…444. A floor of zero would put the whole graveyard out of reach.

   Four corner centres fix where a1 is, the pitch along each axis, and the
   plate's rotation. The fit is applied and written to the Pi's `config.json`.
   Three things are reported rather than silently absorbed, because each is a
   mechanical fault rather than a number:

   * a **measured pitch** that differs from the plate's — that is the gantry's
     scale, so fix steps/mm in `firmware/chessboard_fw/config.h` and reflash;
   * a **rotated plate** — square it up on the frame;
   * **corners that do not sit on one grid** — one was not over its centre.

## Sandbox

Move any piece to any square, rules ignored — for trying the mechanism out
rather than playing. It has its own page at **/sandbox**: drag a piece on the
board, or type two squares. Or:

```bash
curl -X POST localhost:8000/api/game/move-piece \
     -H 'content-type: application/json' -d '{"from": "a1", "to": "d5"}'
```

Either colour, as many times in a row as you like, no turn order and no
legality. Everything physical still applies: the route runs down the centre
lines, anything in the way is parked and put back, and a piece already on the
destination goes to the graveyard the same as a capture. The tracked position
is updated to match, so routing stays correct for whatever you do next. It is
not a game, so no history is kept and there is nothing to undo or export.

A sandbox position can be one the rules cannot reach — a king can be captured —
and chess.js refuses to load those at all. The board falls back to drawing the
pieces without them, so nothing crashes, but the check and legality readouts on
the Play page mean nothing until the position is reset.

## Confirming a move

With **Confirm moves** on (the default), dragging a piece puts it down where
you dropped it and asks at the top of the page. The piece stays there while you
decide — nothing is played until you press Confirm, and **Put it back** returns
it to where it came from. The real pieces do not move either way until the
board reports they did.

Anything else the board needs from you by hand appears in the same bar, in the
same place. That matters more than it sounds: while the board is waiting on a
prompt it holds the game, so every move you try afterwards is refused with
`awaiting_operator` until you answer it. It used to simply wait, for up to ten
minutes, which looked exactly like the game having seized up.

While a move runs, the piece being carried is drawn under the magnet and
follows the gantry across the board, engine moves included. It is driven by the
head position the board reports, not by a guess at how far along the plan ought
to be, so it shows where the machine actually is.

## Stopping it

The red **STOP** in the header works on every page and is never disabled,
including while a move is running — which is exactly when it is needed. The
board drops the magnet the instant it arrives rather than decelerating with a
piece in tow, so expect the piece to be left where it fell and the position to
need a **resync**.

## Command line

Useful without a browser, and the fastest way to check a plan:

```bash
python -m chessboard.cli plan Nf3          # show the segments, move nothing
python -m chessboard.cli --simulate play   # play a game in the terminal
python -m chessboard.cli --host 192.168.1.50 square e4
python -m chessboard.cli --host 192.168.1.50 move e4
python -m chessboard.cli geometry          # what it thinks the board is

python -m chessboard.simulator --port 3232 # virtual board as a real TCP server
```

## Layout

```
firmware/chessboard_fw/
  chessboard_fw.ino   WiFi, TCP server, command dispatch (core 0)
  motion.{h,cpp}      CoreXY stepping, magnet, limits, homing (core 1)
  config.h            every pin, dimension and speed
  fast_gpio.h         direct register writes — digitalWrite is too slow at 5×

pi/chessboard/
  config.py      physical numbers: pitch, step rates, speeds, limits
  geometry.py    the extended grid, millimetres, graveyard, retreat vectors
  router.py      centre-line path finding, and what is in the way
  planner.py     a chess move → a flat list of segments
  protocol.py    the wire format
  transport.py   TCP to the board, or loopback to the virtual one
  simulator.py   a virtual board that speaks the same protocol
  link.py        requests, replies, events, reconnects, "did it work?"
  engine.py      picks a move for the side you are not playing
  session.py     one game: validate, plan, run, commit only on success
  server.py      HTTP + WebSocket API
  cli.py         terminal control
pi/chess_tracker/  the rules engine, copied from "Chessboard Software"

dashboard/src/
  context/BoardContext.tsx   the one place that talks to the Pi
  services/api.ts            typed REST client
  components/board/          gantry view, plan view, jog pad, calibration, logs
  pages/Play.tsx             the game
  pages/Board.tsx            the machine
```

## Tests

```bash
cd pi && python -m pytest        # 159 tests
cd dashboard && npm run typecheck
arduino-cli compile --fqbn esp32:esp32:esp32s3 --warnings all firmware/chessboard_fw
```

The planner tests are the interesting ones: they plan **every legal move of 20
random full games** and assert the invariants on each — that a carried piece
only ever moves between cell centres along a rank, file or diagonal, that it is
never carried at travel speed, that nothing is targeted outside the envelope,
and that no plan ends holding a piece.

## Documentation

* [`docs/PROTOCOL.md`](docs/PROTOCOL.md) — the wire format, commands, events,
  error codes, and what happens when things break.
* [`docs/MOTION.md`](docs/MOTION.md) — geometry, clearances, the routing
  algorithm, the special cases, CoreXY, speeds and homing.

## Where the numbers came from

Nothing here is invented. Square pitch, origin and margin come from
`03 Fabrication/Laser Cutting/Chessboard.svg`; the pins come from
`02 Electronics/KiCad/controller/controller.kicad_pcb`; the CoreXY direction mapping,
step rates, microstepping and ramp come from `01 Software/Earlier Work/Chessboard Software/working_code.txt`
and the sketches in `01 Software/Earlier Work/pcb-software/`. The rules engine is your own
`chess_tracker`, copied in unchanged.

The one thing that is inferred rather than read off a file is the two endstop
GPIO numbers, which is exactly why homing ships disabled.
