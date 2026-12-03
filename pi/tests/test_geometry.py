"""Cell coordinates, the margin ring, and retreat directions."""

import math

import pytest

from chessboard.config import Geometry
from chessboard.geometry import (
    BoardMap, Cell, describe, graveyard_slots, margin_ring, square_cell,
)


def test_square_names_round_trip():
    for name in ("a1", "e4", "h8", "d5"):
        assert Cell.from_square_name(name).label() == name


@pytest.mark.parametrize("bad", ["", "i1", "a9", "a0", "aa", "e", "e44"])
def test_bad_square_names_rejected(bad):
    with pytest.raises(ValueError):
        Cell.from_square_name(bad)


def test_cell_centres_match_the_laser_file(cfg):
    """a1 is the origin; 40 mm pitch and h8 at 280 mm -- from Chessboard.svg.

    The pitch and the span are what the laser file fixes. Where the whole grid
    sits is fixed by the operator, who sets the origin on a1 itself, so a1 is
    (0, 0) until calibration measures otherwise.
    """
    bm = BoardMap(cfg.geometry)
    assert bm.center(Cell.from_square_name("a1")) == (0.0, 0.0)
    assert bm.center(Cell.from_square_name("h8")) == (280.0, 280.0)
    assert bm.center(Cell.from_square_name("b1")) == (40.0, 0.0)
    assert bm.board_center() == (140.0, 140.0)


def test_the_off_board_ring_is_reachable_below_the_origin(cfg):
    """The ring sits at -40 mm, so the envelope has to go negative.

    This is the constraint that comes with putting the origin on a1 rather
    than on a corner of the frame: a floor of zero would silently put the
    whole graveyard out of reach.
    """
    geo = cfg.geometry
    assert geo.x_min_mm <= -geo.square_mm
    assert BoardMap(geo).unreachable() == []


def test_margin_ring_cells_are_off_board_and_reachable(cfg):
    bm = BoardMap(cfg.geometry)
    ring = margin_ring(cfg.geometry)
    assert ring, "a one-ring board should have margin cells"
    for cell in ring:
        assert not cell.is_square
        assert bm.contains(cell)
        assert bm.in_envelope(*bm.center(cell))
    # The ring is the 10x10 extended grid minus the 64 squares.
    assert len(ring) == 10 * 10 - 64


def test_every_cell_is_inside_the_travel_envelope(cfg):
    assert BoardMap(cfg.geometry).unreachable() == []


def test_graveyard_heaps_do_not_overlap_and_are_big_enough(cfg):
    slots = graveyard_slots(cfg.geometry)
    assert not set(slots["white"]) & set(slots["black"])
    # At most 15 pieces of one colour can ever be captured.
    assert len(slots["white"]) >= 15
    assert len(slots["black"]) >= 15


def test_graveyard_fills_from_the_outside_in(cfg):
    """Early slots should be further from the middle of a ring lane."""
    white = graveyard_slots(cfg.geometry)["white"]
    first, last = white[0], white[len(white) // 2]
    def middleness(cell):
        return min(abs(cell.file - 3.5), abs(cell.rank - 3.5))
    assert middleness(first) >= middleness(last)


def test_every_cell_gets_a_retreat_that_stays_in_bounds(cfg):
    bm = BoardMap(cfg.geometry)
    for cell in bm.cells():
        cx, cy = bm.center(cell)
        rx, ry = bm.retreat_offset(cell)
        assert (rx, ry) != (0.0, 0.0), f"{cell} got no retreat"
        assert bm.in_envelope(cx + rx, cy + ry), f"{cell} retreats out of bounds"


def test_retreat_points_away_from_the_centre_where_it_can(cfg):
    """Outward, as long as outward stays under a tile.

    For the squares in the middle it always does. For an edge square it does
    not -- outward from a1 is off the board towards the frame -- and there
    staying under a tile wins, because the end of the travel is what breaks a
    motor.
    """
    bm = BoardMap(cfg.geometry)
    bx, by = bm.board_center()
    inner = [c for c in bm.cells()
             if c.is_square and 1 <= c.file <= 6 and 1 <= c.rank <= 6]
    for cell in inner:
        cx, cy = bm.center(cell)
        rx, ry = bm.retreat_offset(cell)
        before = math.dist((cx, cy), (bx, by))
        after = math.dist((cx + rx, cy + ry), (bx, by))
        assert after >= before - 1e-6, f"{cell} retreated toward the centre"


def test_retreat_clears_the_piece_it_just_set_down(cfg):
    """The head must end at least a piece-radius away from the drop point."""
    bm = BoardMap(cfg.geometry)
    clearance = cfg.geometry.piece_diameter_mm / 2
    for cell in bm.cells():
        rx, ry = bm.retreat_offset(cell)
        assert math.hypot(rx, ry) > clearance


def test_centre_line_travel_clears_neighbouring_pieces(cfg):
    """The geometry has to actually work for 22 mm pieces on a 40 mm pitch."""
    assert cfg.geometry.clearance_mm() > 0, (
        "diagonal travel would clip pieces on adjacent squares"
    )


def test_describe_reports_the_setup(cfg):
    info = describe(cfg.geometry)
    assert info["square_mm"] == 40.0
    assert info["unreachable_cells"] == []
    assert info["diagonal_clearance_mm"] > 0


# ------------------------------------------------- retreating clear of pieces


def _neighbour_landed_on(bm, cell, offset):
    """Which cell the magnet ends up over after retreating by offset."""
    cx, cy = bm.center(cell)
    tx, ty = cx + offset[0], cy + offset[1]
    best = None
    for candidate in bm.cells():
        px, py = bm.center(candidate)
        d = (px - tx) ** 2 + (py - ty) ** 2
        if best is None or d < best[0]:
            best = (d, candidate)
    return best[1]


def test_a_retreat_does_not_park_on_a_neighbouring_piece(cfg):
    """The magnet must not end up sitting on another piece."""
    bm = BoardMap(cfg.geometry)
    cell = Cell.from_square_name("d4")
    # Crowd every square around d4 except one, and check it picks that one.
    free = Cell.from_square_name("c5")
    crowd = {
        Cell(cell.file + dx, cell.rank + dy)
        for dx in (-1, 0, 1) for dy in (-1, 0, 1)
        if not (dx == 0 and dy == 0)
    } - {free}
    offset = bm.retreat_offset(cell, crowd)
    assert _neighbour_landed_on(bm, cell, offset) == free


def test_a_retreat_from_the_middle_heads_outward_a_full_square(cfg):
    """Room on all sides: the full square away from the middle, as before."""
    bm = BoardMap(cfg.geometry)
    bx, by = bm.board_center()
    for name in ("d4", "e5", "c6", "f3"):
        cell = Cell.from_square_name(name)
        cx, cy = bm.center(cell)
        rx, ry = bm.retreat_offset(cell, set())
        assert math.isclose(math.hypot(rx, ry), cfg.geometry.retreat_scale_mm,
                            rel_tol=1e-3), name
        before = math.dist((cx, cy), (bx, by))
        after = math.dist((cx + rx, cy + ry), (bx, by))
        assert after > before, name


def test_a_retreat_from_a_fully_surrounded_piece_still_happens(cfg):
    """Boxed in on all eight sides, it must still get off the piece."""
    bm = BoardMap(cfg.geometry)
    cell = Cell.from_square_name("d4")
    crowd = {
        Cell(cell.file + dx, cell.rank + dy)
        for dx in (-1, 0, 1) for dy in (-1, 0, 1)
        if not (dx == 0 and dy == 0)
    }
    rx, ry = bm.retreat_offset(cell, crowd)
    assert (rx, ry) != (0.0, 0.0)
    assert bm.in_envelope(*[a + b for a, b in zip(bm.center(cell), (rx, ry))])


def test_a_retreat_never_leaves_the_playing_area(cfg):
    """Running into the end of the travel is what damages a motor."""
    bm = BoardMap(cfg.geometry)
    for cell in bm.cells():
        if not cell.is_square:
            continue
        cx, cy = bm.center(cell)
        # Worst case: hemmed in on every side, so it cannot take the easy way.
        crowd = {
            Cell(cell.file + dx, cell.rank + dy)
            for dx in (-1, 0, 1) for dy in (-1, 0, 1)
            if not (dx == 0 and dy == 0)
        }
        for occupied in (set(), crowd):
            rx, ry = bm.retreat_offset(cell, occupied)
            assert bm.under_tile(cx + rx, cy + ry), (cell, occupied and "crowded")


def test_a_retreat_from_a_corner_stays_on_the_board(cfg):
    """a1 at the start of a game: three neighbours taken, frame on two sides."""
    bm = BoardMap(cfg.geometry)
    cell = Cell.from_square_name("a1")
    cx, cy = bm.center(cell)
    taken = {Cell.from_square_name(n) for n in ("a2", "b1", "b2")}
    rx, ry = bm.retreat_offset(cell, taken)
    assert bm.under_tile(cx + rx, cy + ry)
    assert math.hypot(rx, ry) > 0.0


def test_a_retreat_beside_a_piece_stops_short_of_it(cfg):
    """Half a square when the landing spot is taken: between, not on top."""
    bm = BoardMap(cfg.geometry)
    cell = Cell.from_square_name("d4")
    crowd = {
        Cell(cell.file + dx, cell.rank + dy)
        for dx in (-1, 0, 1) for dy in (-1, 0, 1)
        if not (dx == 0 and dy == 0)
    }
    rx, ry = bm.retreat_offset(cell, crowd)
    # Clear of the piece it released, and short of every neighbour's centre.
    assert math.hypot(rx, ry) >= cfg.geometry.square_mm * 0.3
    cx, cy = bm.center(cell)
    for other in crowd:
        assert math.dist((cx + rx, cy + ry), bm.center(other)) > 10.0
