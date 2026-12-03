"""Route finding, and the rule that routes only ever follow centre lines."""

import dataclasses

import pytest

from chessboard.config import Geometry, Routing
from chessboard.geometry import BoardMap, Cell
from chessboard.router import Leg, find_route, plan_route, straight_route

S = Cell.from_square_name


@pytest.fixture
def bm(cfg):
    return BoardMap(cfg.geometry)


@pytest.fixture
def routing(cfg):
    return cfg.routing


@pytest.fixture
def opening():
    """Occupied squares in the starting position."""
    return {S(f + n) for n in "1278" for f in "abcdefgh"}


def assert_centre_line(route):
    """Every leg must run along a rank, a file, or an exact diagonal."""
    for leg in route.legs:
        df = leg.end.file - leg.start.file
        dr = leg.end.rank - leg.start.rank
        assert (df == 0) or (dr == 0) or (abs(df) == abs(dr)), (
            f"leg {leg.start.label()}->{leg.end.label()} is not a centre line"
        )


def test_a_slide_is_one_leg(bm, routing, opening):
    route = plan_route(bm, S("f1"), S("c4"),
                       (opening - {S("e2")}) | {S("e4")}, routing)
    assert route is not None and route.is_clear
    assert route.waypoints == [S("f1"), S("c4")]
    assert_centre_line(route)


def test_a_knight_needs_two_legs_and_stays_on_centre_lines(bm, routing):
    route = plan_route(bm, S("e4"), S("f6"), {S("e4")}, routing)
    assert route is not None and route.is_clear
    assert len(route.legs) == 2
    assert_centre_line(route)


def test_a_blocked_knight_reports_what_is_in_the_way(bm, routing, opening):
    """Ng1-f3 in the opening: the g2 pawn is the only thing stopping it."""
    route = plan_route(bm, S("g1"), S("f3"), opening, routing)
    assert route is not None
    assert route.blockers == [S("g2")]
    assert route.waypoints == [S("g1"), S("g3"), S("f3")]
    assert_centre_line(route)


def test_ordinary_moves_stay_on_the_board(bm, routing, opening):
    """The margin ring is for the graveyard, not for detours."""
    route = plan_route(bm, S("g1"), S("f3"), opening, routing)
    assert all(c.is_square for c in route.waypoints)


def test_margin_routing_can_be_turned_on(bm, routing, opening):
    loose = dataclasses.replace(routing, use_margin_for_routing=True)
    route = plan_route(bm, S("g1"), S("f3"), opening, loose)
    assert route is not None and route.is_clear
    assert any(not c.is_square for c in route.waypoints)
    assert_centre_line(route)


def test_strict_mode_refuses_rather_than_evacuating(bm, routing, opening):
    strict = dataclasses.replace(routing, strategy="route")
    assert plan_route(bm, S("g1"), S("f3"), opening, strict) is None


def test_a_capture_can_always_reach_the_graveyard(bm, routing, opening):
    route = plan_route(bm, S("h1"), Cell(8, 0), opening, routing)
    assert route is not None and route.is_clear
    assert_centre_line(route)


def test_a_route_never_stops_on_an_occupied_cell(bm, routing, opening):
    route = plan_route(bm, S("g1"), S("f3"), opening, routing)
    for waypoint in route.waypoints[1:-1]:
        assert waypoint not in opening


def test_leg_reports_the_cells_it_crosses():
    leg = Leg(S("a1"), S("d4"))
    assert leg.direction == (1, 1)
    assert leg.steps == 3
    assert [c.label() for c in leg.cells()] == ["b2", "c3", "d4"]


def test_straight_route_rejects_a_knight_shape():
    assert straight_route(S("g1"), S("f3"), 40.0) is None
    assert straight_route(S("a1"), S("a8"), 40.0) is not None


def test_same_cell_is_a_zero_length_route(bm, routing):
    route = plan_route(bm, S("e4"), S("e4"), set(), routing)
    assert route is not None and route.waypoints == [S("e4")]


def test_route_outside_the_grid_is_refused(bm, routing):
    assert find_route(bm, S("a1"), Cell(99, 99), set(), routing) is None
