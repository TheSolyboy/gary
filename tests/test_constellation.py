"""The maths behind the memory constellation: layout, braille, thinning, selection, camera."""

from __future__ import annotations

import json
import math
import time
from pathlib import Path

import pytest

from gary.cli import constellation
from gary.cli.constellation import (
    Camera,
    Canvas,
    cached_layout,
    clip_line,
    closest,
    degrees,
    dot_bit,
    layout,
    nearest,
    strongest,
    thin,
)
from gary.cli.memview import (
    DRAG,
    MOVE,
    PRESS,
    RELEASE,
    WHEEL_DOWN,
    WHEEL_UP,
    mouse,
)


def ring_graph(count: int) -> list[tuple[int, int, float, int]]:
    """Every memory linked to its next three, with weights and types that vary."""
    edges = []
    for a in range(count):
        for step in (1, 2, 7):
            b = (a + step) % count
            if a != b:
                edges.append((min(a, b), max(a, b), 0.7 + (a % 4) / 10, 1 << (a % 4)))
    return sorted(set(edges))


def flat(points: list[tuple[float, float]]) -> list[float]:
    return [value for point in points for value in point]


# layout ------------------------------------------------------------------------------------------


def test_the_layout_is_the_same_every_time_and_stays_in_the_circle():
    edges = ring_graph(200)
    first = layout(200, edges)
    assert first == layout(200, edges)  # seeded: the same bank looks the same each time
    assert len(first) == 200
    radii = [math.hypot(x, y) for x, y in first]
    assert max(radii) == pytest.approx(1.0) and all(r <= 1.0 + 1e-9 for r in radii)
    cx = sum(x for x, _ in first) / 200
    cy = sum(y for _, y in first) / 200
    assert abs(cx) < 1e-9 and abs(cy) < 1e-9
    assert len({(round(x, 6), round(y, 6)) for x, y in first}) == 200  # nobody on top of another


def test_the_layout_is_round_and_handles_the_small_cases():
    assert layout(0, []) == []
    assert layout(1, []) == [(0.0, 0.0)]
    two = layout(2, [(0, 1, 1.0, 1)])
    assert len(two) == 2 and two[0] != two[1]
    loose = layout(30, [])  # no links at all: still inside the circle
    assert max(math.hypot(x, y) for x, y in loose) == pytest.approx(1.0)


def cliques(groups: int, size: int) -> list[tuple[int, int, float, int]]:
    """``groups`` topics of ``size`` memories, all also linked to memory 0 by an entity."""
    edges = [
        (g * size + i, g * size + j, 1.0, 1)
        for g in range(groups)
        for i in range(size)
        for j in range(i + 1, size)
    ]
    edges += [(0, i, 1.0, 4) for i in range(1, groups * size) if i % size]
    return edges


def test_the_layout_shows_groups_as_lumps_not_one_disc():
    count, size = 60, 15
    edges = cliques(4, size)
    score = constellation.link_scores(count, edges)
    inside = edges.index((16, 17, 1.0, 1))
    through = edges.index((0, 16, 1.0, 4))
    assert score[inside] > score[through]  # a topic beats a shared entity
    picked = strongest(count, edges, constellation.BACKBONE)
    group = constellation.communities(count, [(edges[i][0], edges[i][1], score[i]) for i in picked])
    assert len(set(group)) == 4
    points = layout(count, edges)
    lumps = [[g * size + 1 + i for i in range(size - 1)] for g in range(4)]

    def centre(m):
        return (sum(points[i][0] for i in m) / len(m), sum(points[i][1] for i in m) / len(m))

    def spread(m, c):
        return sum(math.hypot(points[i][0] - c[0], points[i][1] - c[1]) for i in m) / len(m)

    centres = [centre(m) for m in lumps]
    for a in range(4):
        for b in range(a + 1, 4):
            apart = math.hypot(centres[a][0] - centres[b][0], centres[a][1] - centres[b][1])
            assert apart > spread(lumps[a], centres[a]) + spread(lumps[b], centres[b])


def test_the_layout_of_200_memories_is_quick():
    edges = ring_graph(200)
    start = time.perf_counter()
    layout(200, edges)
    assert time.perf_counter() - start < 3.0  # about 0.2 s on the server; CI machines vary


def test_the_layout_is_kept_in_the_home_and_used_again(tmp_path: Path, monkeypatch):
    path = tmp_path / "cache" / "constellation.json"
    ids = [f"m{i}" for i in range(20)]
    edges = ring_graph(20)
    first = cached_layout(path, ids, edges)
    assert path.is_file()
    calls = []
    monkeypatch.setattr(constellation, "layout", lambda *a, **k: calls.append(a) or [])
    again = cached_layout(path, ids, edges)
    assert not calls and flat(again) == pytest.approx(flat(first), abs=1e-3)
    # another set of memories is laid out anew, and old entries make room
    for n in range(constellation.CACHE_ENTRIES + 2):
        cached_layout(path, [*ids, f"x{n}"], edges)
    assert len(calls) == constellation.CACHE_ENTRIES + 2
    assert len(json.loads(path.read_text(encoding="utf-8"))) == constellation.CACHE_ENTRIES
    path.write_text("not json", encoding="utf-8")  # a broken cache is only a slower start
    monkeypatch.undo()
    assert flat(cached_layout(path, ids, edges)) == pytest.approx(flat(first), abs=1e-3)


# links -------------------------------------------------------------------------------------------


def test_strongest_links_per_memory_and_degrees():
    edges = [(0, 1, 0.8, 1), (0, 2, 0.9, 1), (0, 3, 0.7, 1 | 4), (1, 2, 0.5, 2)]
    assert degrees(4, edges) == [3, 2, 2, 1]
    # 0: (0,3) has two types and wins; 1 and 2 keep their strongest; 3 has only (0,3)
    assert set(strongest(4, edges, 1)) == {0, 1, 2}  # indexes into edges
    assert strongest(4, edges, 0) == []


def test_links_are_thinned_so_the_cloud_is_not_a_solid_block():
    count = 120
    edges = [(a, b, 1.0, 1) for a in range(count) for b in range(a + 1, count)]  # 7140 links
    canvas = Canvas(60, 20)
    points = layout(count, ring_graph(count))
    camera = Camera()
    ends = [camera.to_dots(p, canvas.width, canvas.height) for p in points]
    picked = thin(edges, ends, canvas)
    assert 0 < len(picked) < 600  # far from all of them
    assert picked == thin(edges, ends, canvas)  # the same ones every time
    linked = {i for index in picked for i in edges[index][:2]}
    assert linked == set(range(count))  # but every memory keeps a link
    for index in picked:
        canvas.line(*ends[edges[index][0]], *ends[edges[index][1]])
    lit = sum(bin(bits).count("1") for row in canvas.cells() for bits, _hits in row)
    assert lit < 0.6 * canvas.width * canvas.height


# braille -----------------------------------------------------------------------------------------


def test_the_braille_canvas_counts_lines_through_each_dot():
    canvas = Canvas(2, 1)  # 4 x 4 dots
    assert canvas.line(0, 0, 3, 0) == 4  # the top row of both cells
    canvas.line(0, 0, 0, 3)  # the left column of the first cell
    (first, second) = canvas.cells()[0]
    assert first == (0x01 | 0x08 | 0x02 | 0x04 | 0x40, 6)  # the corner counts twice
    assert chr(0x2800 | first[0]) == "⡏"
    assert second == (0x01 | 0x08, 2)
    assert dot_bit(1, 3) == 0x80 and dot_bit(0, 0) == 0x01 and dot_bit(3, 6) == 0x20


def test_lines_are_clipped_to_the_canvas():
    assert clip_line(-10, -10, -1, -5, 9, 9) is None
    assert clip_line(-5, 5, 15, 5, 9, 9) == (0, 5, 9, 5)
    canvas = Canvas(3, 2)
    assert canvas.line(-100, 3, 100, 3) == 6  # one whole row of dots, and nothing outside
    assert canvas.line(50, 50, 60, 60) == 0


# moving around -----------------------------------------------------------------------------------


def test_arrows_go_to_the_nearest_memory_in_that_direction():
    points = [(50, 50), (70, 52), (30, 49), (50, 20), (51, 90), (95, 10), None]
    origin = points[0]
    assert nearest(points, origin, (1, 0)) == 1
    assert nearest(points, origin, (-1, 0)) == 2
    assert nearest(points, origin, (0, -1)) == 3
    assert nearest(points, origin, (0, 1)) == 4
    assert nearest([origin, (40, 50)], origin, (1, 0)) == -1  # nothing that way
    assert nearest([origin, (52, 90)], origin, (1, 0)) == -1  # below is not to the right
    # straight ahead wins over nearer but off to the side
    assert nearest([origin, (60, 62), (64, 50)], origin, (1, 0)) == 2
    assert closest(points, (93, 12)) == 5
    assert closest(points, (93, 30), within=5) == -1


def test_zoom_and_pan_maths():
    camera = Camera()
    w, h = 200, 100
    assert camera.to_dots((0, 0), w, h) == (100, 50)
    assert camera.scale(w, h) == pytest.approx(50 * constellation.FIT)
    assert camera.to_world(camera.to_dots((0.3, -0.2), w, h), w, h) == pytest.approx((0.3, -0.2))
    under = camera.to_world((150, 20), w, h)
    camera.zoom_at(2.0, (150, 20), w, h)
    assert camera.zoom == 2.0
    assert camera.to_world((150, 20), w, h) == pytest.approx(under)  # the point stays put
    before = camera.to_dots((0, 0), w, h)
    camera.pan(10, -4, w, h)
    after = camera.to_dots((0, 0), w, h)
    assert after == pytest.approx((before[0] + 10, before[1] - 4))
    camera.zoom_at(1000, (0, 0), w, h)
    assert camera.zoom == constellation.ZOOM_MAX
    camera.reset()
    assert (camera.x, camera.y, camera.zoom) == (0, 0, 1)


def test_mouse_reports_are_read():
    assert mouse("\x1b[<0;10;5M") == (PRESS, 9, 4)
    assert mouse("\x1b[<0;10;5m") == (RELEASE, 9, 4)
    assert mouse("\x1b[<32;12;6M") == (DRAG, 11, 5)
    assert mouse("\x1b[<35;12;6M") == (MOVE, 11, 5)
    assert mouse("\x1b[<64;3;4M") == (WHEEL_UP, 2, 3)
    assert mouse("\x1b[<65;3;4M") == (WHEEL_DOWN, 2, 3)
    assert mouse("\x1b[M" + chr(32) + chr(33 + 9) + chr(33 + 4)) == (PRESS, 9, 4)
    assert mouse("\x1b[M" + chr(35) + chr(33) + chr(33)) == (RELEASE, 0, 0)
    assert mouse("\x1b[<2;1;1M") is None  # the right button does nothing
    assert mouse("x") is None and mouse("\x1b[<a;b;cM") is None
