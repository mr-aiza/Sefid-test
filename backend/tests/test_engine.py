from shapely.geometry import box

from app.main import FLOOR, STAGE, BRIDAL, SolveRequest, _solve


def _geom(item):
    return box(item["x"], item["y"], item["x"] + item["w"], item["y"] + item["h"])


def test_solver_keeps_required_vip_tables_and_requested_special_tables():
    result = _solve(SolveRequest(
        guests=234,
        round_capacity=9,
        donuts=1,
        donut_capacity=16,
        rectangles=1,
        rect_capacity=10,
        variant=2,
        time_limit_seconds=5,
    ))

    assert result["valid"] is True
    assert len([x for x in result["items"] if x["type"] == "vip"]) == 2
    assert len([x for x in result["items"] if x["type"] == "donut"]) == 1
    assert len([x for x in result["items"] if x["type"] == "rect"]) == 1
    assert all(FLOOR.covers(_geom(x)) for x in result["items"])
    assert all(not _geom(x).buffer(6).intersects(STAGE) for x in result["items"])
    assert all(not _geom(x).buffer(4).intersects(BRIDAL) for x in result["items"])


def test_solver_never_places_tables_on_top_of_each_other():
    result = _solve(SolveRequest(
        guests=190,
        round_capacity=10,
        donuts=1,
        donut_capacity=16,
        rectangles=0,
        variant=1,
        time_limit_seconds=5,
    ))

    assert result["valid"] is True
    items = result["items"]
    for i, item in enumerate(items):
        for other in items[i + 1:]:
            if item["type"] == "vip" and other["type"] == "vip":
                continue  # The two fixed VIP tables intentionally meet edge-to-edge.
            assert not _geom(item).buffer(1.5).intersects(_geom(other).buffer(1.5))


def test_solver_returns_fixed_vip_coordinates():
    result = _solve(SolveRequest(
        guests=120,
        round_capacity=10,
        donuts=0,
        rectangles=0,
        variant=0,
        time_limit_seconds=5,
    ))

    vip = [x for x in result["items"] if x["type"] == "vip"]
    assert [(x["x"], x["y"], x["w"], x["h"]) for x in vip] == [
        (315, 405, 150, 67.5),
        (315, 472.5, 150, 67.5),
    ]
