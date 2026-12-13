# Smart Connected Chessboard

A chessboard that moves its own pieces. An electromagnet on a CoreXY gantry
runs underneath a 444 × 444 mm acrylic board and drags magnet-loaded pieces from
square to square. You enter a move in the browser; the board plays it, and plays
the engine's reply back at you.

MTDE 289 prototyping project. Live code:
[arnavkarekar/Smart-Connected-Chessboard](https://github.com/arnavkarekar/Smart-Connected-Chessboard)

<p align="center">
  <img src="04%20Media/Photos/board-and-gantry.jpg" width="47%" alt="The assembled board: printed pieces on the engraved acrylic top, CoreXY belts and the carriage below">
  <img src="04%20Media/Photos/board-with-dashboard.jpg" width="47%" alt="The board next to the laptop running the dashboard, magnet head visible under the squares">
</p>

## How it works

Three pieces, one job each. The game only advances when the hardware confirms
the pieces actually moved — there are no piece sensors, so the board's `done`
reply is the only truth about whether a move happened.

![How a move gets from the dashboard to the board](01%20Software/Final%20Chessboard%20Software/docs/images/architecture.svg)

## How pieces move

A carried piece only ever travels along the **centre lines of the squares** —
rank, file or exact diagonal, centre to centre, never down the gap between two
squares. When a piece is in the way, the Pi moves it aside and puts it back.

| Blocked knight | Capture | Castling |
| :---: | :---: | :---: |
| ![Nf3: the g2 pawn steps aside, the knight moves, the pawn goes back](01%20Software/Final%20Chessboard%20Software/docs/images/route-knight.svg) | ![exd5: the captured pawn goes to the graveyard first](01%20Software/Final%20Chessboard%20Software/docs/images/route-capture.svg) | ![O-O: rook first, then the king goes around through the off-board ring](01%20Software/Final%20Chessboard%20Software/docs/images/route-castle.svg) |

The 62 mm margin around the squares is wider than one square, so the software
treats it as an extra ring of cells: captured pieces wait there, blockers park
there, and the king uses it to castle around its rook.

![Board geometry: 40 mm squares, a1 as origin, graveyard ring](01%20Software/Final%20Chessboard%20Software/docs/images/board-geometry.svg)

## See it running

<p align="center">
  <img src="04%20Media/Clips/dashboard-live-view.gif" width="33%" alt="The dashboard's live gantry view: the head travelling square to square, the magnet switching on, the planned route drawn ahead of it">
  <img src="04%20Media/Clips/dashboard-demo.gif" width="33%" alt="The physical board with the dashboard driving it">
</p>

**Left:** the dashboard's live view of the gantry during a game — the head
travelling square to square, the magnet chip flipping between `magnet off` and
`magnet on`, and the route it is about to take drawn ahead of it. The orange
and teal legs are a blocker being parked and restored, which is how the planner
gets a piece past another one. **Right:** the physical board, with the
dashboard beside it.

The full-length clips, about 25 seconds each, are kept on disk in
`04 Media/Videos/` and deliberately left out of the repo.

## The dashboard

Four pages, served by the Pi. These are the real thing, running against the
built-in virtual board.

| | |
| :-- | :-- |
| ![The Play page](04%20Media/Screenshots/dashboard-play.jpg) | ![The Board page](04%20Media/Screenshots/dashboard-board.jpg) |
| **Play** — enter a move by dragging or typing; the engine answers. Caught here mid-carry, with `Moving: Bc5 · 3/4` under the board. | **Board** — the connection, the calibration routine, and the live plan view. The virtual-board switch is what makes it all run with no hardware. |
| ![The Sandbox page](04%20Media/Screenshots/dashboard-sandbox.jpg) | ![The Settings page](04%20Media/Screenshots/dashboard-settings.jpg) |
| **Sandbox** — send any piece to any square, no rules and no turns. For testing the mechanism rather than playing. | **Settings** — where the Pi is, how the board looks, and the FEN box for telling the Pi what it is actually looking at after a piece gets knocked over. |

## What's in this folder

```
01 Software/      the code
02 Electronics/   the boards
03 Fabrication/   the things that get cut and printed
04 Media/         photos and videos
```

### 01 Software

| Folder | What it is |
| --- | --- |
| `Final Chessboard Software/` | **The live code — this is the one to edit.** `firmware/` (ESP32-S3), `pi/` (Python: rules, routing, board link, API), `dashboard/` (React + Vite), `docs/`. Its own git repo, 159 passing tests. Start at its [`README.md`](01%20Software/Final%20Chessboard%20Software/README.md); [`summary.md`](01%20Software/Final%20Chessboard%20Software/summary.md) records where every number came from. |
| `Earlier Work/Chessboard Software/` | The original `chess_tracker` rules engine, copied unchanged into `Final Chessboard Software/pi/chess_tracker/`. Also holds `working_code.txt`, the verified bench sketch. |
| `Earlier Work/chessboard-cloud-dashboard/` | The first, fully-mocked React dashboard. The live dashboard copies its look and UI kit but is a separate app. |
| `Earlier Work/pcb-software/` | Arduino bench sketches (`magnet_move_test`, `magnet_toggle`). Source of truth for pin assignments, CoreXY direction mapping and step rates. |

Everything under `Earlier Work/` is reference: read it, don't edit it.

It runs with no hardware at all — there is a virtual board that speaks the same
protocol at the same millimetres per second:

```bash
cd "01 Software/Final Chessboard Software/pi"
. .venv/bin/activate          # already built; or: python3 -m venv .venv && pip install -e '.[server,dev]'
python -m chessboard.server   # → http://localhost:8000
```

### 02 Electronics

- `KiCad/` — `controller` (the ESP32-S3 motor and magnet controller: schematic,
  PCB, 3D step, footprints, dated backups) and `sensor_4x4`.
- `Gerbers/` — `gerbers_sensor4x4.zip`, the fab output for the 4 × 4 sensor board.

### 03 Fabrication

- `Laser Cutting/` — the 444 × 444 mm acrylic plates, 1 user unit = 1 mm.
  `Chessboard.svg` is the geometry every board constant in the software is
  derived from: 8 × 8 of 40 mm squares, a1 centre at (82, 82) mm.
  `Chessboard_Top_RPS.svg` engraves the squares and cuts holes plus outline;
  `Chessboard_Bottom_RPS.svg` cuts only. The `Holes*` files are the
  mounting-hole variants — top, bottom, flipped, rotated 180° — plus a DXF.
- `Chess Pieces/` — printable pieces, STL and 3MF, cut for 12 × 3 mm hex
  magnets, with a no-magnet variant.

### 04 Media

- `Clips/` — the looping GIFs shown above. `dashboard-live-view.gif` is the
  real UI captured while the virtual gantry played a game; the other two are
  cut from the videos below.
- `Screenshots/` — the four dashboard pages, captured from the running app.
- `Videos/` — the full-length clips they were cut from, 25 seconds each and
  33 MB together, with the audio stripped. **Not in the repo**: they live on
  disk only, so cloning stays cheap.
- `Photos/` — three stills: the board and gantry, the board beside the running
  dashboard, and the dashboard itself.
- `README Diagrams/` — the archive the diagrams arrived in. Its contents are
  now unpacked and tracked in the repo at
  `01 Software/Final Chessboard Software/docs/images/`, so this folder is just
  the original drop and can go.

The diagrams on this page are the ones in the repo; they live with the code they
document rather than being copied here.

## Not in here

Left in the project folder because they belong to other coursework:
`3D Scanning/`, `Casting Project/`, `Cricut/`, `Laser engraver Project/`,
`Certificate/` (laser safety training) and `PCB/` (which now holds only an
unrelated paper). Note that `Cricut/Chessboard_Bottom_RPS.svg` is **not** a
chessboard file despite its name — its layers are `1-white-base` and friends, so
it is one of the sticker cuts.
