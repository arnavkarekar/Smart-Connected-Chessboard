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


def test_retreat_always_points_away_from_the_board_centre(cfg):
    bm = BoardMap(cfg.geometry)
    bx, by = bm.board_center()
    for cell in bm.cells():
        cx, cy = bm.center(cell)
        rx, ry = bm.retreat_offset(cell)
        assert (rx, ry) != (0.0, 0.0), f"{cell} got no retreat"
        assert bm.in_envelope(cx + rx, cy + ry), f"{cell} retreats out of bounds"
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


def test_a_retreat_still_heads_outward_when_nothing_is_near(cfg):
    """With the board empty it behaves as it always did: away from the middle."""
    bm = BoardMap(cfg.geometry)
    for name in ("a1", "h1", "a8", "h8"):
        cell = Cell.from_square_name(name)
        cx, cy = bm.center(cell)
        bx, by = bm.board_center()
        rx, ry = bm.retreat_offset(cell, set())
        # The retreat must increase the distance from the board centre.
        before = (cx - bx) ** 2 + (cy - by) ** 2
        after = (cx + rx - bx) ** 2 + (cy + ry - by) ** 2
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
