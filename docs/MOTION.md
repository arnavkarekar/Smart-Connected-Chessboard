# How pieces move

## The hard rule

**A carried piece only ever travels along the centre lines of the tiles.** Every
leg of every route runs from one cell centre to another along a rank, a file, or
an exact 45° diagonal. The head never drives down the gap between two tiles.

Everything below follows from that.

## Geometry, from your own files

All of it is derived from `03 Fabrication/Laser Cutting/Chessboard.svg` and the
bench sketches, and all of it lives in `pi/chessboard/config.py` and
`firmware/chessboard_fw/config.h`.

| | |
| --- | --- |
| Square pitch | **40 mm** (SVG: 40 mm rects at x = 62, 102, … 342) |
| Playing area | 320 × 320 mm at 62…382 mm on a 444 mm plate |
| a1 centre | **(0, 0)** — a1 *is* the origin; it sits 82 mm in from the plate corner |
| h8 centre | (362, 362) mm |
| Margin | 62 mm on each side — wider than one square |
| Steps/mm | 200 × 16 ÷ (20 × 2) = **80** |
| One square | 3200 microsteps |

Because the margin is wider than a square, the grid extends by exactly **one
off-board ring** at the same 40 mm pitch. Cell indices run −1…8 and their
centres sit at 42, 82, 122 … 402 mm. The ring's cells still fall inside the
plate, so the gantry can reach every one of them.

The ring is used for two things: the **graveyard** (captured pieces) and
**parking** a piece that is in the way.

## Clearance

A 22 mm piece base on a 40 mm pitch, travelling centre to centre:

* along a rank or file, it passes a neighbouring piece at 40 mm — 18 mm of gap
* on a diagonal, at 40 / √2 = 28.3 mm — **6.3 mm of gap**

The diagonal is the tight one. `Geometry.clearance_mm()` computes it and the
dashboard shows it, so if you print fatter bases you will see it go negative
before you find out the hard way.

## Routing

Path-finding is a Dijkstra search over the 10 × 10 extended grid, where a node is
a cell and an **edge is a straight slide of any length** in one of the eight
directions. Cost is distance, plus a penalty per 90° turn so straight wins ties,
plus a large penalty per occupied cell crossed.

* **A sliding piece** is one leg. Chess rules already guarantee the squares in
  between are empty, so a rook, bishop or queen move is a single straight run.
* **A knight** is two legs — `e4 → e5 → f6`. There are two such L-routes and the
  search takes whichever is clear.
* **When neither is clear**, the search still returns the cheapest route and
  reports exactly which pieces are in the way.

Ordinary moves stay on the 64 squares. The margin ring is only opened up for
journeys that start or end off the board, and for castling. (It *can* route
ordinary moves around the outside — set `use_margin_for_routing` — but those
routes are long, slow, and run through where captured pieces sit.)

### Getting out of the way

When a route has blockers, the planner:

1. picks a park cell for each blocker — off-board ring preferred, and only
   accepted if the route *there* and the route *back* are both completely clear;
2. carries the blocker there;
3. re-routes and runs the real move, now unobstructed;
4. carries each blocker back, last one out first.

`Ng1-f3` from the opening position is the canonical case:

```
[clear the way]  move Pg2 aside to <8,1>     g2 → h3 → <8,1>
[move]           Ng1-f3                      g1 → g2 → f3
[put back]       put P back on g2            <8,1> → h3 → g2
```

15 segments, ~30 s, 323 mm carried.

The limits are `max_evacuations` (default 3) and a recursion depth of 1 — a
piece that is clearing the way does not get its own pieces cleared out of the
way. If a move cannot be made within those, the Pi refuses it and says why
rather than taking a guess with the motors.

## The special cases

| Move | What the board does |
| --- | --- |
| **Capture** | The taken piece goes to a graveyard slot *first*, so the destination is empty when the mover arrives. |
| **En passant** | Same, but the pawn removed is the one beside the destination, not on it. |
| **Castling** | **Rook first** (its rank is guaranteed clear), then the king, routed around the rook — through the off-board ring when the second rank is occupied. Neither piece is ever carried over the other. |
| **Promotion** | The pawn goes to the graveyard and a piece of the right type is brought back from it. If none has been captured there is nothing to bring, so the plan pauses and asks you to place one by hand. |

## Speeds

| | Steps/s | mm/s | When |
| --- | --- | --- | --- |
| **carry (1×)** | 1250 | 15.6 | Magnet on. The rate your bench sketch proved. |
| **travel (5×)** | 6250 | 78.1 | Magnet off, including the retreat after a release. |

The firmware clamps travel to carry whenever the magnet is on, so a mis-tagged
segment cannot throw a piece off the board.

### Releasing

A `release` segment is: magnet off → settle 150 ms → **retreat at travel speed,
clear of everything around the piece**. The retreat is one square long, so
whichever of the eight directions it takes, the magnet ends up over the
neighbouring cell — and if a piece is standing there, the magnet arrives on top
of it and can drag it when the next move starts.

Three things decide the direction, in this order.

**Stay under a tile.** The envelope is wider than the board — it has to be, or
the graveyard ring would be out of reach — but the far end of that travel is
where the carriage meets the frame, and running into the end of travel is what
damages a motor. The playing area is −20…300 mm inside an envelope of
−82…362 mm, so a retreat that stays under a tile keeps a wide margin on every
side. This outranks everything else.

**Keep off other pieces.** Where the neighbour is occupied the retreat stops
half way instead, between the two, touching neither.

**Then go as far as it can, outward.** With room on all sides that is the full
square away from the middle of the board: what it has always done, and still
the best place to wait. Boxed in on all eight sides it still retreats, because
getting off the piece matters more than where it goes.

From a1 with a2, b1 and b2 occupied that comes out as (−14.1, −14.1): half a
square, still under a1's own tile. From d4 with room it is the full
(−28.3, −28.3). Across every square on the board, empty and crowded, no retreat
comes within 68 mm of a travel limit.

A release in the **graveyard** is the one case that cannot stay under a tile,
because the graveyard is not under the board. Those retreats run inward, toward
the playing area and away from the frame.

### Waiting between moves

Once a move is committed the head is sent to the nearest free **square**, not
out to the ring. Waiting on an occupied square is the one choice with
consequences — the magnet sits over a piece, and if it is energised by accident
that piece moves when nobody asked it to — but the ring is no answer, because
the ring is at the outer end of the travel. An empty square is clear of pieces
and leaves a wide margin from the limits, so during a game the head never
leaves the board.

a1 is kept out of it even when empty: it is where the origin gets set, and
finding the head sat on it is exactly the thing that makes you wonder whether
the board is where it thinks it is.

Parking happens **after** the move is committed and cannot fail it. The pieces
have already moved by the time it runs, so a park that cannot complete — board
busy, link dropped — must not turn a move that physically happened into a
rejected one. It is tidying, not part of the move.

### Moving a piece out of the way

A piece blocking a route is carried aside and put back afterwards. It goes to a
nearby **square** too (`routing.prefer_margin_parking`, off by default) rather
than making the trip out to the ring and back — shorter, and it keeps the head
over the board. Captures still go to the ring; that is where the graveyard is.

The spot is only accepted if the route out **and the route home** are clear,
and the route home is checked against the board as it will be when the piece
goes home: by then the piece this is all for has left its square and is
standing on its destination. Checking against the board as it is now reads one
square as blocked that will be clear and, worse, one as clear that will be
blocked — which fails the move late, after the gantry has already carried
things around.

## CoreXY

Verified by hand on the bench and preserved exactly:

```
+Y  forward    A forward,  B backward
-Y  backward   A backward, B forward
-X  left       A forward,  B forward
+X  right      A backward, B backward
```

which is

```
dA = ( dY - dX) × steps/mm
dB = (-dY - dX) × steps/mm
```

and inverts to `X = -(A+B) / 2·steps_per_mm`, `Y = (A-B) / 2·steps_per_mm`.

Moves are interpolated with Bresenham on the two motors: the one with further to
go steps every tick, the other in proportion. The *cartesian* speed is what gets
held constant, so the step rate is computed from the head's distance, not the
motor's. A 45° diagonal therefore needs √2 times the step rate of an axis move —
at 5× that is about 8840 steps/s, which `MAX_STEP_RATE` (12000) leaves room for.
Acceleration is the same symmetric trapezoid as your bench sketch:
312 steps/s → target over 800 steps, and back down.

## Homing

The PCB has `/X_ENDSTOP` (J2.18) and `/Y_ENDSTOP` (J2.10), but the GPIO numbers
in `config.h` are **inferred** from the DevKitC-1 header order — the one anchor
is J2.9 = GPIO39, which the magnet net confirms. So `ENABLE_HOMING` ships **off**.

Until you have checked those two pins with a meter, home the board the safe way:
send `release` to drop the motors, slide the head onto the centre of a1 by hand
and press **Set origin here** on the Board page (or send `set_origin`). It is as
accurate as an endstop and cannot crash the gantry into a rail.

The origin goes on **a1, not a corner of the frame**. A square you can see is
the one place zero can be put exactly; a corner of the travel corresponds to
nothing on the plate. The cost is that travel towards the home corner is
negative -- the off-board ring sits at -40 mm -- which is why the envelope runs
-82..362 rather than 0..444. A floor of zero would refuse every cell of the
graveyard.

Because the origin is wherever you put it, the travel envelope is measured from
there too: an origin set in the wrong place offsets every limit check by the
same amount. It is step 1 of the Board page's **Calibration** panel for that
reason, and the rest of the panel assumes it has been done.

Everything else the Pi needs comes from the four corner squares. Driving the
head over the centres of a1, h1, a8 and h8 and recording each one gives the
origin, the pitch on both axes and the plate's rotation, which is more than the
geometry here models: one pitch is stored, and a disagreement between the axes
or a rotation is reported instead, because both are faults to fix on the frame
rather than numbers to absorb. The pitch is judged against the pitch the plate
was cut at -- the firmware reports its compiled-in value -- so a measured pitch
that disagrees points at steps/mm, not at the plate.

Note that the bench magnet-reverse mod uses GPIO40, which by that same header
ordering is J2.8 — unassigned on the PCB, and not either endstop.
