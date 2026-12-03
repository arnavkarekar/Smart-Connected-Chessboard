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

The board has no piece sensors, so two things follow and the whole design hangs
off them:

1. **You enter every move.** Drag it on the dashboard or type it. The Pi keeps
   the position.
2. **The game only advances when the board says the pieces actually moved.** A
   move is validated, planned into segments, run, and committed *only* after the
   board answers `done ok:true`. A stall, a dropped connection or a tripped
   endstop all mean the move is rejected and the position stays as it was.

The board physically moves **both sides** — yours and the engine's.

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

   1. **Set home.** Homing ships disabled (see `docs/MOTION.md`), so push the
      head into the home corner by hand and press *Set home here*. The firmware
      refuses every move with `E_NOT_HOMED` until this is done, and it is
      needed again after each power-up.
   2. **Drive to each corner.** Turn on *Arrow keys* and drive the head over
      the centre of a1, h1, a8 and h8 in turn, recording each one. Step sizes
      run from 40 mm down to 0.5 mm; use the small ones for the last
      millimetre. Then *Apply all four*.
   3. **Piece base.** Calipers on a real base. It does not affect motion — it
      drives the diagonal clearance figure, which goes negative before a
      carried piece starts clipping its neighbours.

   Four corner centres are enough to fix where a1 is, the pitch along each
   axis, and how far the plate is rotated relative to the gantry. The fit is
   applied and written to the Pi's `config.json`, so it survives a restart.

   The panel reports three things it will not silently absorb, because each is
   a mechanical fault rather than a number:

   * a **measured pitch** that differs from the plate's — that is the gantry's
     scale, so fix steps/mm in `firmware/chessboard_fw/config.h` and reflash;
   * a **rotated plate** — square it up on the frame;
   * **corners that do not sit on one grid** — one was not over its centre, so
     record them again.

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
cd pi && python -m pytest        # 124 tests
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
`Chessboard Laser Engraving/Chessboard.svg`; the pins come from
`KICAD Files/controller/controller.kicad_pcb`; the CoreXY direction mapping,
step rates, microstepping and ramp come from `Chessboard Software/working_code.txt`
and the sketches in `pcb-software/`. The rules engine is your own
`chess_tracker`, copied in unchanged.

The one thing that is inferred rather than read off a file is the two endstop
GPIO numbers, which is exactly why homing ships disabled.
