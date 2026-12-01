"""The maths behind ``/memory-view``: where each memory goes, which links are drawn, and how
they become braille dots in a terminal without pictures.

The memory engine sends memories and links but no positions, so they are laid out here in pure
Python, the same way as the app (apps/desktop/src/lib/clusters.ts; change both together):
each memory keeps its few links to memories that share most of its neighbours (the backbone),
Louvain finds the groups in it, and a force simulation lays the groups out as separate lumps
with threads between them instead of one round ball. The start is fixed, so the same bank
looks the same every time it is opened.

The canvas is braille: every terminal cell holds 2 x 4 dots, which on a terminal font with cells
twice as high as they are wide makes the dots about square. Nothing here touches the terminal.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from gary.memory.browse import LINK_BITS, LINK_TYPES  # noqa: F401  for the view

LAYOUT_VERSION = 3  # part of the cache key: a change to the layout makes old entries stale
ITERATIONS = 80  # steps of the simulation
BACKBONE = 5  # links per memory kept in the backbone the layout is built from
PULL_IN = 0.35  # how hard a link inside a group pulls, against the push between memories
PULL_ACROSS = 0.22  # and a link between two groups
GRAVITY = 0.03  # a faint pull to the middle so loose groups don't drift off
COLD = 0.02  # the largest step a memory takes at the end of a run
BIG = 300  # from this many memories the simulation takes fewer steps
FIT = 0.92  # how much of the canvas the cloud fills at zoom 1
CACHE_ENTRIES = 8
# The group layout (mirrors placeGroups in apps/desktop/src/lib/clusters.ts, flat case)
MAX_PLACED = 1500  # groups laid out at most; smaller ones go beside their best-linked group
GROUP_LINKS = 3  # neighbouring groups each group is pulled towards
GAP = 1.4  # room between groups, as a share of their radii (3D uses 2.2)
ISLAND = 24  # groups up to this size with no link to another group go inside the cloud
FAMILY_IN = 0.5  # how hard a group pulls a neighbour of its own family
FAMILY_ACROSS = 0.05  # and one of another family
GROUP_GRAVITY = 0.002  # the faint pull to the middle in the group layout
FIRST_STEP = 1.5  # the largest first step of a memory: groups start where they were put
R2 = (0.7548776662466927, 0.5698402909980532)  # Roberts' sequence: even, with no spiral

Point = tuple[float, float]
Edge = tuple[int, int, float, int]  # (a, b, weight, type bits), a < b


def bits_of(mask: int) -> int:
    return bin(mask).count("1")


def strength(edge: Edge) -> float:
    """How strongly a pair is linked: the weight, and more for each way they are linked."""
    return edge[2] + 0.25 * bits_of(edge[3])


def degrees(count: int, edges: Iterable[Edge]) -> list[int]:
    """How many memories each memory is linked to."""
    out = [0] * count
    for a, b, _w, _m in edges:
        out[a] += 1
        out[b] += 1
    return out


def link_scores(count: int, edges: Sequence[Edge]) -> list[float]:
    """How much each link says the two memories belong together.

    Its strength times the share of neighbours they have in common (Jaccard), so a link inside
    a topic beats one that only exists because both memories mention the same person.
    """
    near: list[set[int]] = [set() for _ in range(count)]
    for a, b, _w, _m in edges:
        if a != b and 0 <= a < count and 0 <= b < count:
            near[a].add(b)
            near[b].add(a)
    out = []
    for edge in edges:
        a, b = edge[0], edge[1]
        if a == b or not (0 <= a < count and 0 <= b < count):
            out.append(0.0)
            continue
        shared = len(near[a] & near[b])
        union = len(near[a]) + len(near[b]) - shared
        out.append(strength(edge) * (shared + 1) / (union + 1))
    return out


def strongest(count: int, edges: Sequence[Edge], per_node: int) -> list[int]:
    """The indexes of each memory's ``per_node`` best links (by ``link_scores``), once each.

    This is the backbone the layout is built from, so the lines drawn are the threads that
    hold each group together. Ties are broken by the edge's place in the list, so the answer
    never changes for the same input.
    """
    score = link_scores(count, edges)
    mine: list[list[int]] = [[] for _ in range(count)]
    for index, (a, b, _w, _m) in enumerate(edges):
        if a != b and 0 <= a < count and 0 <= b < count:
            mine[a].append(index)
            mine[b].append(index)
    keep: set[int] = set()
    for own in mine:
        own.sort(key=lambda i: (-score[i], i))
        keep.update(own[:per_node])
    return sorted(keep)


def communities(count: int, links: Sequence[tuple[int, int, float]]) -> list[int]:
    """Louvain on weighted links: a group number per memory, 0 the biggest.

    Each memory moves to the neighbouring group that raises modularity most, the groups are
    merged into single nodes, and that repeats until nothing moves.
    """
    part = list(range(count))
    nodes = count
    adj: list[dict[int, float]] = [{} for _ in range(nodes)]
    inner = [0.0] * nodes
    for a, b, w in links:
        if a != b:
            adj[a][b] = adj[a].get(b, 0.0) + w
            adj[b][a] = adj[b].get(a, 0.0) + w
    for _level in range(12):
        degree = [2 * inner[i] + sum(adj[i].values()) for i in range(nodes)]
        total = sum(degree)
        if total <= 0:
            break
        group = list(range(nodes))
        sums = degree[:]
        moved_any = False
        for _pass in range(20):
            moved = False
            for i in range(nodes):
                own = group[i]
                towards: dict[int, float] = {}
                for j, w in adj[i].items():
                    towards[group[j]] = towards.get(group[j], 0.0) + w
                sums[own] -= degree[i]
                best = own
                best_gain = towards.get(own, 0.0) - sums[own] * degree[i] / total
                for g, w in sorted(towards.items()):
                    gain = w - sums[g] * degree[i] / total
                    if gain > best_gain + 1e-12:
                        best, best_gain = g, gain
                sums[best] += degree[i]
                if best != own:
                    group[i] = best
                    moved = moved_any = True
            if not moved:
                break
        if not moved_any:
            break
        ids: dict[int, int] = {}
        for g in group:
            ids.setdefault(g, len(ids))
        nxt = [ids[g] for g in group]
        part = [nxt[p] for p in part]
        if len(ids) == nodes:
            break
        adj2: list[dict[int, float]] = [{} for _ in range(len(ids))]
        inner2 = [0.0] * len(ids)
        for i in range(nodes):
            inner2[nxt[i]] += inner[i]
            for j, w in adj[i].items():
                if nxt[i] == nxt[j]:
                    inner2[nxt[i]] += w / 2
                else:
                    adj2[nxt[i]][nxt[j]] = adj2[nxt[i]].get(nxt[j], 0.0) + w
        adj, inner, nodes = adj2, inner2, len(ids)
    members: dict[int, list[int]] = {}
    for i, g in enumerate(part):
        members.setdefault(g, []).append(i)
    order = sorted(members.values(), key=lambda m: (-len(m), m[0]))
    out = [0] * count
    for rank, group_members in enumerate(order):
        for i in group_members:
            out[i] = rank
    return out


# layout ------------------------------------------------------------------------------------------

GOLDEN = math.pi * (3 - math.sqrt(5))


def _frac(x: float) -> float:
    return x - math.floor(x)


def spot_in_disc(j: int, n: int, reach: float) -> Point:
    """Spot ``j`` of ``n`` spread evenly through a disc of radius ``reach``."""
    u = _frac(0.5 + (j + 1) * R2[0]) * (1 - 0.5 / n) + 0.5 / n
    r = reach * math.sqrt(u)
    a = 2 * math.pi * _frac(0.5 + (j + 1) * R2[1])
    return r * math.cos(a), r * math.sin(a)


def place_groups(
    groups: list[list[int]], group: Sequence[int], links: Sequence[tuple[int, int, float]]
) -> list[Point]:
    """Where each group's middle goes (see ``placeGroups`` in clusters.ts, which this mirrors).

    A small force layout of the groups: each a disc as big as its members need, pulled towards
    the few groups it shares most links with, pushed apart so they don't overlap. Families of
    groups (Louvain on those pulls) start grown out from the biggest, side by side. Islands
    (small groups with no link to another group, single memories included) get spots spread
    evenly through the cloud, never on its rim.
    """
    k = len(groups)
    centre: list[Point] = [(0.0, 0.0)] * k
    between: list[dict[int, float]] = [{} for _ in range(k)]
    for a, b, w in links:
        ga, gb = group[a], group[b]
        if ga != gb:
            between[ga][gb] = between[ga].get(gb, 0.0) + w
            between[gb][ga] = between[gb].get(ga, 0.0) + w
    island = [len(members) <= ISLAND and not between[g] for g, members in enumerate(groups)]
    size = [math.sqrt(len(members)) * 0.9 + 0.4 for members in groups]
    placed = [g for g in range(k) if not island[g]][:MAX_PLACED]
    if not placed:
        placed = [0]
        island[0] = False
    slot = dict((g, i) for i, g in enumerate(placed))
    m = len(placed)
    room = math.sqrt(sum((size[g] * GAP) ** 2 for g in placed)) * 1.6

    pull_of: dict[tuple[int, int], float] = {}
    for i, g in enumerate(placed):
        near = sorted(
            (
                (h, w / math.sqrt(len(groups[g]) * len(groups[h])))
                for h, w in between[g].items()
                if h in slot
            ),
            key=lambda hw: (-hw[1], hw[0]),
        )[:GROUP_LINKS]
        for h, w in near:
            key = (min(i, slot[h]), max(i, slot[h]))
            pull_of[key] = max(pull_of.get(key, 0.0), w)
    pull = [(i, j, w) for (i, j), w in pull_of.items()]
    strongest_pull = max((w for _i, _j, w in pull), default=0.0) or 1.0

    family = communities(m, pull)
    families: dict[int, list[int]] = {}
    for i, f in enumerate(family):
        families.setdefault(f, []).append(i)
    nf = len(families)
    fam_radius = [
        math.sqrt(sum((size[placed[i]] * GAP) ** 2 for i in families[f])) * 0.8 for f in range(nf)
    ]
    fam_links: list[dict[int, float]] = [{} for _ in range(nf)]
    for i, j, w in pull:
        fi, fj = family[i], family[j]
        if fi != fj:
            fam_links[fi][fj] = fam_links[fi].get(fj, 0.0) + w
            fam_links[fj][fi] = fam_links[fj].get(fi, 0.0) + w
    fam_at = [(0.0, 0.0)] * nf
    down: list[int] = []
    is_down = [False] * nf
    toward = [0.0] * nf
    for step in range(nf):
        f = -1
        for g in range(nf):
            if not is_down[g] and (f < 0 or toward[g] > toward[f] + 1e-12):
                f = g
        parent, best = -1, 0.0
        for h, w in fam_links[f].items():
            if is_down[h] and w > best:
                parent, best = h, w
        if parent < 0 and down:
            parent = down[0]
        if parent >= 0:
            for attempt in range(48):
                dx, dy = spot_in_disc(step * 48 + attempt, 1, 1.0)
                length = math.hypot(dx, dy) or 1.0
                out = (fam_radius[f] + fam_radius[parent]) * (1.05 + (attempt // 16) * 0.3)
                fam_at[f] = (
                    fam_at[parent][0] + dx / length * out,
                    fam_at[parent][1] + dy / length * out,
                )
                if all(
                    math.hypot(fam_at[f][0] - fam_at[h][0], fam_at[f][1] - fam_at[h][1])
                    >= fam_radius[f] + fam_radius[h]
                    for h in down
                ):
                    break
        is_down[f] = True
        down.append(f)
        for h, w in fam_links[f].items():
            toward[h] += w
    px = [0.0] * m
    py = [0.0] * m
    for f, members in families.items():
        for j, i in enumerate(members):
            sx, sy = spot_in_disc(j, len(members), 0.0 if len(members) == 1 else fam_radius[f])
            px[i], py[i] = fam_at[f][0] + sx, fam_at[f][1] + sy

    steps = 160
    heat = max(room * 0.1, 0.5)
    cool = (0.02 / heat) ** (1 / (steps - 1))
    for _ in range(steps if m > 1 else 0):
        dx = [0.0] * m
        dy = [0.0] * m
        for i in range(m):
            ri = size[placed[i]]
            for j in range(i + 1, m):
                vx, vy = px[i] - px[j], py[i] - py[j]
                d2 = max(vx * vx + vy * vy, 1e-4)
                want = (ri + size[placed[j]]) * GAP + 1
                force = want * want / (d2 * math.sqrt(d2)) * (1.0 if d2 < want * want else 0.25)
                dx[i] += vx * force
                dy[i] += vy * force
                dx[j] -= vx * force
                dy[j] -= vy * force
        for i, j, w in pull:
            vx, vy = px[i] - px[j], py[i] - py[j]
            dist = math.hypot(vx, vy) or 1e-3
            want = (size[placed[i]] + size[placed[j]]) * GAP + 1
            pull_in = FAMILY_IN if family[i] == family[j] else FAMILY_ACROSS
            force = max(dist - want, 0.0) / dist * pull_in * math.sqrt(w / strongest_pull)
            dx[i] -= vx * force
            dy[i] -= vy * force
            dx[j] += vx * force
            dy[j] += vy * force
        for i in range(m):
            mx = dx[i] - px[i] * GROUP_GRAVITY
            my = dy[i] - py[i] * GROUP_GRAVITY
            length = math.hypot(mx, my)
            if length > heat:
                mx, my = mx / length * heat, my / length * heat
            px[i] += mx
            py[i] += my
        heat *= cool
    for i, g in enumerate(placed):
        centre[g] = (px[i], py[i])

    for g in range(k):
        if island[g] or g in slot:
            continue
        best_h, best_w = -1, 0.0
        for h, w in between[g].items():
            if h in slot and w > best_w:
                best_h, best_w = h, w
        if best_h < 0:
            island[g] = True
            continue
        r = (size[best_h] + size[g]) * GAP
        centre[g] = (
            centre[best_h][0] + r * math.cos(g * GOLDEN),
            centre[best_h][1] + r * math.sin(g * GOLDEN),
        )

    total = sum(len(groups[g]) for g in placed)
    cx = sum(centre[g][0] * len(groups[g]) for g in placed) / total
    cy = sum(centre[g][1] * len(groups[g]) for g in placed) / total
    far = sorted(math.hypot(centre[g][0] - cx, centre[g][1] - cy) for g in placed)
    reach = max(far[int(len(far) * 0.8)], size[placed[0]])
    islands = [g for g in range(k) if island[g]]
    for j, g in enumerate(islands):
        sx, sy = spot_in_disc(j, len(islands), reach)
        centre[g] = (cx + sx, cy + sy)
    return centre


def layout(count: int, edges: Sequence[Edge], *, iterations: int | None = None) -> list[Point]:
    """Positions for ``count`` memories inside the unit circle, centred on (0, 0).

    Each memory starts in a small disc at its group's spot (``place_groups``). Then
    Fruchterman-Reingold with the ideal distance 1 over the backbone and small steps: links
    pull hard inside a group and softly across, repulsion only reaches a few distances (found
    through a grid, so a step costs about n, not n squared), and only a faint pull to the
    middle, so the cloud takes the shape of its groups instead of a disc.
    """
    if count == 0:
        return []
    if count == 1:
        return [(0.0, 0.0)]
    score = link_scores(count, edges)
    links = [(edges[i][0], edges[i][1], score[i]) for i in strongest(count, edges, BACKBONE)]
    group = communities(count, links)
    groups: list[list[int]] = [[] for _ in range(max(group) + 1)]
    for i, g in enumerate(group):
        groups[g].append(i)
    spread = math.sqrt(count) * 0.9
    centre = place_groups(groups, group, links)
    xs = [0.0] * count
    ys = [0.0] * count
    for g, members in enumerate(groups):
        sx, sy = centre[g]
        for j, index in enumerate(members):
            radius = math.sqrt(j + 0.5) * 0.6
            xs[index] = sx + radius * math.cos(j * GOLDEN)
            ys[index] = sy + radius * math.sin(j * GOLDEN)
    top = max((w for _a, _b, w in links), default=1.0) or 1.0
    springs = [
        (a, b, math.sqrt(w / top) * (PULL_IN if group[a] == group[b] else PULL_ACROSS))
        for a, b, w in links
    ]
    reach = 2.5  # repulsion is ignored beyond this many ideal distances
    reach2 = reach * reach
    near = ((0, 0), (1, -1), (1, 0), (1, 1), (0, 1))
    # A big bank gets fewer steps: its layout costs about n per step.
    share = min(math.sqrt(BIG / count), 1.0)
    steps = iterations if iterations is not None else max(int(ITERATIONS * share), 24)
    heat = max(min(spread * 0.3, FIRST_STEP), 0.5)
    cool = (COLD / heat) ** (1 / max(steps - 1, 1))
    for _ in range(steps):
        dx = [0.0] * count
        dy = [0.0] * count
        grid: dict[tuple[int, int], list[int]] = {}
        for i in range(count):
            grid.setdefault((int(xs[i] // reach), int(ys[i] // reach)), []).append(i)
        for (gx, gy), members in grid.items():
            for ox, oy in near:
                others = members if (ox, oy) == (0, 0) else grid.get((gx + ox, gy + oy))
                if not others:
                    continue
                same = others is members
                for ai, a in enumerate(members):
                    ax, ay = xs[a], ys[a]
                    for b in others[ai + 1 :] if same else others:
                        vx = ax - xs[b]
                        vy = ay - ys[b]
                        d2 = vx * vx + vy * vy
                        if d2 >= reach2:
                            continue
                        if d2 < 1e-6:  # on top of each other: part them the same way always
                            vx, vy, d2 = 0.01 * (1 + a % 7), 0.01 * (1 + b % 5), 1e-4
                        force = 1.0 / d2  # k^2 / d along the unit vector
                        dx[a] += vx * force
                        dy[a] += vy * force
                        dx[b] -= vx * force
                        dy[b] -= vy * force
        for a, b, weight in springs:
            vx = xs[a] - xs[b]
            vy = ys[a] - ys[b]
            force = math.sqrt(vx * vx + vy * vy) * weight  # d^2 / k along the unit vector
            dx[a] -= vx * force
            dy[a] -= vy * force
            dx[b] += vx * force
            dy[b] += vy * force
        for i in range(count):
            mx = dx[i] - xs[i] * GRAVITY
            my = dy[i] - ys[i] * GRAVITY
            length = math.sqrt(mx * mx + my * my)
            if length > heat:
                mx, my = mx / length * heat, my / length * heat
            xs[i] += mx
            ys[i] += my
        heat *= cool
    return normalise(list(zip(xs, ys, strict=True)))


def normalise(points: Sequence[Point]) -> list[Point]:
    """Centred on the middle of the cloud and scaled so the farthest memory is at radius 1."""
    if not points:
        return []
    cx = sum(p[0] for p in points) / len(points)
    cy = sum(p[1] for p in points) / len(points)
    far = max(math.hypot(x - cx, y - cy) for x, y in points) or 1.0
    return [((x - cx) / far, (y - cy) / far) for x, y in points]


def cache_key(ids: Sequence[str], edges: Sequence[Edge]) -> str:
    digest = hashlib.sha1(f"v{LAYOUT_VERSION}|{len(edges)}|".encode())
    for node in ids:
        digest.update(node.encode() + b"\0")
    return digest.hexdigest()


def cached_layout(path: Path | None, ids: Sequence[str], edges: Sequence[Edge]) -> list[Point]:
    """``layout``, kept in a small file in the Gary home so an unchanged bank opens at once."""
    key = cache_key(ids, edges)
    entries: dict[str, list[list[float]]] = {}
    if path is not None and path.is_file():
        try:
            entries = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            entries = {}
        found = entries.get(key) if isinstance(entries, dict) else None
        if isinstance(found, list) and len(found) == len(ids):
            return [(float(x), float(y)) for x, y in found]
    points = layout(len(ids), edges)
    if path is not None:
        if not isinstance(entries, dict):
            entries = {}
        entries.pop(key, None)
        entries[key] = [[round(x, 4), round(y, 4)] for x, y in points]
        while len(entries) > CACHE_ENTRIES:
            entries.pop(next(iter(entries)))
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(".tmp")
            temporary.write_text(json.dumps(entries, separators=(",", ":")), encoding="utf-8")
            temporary.replace(path)
        except OSError:
            pass  # a cache that cannot be written only costs the next opening the layout again
    return points


# looking at it -----------------------------------------------------------------------------------

ZOOM_MIN, ZOOM_MAX = 0.4, 16.0
STRETCH = 1.3  # on a wide canvas the cloud is drawn this much wider than it is high


@dataclass
class Camera:
    """Which part of the cloud is on the canvas: the world point in the middle and the zoom.

    At zoom 1 the whole cloud (radius 1) fits in the canvas with a small margin. A wide canvas
    stretches it sideways a little, so it fills a terminal window the way it fills a page.
    """

    x: float = 0.0
    y: float = 0.0
    zoom: float = 1.0

    def scale(self, width: int, height: int) -> float:
        """Dots per world unit, up and down, for a canvas of ``width`` x ``height`` dots."""
        return min(width, height) / 2 * FIT * self.zoom

    def scales(self, width: int, height: int) -> tuple[float, float]:
        """Dots per world unit across and up and down."""
        s = self.scale(width, height)
        return s * min(max(width / max(height, 1), 1.0), STRETCH), s

    def to_dots(self, point: Point, width: int, height: int) -> Point:
        sx, sy = self.scales(width, height)
        return width / 2 + (point[0] - self.x) * sx, height / 2 + (point[1] - self.y) * sy

    def to_world(self, dot: Point, width: int, height: int) -> Point:
        sx, sy = self.scales(width, height)
        return self.x + (dot[0] - width / 2) / sx, self.y + (dot[1] - height / 2) / sy

    def zoom_at(self, factor: float, dot: Point, width: int, height: int) -> None:
        """Zoom by ``factor`` and keep the world point under ``dot`` where it is."""
        before = self.to_world(dot, width, height)
        self.zoom = min(max(self.zoom * factor, ZOOM_MIN), ZOOM_MAX)
        after = self.to_world(dot, width, height)
        self.x += before[0] - after[0]
        self.y += before[1] - after[1]

    def pan(self, dots_x: float, dots_y: float, width: int, height: int) -> None:
        """Move the picture by this many dots: the world under the canvas moves the other way."""
        sx, sy = self.scales(width, height)
        self.x -= dots_x / sx
        self.y -= dots_y / sy

    def reset(self) -> None:
        self.x, self.y, self.zoom = 0.0, 0.0, 1.0


def nearest(points: Sequence[Point | None], origin: Point, direction: tuple[int, int]) -> int:
    """The index of the point nearest to ``origin`` in ``direction`` (one of the four arrows),
    or -1 when there is none. Points straight ahead win over points off to the side.

    ``points`` are in dots; None is a memory that is not on the canvas.
    """
    best, best_score = -1, math.inf
    fx, fy = direction
    for index, point in enumerate(points):
        if point is None:
            continue
        vx, vy = point[0] - origin[0], point[1] - origin[1]
        ahead = vx * fx + vy * fy
        side = abs(vx * fy - vy * fx)
        if ahead <= 0.5 or side > ahead * 2.5:  # behind, beside, or the origin itself
            continue
        score = ahead + side * 2
        if score < best_score:
            best, best_score = index, score
    return best


def closest(points: Sequence[Point | None], target: Point, within: float = math.inf) -> int:
    """The index of the point closest to ``target``, no farther than ``within``, or -1."""
    best, best_d = -1, within * within
    for index, point in enumerate(points):
        if point is None:
            continue
        d = (point[0] - target[0]) ** 2 + (point[1] - target[1]) ** 2
        if d <= best_d:
            best, best_d = index, d
    return best


# braille -----------------------------------------------------------------------------------------

BRAILLE = 0x2800
_BITS = ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80))  # [row][column] in a cell


class Canvas:
    """Braille dots on ``columns`` x ``rows`` cells, each dot counting how many lines cross it."""

    def __init__(self, columns: int, rows: int) -> None:
        self.columns, self.rows = columns, rows
        self.width, self.height = columns * 2, rows * 4
        self.hits = [0] * (self.width * self.height)

    def line(self, x0: float, y0: float, x1: float, y1: float) -> int:
        """Count a line from one dot to another, clipped to the canvas. Returns dots touched."""
        w, h = self.width, self.height
        clipped = clip_line(x0, y0, x1, y1, w - 1, h - 1)
        if clipped is None:
            return 0
        x0, y0, x1, y1 = clipped
        steps = int(max(abs(x1 - x0), abs(y1 - y0))) + 1
        sx = (x1 - x0) / steps
        sy = (y1 - y0) / steps
        hits = self.hits
        x, y = x0 + 0.5, y0 + 0.5
        last = -1
        touched = 0
        for _ in range(steps + 1):
            at = int(y) * w + int(x)
            if at != last:
                hits[at] += 1
                last = at
                touched += 1
            x += sx
            y += sy
        return touched

    def cells(self) -> list[list[tuple[int, int]]]:
        """Per cell: the braille bits that are lit and the number of hits in it."""
        w = self.width
        hits = self.hits
        out = []
        for row in range(self.rows):
            line = []
            top = row * 4 * w
            for column in range(self.columns):
                bits = total = 0
                left = top + column * 2
                for dy in range(4):
                    at = left + dy * w
                    a, b = hits[at], hits[at + 1]
                    if a:
                        bits |= _BITS[dy][0]
                        total += a
                    if b:
                        bits |= _BITS[dy][1]
                        total += b
                line.append((bits, total))
            out.append(line)
        return out


def dot_bit(x: float, y: float) -> int:
    """The braille bit of a dot inside its cell."""
    return _BITS[int(y) % 4][int(x) % 2]


def clip_line(
    x0: float, y0: float, x1: float, y1: float, right: float, bottom: float
) -> tuple[float, float, float, float] | None:
    """Liang-Barsky: the part of the line inside [0, right] x [0, bottom], or None."""
    t0, t1 = 0.0, 1.0
    dx, dy = x1 - x0, y1 - y0
    for p, q in ((-dx, x0), (dx, right - x0), (-dy, y0), (dy, bottom - y0)):
        if p == 0:
            if q < 0:
                return None
            continue
        r = q / p
        if p < 0:
            if r > t1:
                return None
            t0 = max(t0, r)
        else:
            if r < t0:
                return None
            t1 = min(t1, r)
    return x0 + t0 * dx, y0 + t0 * dy, x0 + t1 * dx, y0 + t1 * dy


def thin(
    edges: Sequence[Edge],
    ends: Sequence[Point | None],
    canvas: Canvas,
    *,
    density: float = 0.6,
    per_node: int = 2,
) -> list[int]:
    """The links worth drawing, strongest first, until the lines would cover the cloud.

    Every memory first gets its ``per_node`` strongest links, so none floats alone; then the
    rest go in by strength until the dots drawn reach ``density`` times the area the cloud
    covers. ``ends`` are the memories' positions in dots (None when the memory is not loaded).
    Returns edge indexes; the caller draws them on ``canvas``.
    """
    on = [p for p in ends if p is not None]
    if not on or not edges:
        return []
    xs = [p[0] for p in on]
    ys = [p[1] for p in on]
    # the area the cloud covers on the canvas, at least a few cells
    span_x = min(max(xs), canvas.width) - max(min(xs), 0)
    span_y = min(max(ys), canvas.height) - max(min(ys), 0)
    area = max(math.pi / 4 * max(span_x, 1) * max(span_y, 1), 64)
    budget = area * density
    count = len(ends)
    first = strongest(count, edges, per_node)
    picked = set(first)
    rest = sorted(
        (i for i in range(len(edges)) if i not in picked), key=lambda i: (-strength(edges[i]), i)
    )
    out: list[int] = []
    used = 0.0
    for index in [*first, *rest]:
        a, b = edges[index][0], edges[index][1]
        pa, pb = ends[a], ends[b]
        if pa is None or pb is None:
            continue
        if used >= budget and index not in picked:
            break
        used += max(abs(pa[0] - pb[0]), abs(pa[1] - pb[1]))
        out.append(index)
    return out
