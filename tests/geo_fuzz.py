#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.9"
# dependencies = ["shapely>=2.0", "numpy"]
# ///
"""Check floe's geometry against Shapely (GEOS).

    tests/geo_fuzz.py ./floe [--rows N] [--seed S]

Shapes live on a small integer grid, which makes shared corners, touching edges
and points on borders the rule rather than the exception. A second set repeats
the exercise with awkward decimal coordinates.
"""
import argparse, csv, json, math, os, random, subprocess, sys, tempfile
from fractions import Fraction

import numpy as np
import shapely
from shapely import wkt
from shapely.geometry import (GeometryCollection, LineString, MultiLineString, MultiPoint,
                              MultiPolygon, Point, Polygon, box)
from shapely.ops import unary_union

R = 6371008.8


class Gen:
    def __init__(self, rnd, scale):
        self.r, self.scale = rnd, scale

    def xy(self):
        x, y = self.r.randint(0, 8), self.r.randint(0, 8)
        return (x * self.scale, y * self.scale)

    def polygon(self):
        for _ in range(100):
            k = self.r.random()
            if k < 0.4:
                g = Polygon([self.xy() for _ in range(self.r.randint(3, 7))])
            elif k < 0.7:
                (a, b), (c, d) = self.xy(), self.xy()
                g = box(min(a, c), min(b, d), max(a, c), max(b, d))
            else:
                g = Polygon([self.xy() for _ in range(3)])
                h = Polygon([self.xy() for _ in range(3)])
                if not (g.is_valid and h.is_valid and h.area):
                    continue
                g = g.difference(h) if k < 0.85 else box(0, 0, 8 * self.scale, 8 * self.scale).difference(h)
                if self.scale != 1:
                    continue
                # Differences can bring in new coordinates; stay on the grid.
                if any(c != int(c) for p in getattr(g, "geoms", [g]) for q in p.exterior.coords for c in q):
                    continue
            if g.geom_type in ("Polygon", "MultiPolygon") and g.is_valid and g.area > 0:
                return g
        return box(0, 0, self.scale, self.scale)

    def line(self):
        while True:
            p = [self.xy() for _ in range(self.r.randint(2, 5))]
            p = [q for i, q in enumerate(p) if i == 0 or q != p[i - 1]]
            if len(p) > 1:
                return LineString(p)

    def multi(self):
        while True:
            a, b = self.polygon(), self.polygon()
            if a.geom_type == b.geom_type == "Polygon":
                g = MultiPolygon([a, b])
                if g.is_valid:
                    return g

    def any(self, kinds="pPlLmM"):
        k = self.r.choice(kinds)
        if k == "p":
            return Point(self.xy())
        if k == "P":
            return MultiPoint([self.xy() for _ in range(self.r.randint(1, 4))])
        if k == "l":
            return self.line()
        if k == "L":
            return MultiLineString([self.line(), self.line()])
        if k == "m":
            return self.polygon()
        if k == "M":
            return self.multi()
        if k == "c":
            return GeometryCollection([self.any("plm") for _ in range(self.r.randint(1, 3))])
        return wkt.loads(self.r.choice(["POINT EMPTY", "POLYGON EMPTY", "LINESTRING EMPTY", "MULTIPOLYGON EMPTY"]))


# ---- an exact second opinion ----
#
# GEOS rounds here and there, so when it disagrees with floe the question is
# settled in rational arithmetic, by a different method than floe's: polygons
# are cut into vertical slabs and compared by area.

def edges(g):
    out = []
    for p in shapely.get_parts(g):
        for r in ([p.exterior, *p.interiors] if p.geom_type == "Polygon" else [p]):
            c = [(Fraction(x), Fraction(y)) for x, y in r.coords]
            out += list(zip(c, c[1:])) if len(c) > 1 else [(c[0], c[0])]
    return out


def side(p, q, r):
    return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])


def on_edge(p, e):
    (a, b) = e
    return side(a, b, p) == 0 and min(a[0], b[0]) <= p[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= p[1] <= max(a[1], b[1])


def where(p, es):
    """1 inside, 0 on the border, -1 outside the area bounded by es."""
    if any(on_edge(p, e) for e in es):
        return 0
    odd = 0
    for a, b in es:
        if (a[1] > p[1]) != (b[1] > p[1]):
            odd ^= a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1]) > p[0]
    return 1 if odd else -1


def cuts(e, f):
    """Parameters along e where f meets it."""
    (p, q), (r, s) = e, f
    d1, d2 = side(r, s, p), side(r, s, q)
    if d1 != d2:
        t = d1 / (d1 - d2)
        x = (p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1]))
        return [t] if 0 <= t <= 1 and on_edge(x, f) else []
    if d1 != 0:
        return []
    k = 0 if p[0] != q[0] else 1
    if p[k] == q[k]:
        return [Fraction(0)] if on_edge(p, f) else []
    return [t for t in ((z[k] - p[k]) / (q[k] - p[k]) for z in (r, s)) if 0 <= t <= 1] + [Fraction(i) for i, z in enumerate((p, q)) if on_edge(z, f)]


def exact_meets(a, b):
    if a.is_empty or b.is_empty:
        return False
    ea, eb = edges(a), edges(b)
    if any(cuts(e, f) for e in ea for f in eb):
        return True
    dim = shapely.get_dimensions
    return (dim(b) == 2 and any(where(e[0], eb) > 0 for e in ea)) or (dim(a) == 2 and any(where(e[0], ea) > 0 for e in eb))


def exact_within(a, b):
    """Is a within the area b? None when b is not an area."""
    if a.is_empty or b.is_empty:
        return False
    if shapely.get_dimensions(b) != 2:
        return None
    ea, eb = edges(a), edges(b)
    if shapely.get_dimensions(a) < 2:
        seen = set()
        for p, q in ea:
            ts = sorted({Fraction(0), Fraction(1), *(t for f in eb for t in cuts((p, q), f))})
            mids = [(s + t) / 2 for s, t in zip(ts, ts[1:])] if p != q else [Fraction(0)]
            seen |= {where((p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])), eb) for t in mids}
        return -1 not in seen and 1 in seen
    es = ea + eb
    xs = {p[0] for e in es for p in e}
    for e in es:
        xs |= {e[0][0] + t * (e[1][0] - e[0][0]) for f in es for t in cuts(e, f)}
    xs = sorted(xs)
    for x0, x1 in zip(xs, xs[1:]):
        m = (x0 + x1) / 2
        ys = sorted((p[1] + (m - p[0]) * (q[1] - p[1]) / (q[0] - p[0]), k)
                    for k, part in enumerate((ea, eb)) for p, q in part if min(p[0], q[0]) < m < max(p[0], q[0]))
        ins = [0, 0]
        for (y, k), nxt in zip(ys, ys[1:]):
            ins[k] ^= 1
            if nxt[0] > y and ins[0] and not ins[1]:
                return False
    return True


settled = 0


def agree(got, says, exact, what, *info):
    """Compare with GEOS, then with the exact answer if they differ."""
    global settled
    if got != says and exact() == got:
        settled += 1
        return
    check(got == says, f"{what}: shapely says {says}, exactly {exact()}", *info)


def run(floe, query, *opts):
    p = subprocess.run([floe, "--json", *opts, query], capture_output=True, text=True)
    if p.returncode:
        sys.exit(f"floe failed: {p.stderr}\n{query}")
    return [json.loads(l) for l in p.stdout.splitlines()]


def write(path, header, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def to_wkt(g):
    """WKT with every digit; the writer in GEOS stops at sixteen."""
    path = lambda cs: "(" + ", ".join(f"{x!r} {y!r}" for x, y in cs) + ")"
    def body(g):
        if g.is_empty:
            return "EMPTY"
        if g.geom_type in ("Point", "LineString"):
            return path(g.coords)
        if g.geom_type == "Polygon":
            return "(" + ", ".join(path(r.coords) for r in (g.exterior, *g.interiors)) + ")"
        return "(" + ", ".join((to_wkt if g.geom_type == "GeometryCollection" else body)(p) for p in g.geoms) + ")"
    return f"{g.geom_type.upper()} {body(g)}"


def to_hex(g):
    return shapely.to_wkb(g, hex=True)


def close(a, b, tol=1e-11, floor=1e-12):
    if a is None or b is None:
        return a is None and (b is None or math.isnan(b))
    if isinstance(b, float) and math.isnan(b):
        return a is None
    return abs(a - b) <= max(floor, tol * max(abs(a), abs(b)))


bad = 0


def check(ok, what, *info):
    global bad
    if not ok:
        bad += 1
        if bad <= 12:
            print("MISMATCH", what, *info, sep="\n    ")


def relations(floe, tmp, rnd, rows, scale, digits):
    """within, contains, intersects and distance for random pairs."""
    g = Gen(rnd, scale)
    pairs = [(g.any("pPlLmMmmce"), g.any("pPlLmMmmMce")) for _ in range(rows)]
    path = os.path.join(tmp, "pairs.csv")
    put = to_hex
    write(path, ["i", "a", "b"], [(i, put(a), put(b)) for i, (a, b) in enumerate(pairs)])
    out = run(floe, f"{path} | with a = geom(a), b = geom(b) | select i, w = within(a, b), c = contains(a, b), "
                    "s = intersects(a, b), d = distance(a, b)", "--threads", str(rnd.choice([1, 4])))
    n = 0
    for (a, b), r in zip(pairs, out):
        info = (to_wkt(a), to_wkt(b), r)
        many = "GeometryCollection" in (a.geom_type, b.geom_type)
        try:
            a.within(b), a.contains(b), a.intersects(b), a.distance(b)
        except shapely.errors.GEOSException:
            continue  # GEOS gives up on a few nearly flat shapes
        # Members of a collection are looked at one by one, see the README.
        if not many:
            agree(r["w"], a.within(b), lambda: exact_within(a, b), "within", *info)
            agree(r["c"], a.contains(b), lambda: exact_within(b, a), "contains", *info)
            agree(r["s"], a.intersects(b), lambda: exact_meets(a, b), "intersects", *info)
        else:
            check(r["s"] == a.intersects(b), "intersects", *info)
        check(close(r["d"], a.distance(b)), f"distance: shapely says {a.distance(b)}", *info)
        n += 1
    return n


def measures(floe, tmp, rnd, rows, scale):
    g = Gen(rnd, scale)
    shapes = [g.any("pPlLmMce") for _ in range(rows)]
    path = os.path.join(tmp, "shapes.csv")
    write(path, ["i", "a", "h"], [(i, to_wkt(s),
                                  shapely.to_wkb(s, hex=True, byte_order=i % 2, include_srid=True)
                                  ) for i, s in enumerate(shapes)])
    out = run(floe, f"{path} | with a = geom(a), h = geom(h) | select i, a, same = a == h, area = area(a), len = length(a), "
                    "c = centroid(a), x0 = xmin(a), y0 = ymin(a), x1 = xmax(a), y1 = ymax(a), "
                    "t = geom_type(a), n = n_points(a), txt = str(a)")
    for s, r in zip(shapes, out):
        info = (to_wkt(s), r)
        lines = [p for p in shapely.get_parts(s) if shapely.get_dimensions(p) == 1]
        check(r["same"], "WKT and WKB read differently", *info)
        check(close(r["area"], s.area), f"area: {s.area}", *info)
        check(close(r["len"], sum(p.length for p in lines)), "length", *info)
        check(r["t"] == s.geom_type.upper(), "type", *info)
        check(r["n"] == shapely.get_num_coordinates(s), "n_points", *info)
        back = wkt.loads(r["txt"])
        check(back.is_empty and s.is_empty or back.equals_exact(s, 0), "WKT out", *info)
        if not s.is_empty:
            check(shapely.from_geojson(json.dumps(r["a"])).equals_exact(s, 0), "GeoJSON out", *info)
            check(all(close(r[k], v) for k, v in zip(("x0", "y0", "x1", "y1"), s.bounds)), "bounds", *info)
            c = r["c"]["coordinates"]
            check(close(c[0], s.centroid.x, 1e-10) and close(c[1], s.centroid.y, 1e-10), f"centroid {s.centroid}", *info)
        else:
            check(r["c"] is None and r["x0"] is None, "empty", *info)
    return len(shapes)


def haversine(ax, ay, bx, by):
    ax, ay, bx, by = map(np.radians, (ax, ay, bx, by))
    h = np.sin((by - ay) / 2) ** 2 + np.cos(ay) * np.cos(by) * np.sin((bx - ax) / 2) ** 2
    return 2 * R * np.arcsin(np.sqrt(h))


def joins(floe, tmp, rnd, rows, scale):
    g = Gen(rnd, scale)
    left = [g.any("ppppplm") for _ in range(rows)]
    right = [g.any("mmmmMMlpe") for _ in range(rnd.choice([1, 5, 60, 300]))]
    put = to_hex
    a, b = os.path.join(tmp, "left.csv"), os.path.join(tmp, "right.csv")
    write(a, ["i", "a"], [(i, put(s)) for i, s in enumerate(left)])
    write(b, ["j", "b"], [(i, put(s)) for i, s in enumerate(right)])
    n = 0
    for op in ("within", "contains", "intersects"):
        f = getattr(shapely, op)
        m = f(np.array(left)[:, None], np.array(right)[None, :])
        # Let the pairwise functions, checked above, point out what to settle.
        q = (f"{a} | with a = geom(a), k = 1 | join ({b} | with b = geom(b), k = 1) on k | select i, j, m = {op}(a, b)")
        for r in run(floe, q):
            i, j = r["i"], r["j"]
            if r["m"] != m[i, j]:
                x, y = (right[j], left[i]) if op == "contains" else (left[i], right[j])
                agree(r["m"], bool(m[i, j]), lambda: (exact_meets if op == "intersects" else exact_within)(x, y), op, to_wkt(left[i]), to_wkt(right[j]))
                m[i, j] = r["m"]
        for how in ("inner", "left", "semi", "anti"):
            want = []
            for i in range(len(left)):
                hits = np.flatnonzero(m[i]).tolist()
                if how == "inner":
                    want += [(i, j) for j in hits]
                elif how == "left":
                    want += [(i, j) for j in hits] or [(i, None)]
                elif bool(hits) == (how == "semi"):
                    want.append((i,))
            cols = "i, j" if how in ("inner", "left") else "i"
            q = f"{a} | with a = geom(a) | join {how} ({b} | with b = geom(b)) on {op}(a, b) | select {cols}"
            got = [tuple(r.values()) for r in run(floe, q, "--threads", str(rnd.choice([1, 5])), "--block", str(rnd.choice([64, 4096])))]
            check(got == want, f"{how} join on {op}", q, got[:5], want[:5], len(got), len(want))
            n += 1
    return n


def near(floe, tmp, rnd, rows):
    """Distance joins on the sphere, with plenty of points around the date line and the poles."""
    r = np.random.default_rng(rnd.randrange(1 << 30))
    def pts(k):
        lon = np.where(r.random(k) < 0.5, r.uniform(-180, 180, k), ((r.normal(180, 3, k) + 180) % 360) - 180)
        lat = np.where(r.random(k) < 0.7, r.uniform(-90, 90, k), r.choice([-1, 1], k) * (90 - np.abs(r.normal(0, 2, k))))
        return np.round(lon, 4), np.round(lat, 4)
    (ax, ay), (bx, by) = pts(rows), pts(rows // 2)
    a, b = os.path.join(tmp, "p.csv"), os.path.join(tmp, "q.csv")
    write(a, ["i", "x", "y"], zip(range(rows), ax, ay))
    write(b, ["j", "u", "v"], zip(range(rows // 2), bx, by))
    d = haversine(ax[:, None], ay[:, None], bx[None, :], by[None, :])
    for m in (0, 1000, 250000.5, 3000000, 25000000):
        want = [(int(i), int(j)) for i, j in zip(*np.nonzero(d <= m))]
        q = f"{a} | join ({b} | with p = point(u, v)) on near(point(x, y), p, {m}) | select i, j"
        got = [tuple(z.values()) for z in run(floe, q)]
        check(got == want, f"near {m}", q, len(got), len(want), sorted(set(got) ^ set(want))[:5])
    k = min(rows, rows // 2)
    q = f"{a} | join {b} on i == j | select i, d = distance_m(point(x, y), point(u, v))"
    for z in run(floe, q):
        i = z["i"]
        check(close(z["d"], d[i, i], 1e-9, 1e-6), "distance_m", z, d[i, i], (ax[i], ay[i], bx[i], by[i]))
    return 5


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("floe")
    ap.add_argument("--rows", type=int, default=3000)
    ap.add_argument("--seed", type=int, default=1)
    o = ap.parse_args()
    rnd = random.Random(o.seed)
    with tempfile.TemporaryDirectory() as tmp:
        for scale in (1, 0.1, 1 / 3):
            n = relations(o.floe, tmp, rnd, o.rows, scale, 0)
            k = measures(o.floe, tmp, rnd, o.rows // 3, scale)
            j = joins(o.floe, tmp, rnd, 200, scale)
            print(f"grid step {scale:.3g}: {n} pairs, {k} shapes, {j} joins")
        near(o.floe, tmp, rnd, 600)
    if bad:
        sys.exit(f"{bad} mismatches (seed {o.seed})")
    print(f"ok (seed {o.seed}, GEOS {shapely.geos_version_string}; {settled} differences settled exactly in floe's favour)")


main()
