#!/usr/bin/env python3
"""Compare kinkajou with DuckDB and Polars on CSV or Parquet, and with GeoPandas.

    uv run --with duckdb --with polars bench/run.py ./kj [--parquet] [--rows N] [--runs K]
    uv run --with duckdb --with polars --with geopandas bench/run.py ./kj --geo

Every measurement is a fresh process reading the file from a warm page cache;
the best of K runs is shown with its peak memory. For kinkajou the time covers the
whole process. For the Python-hosted engines it covers only the query, so their
import time is not counted. All engines must return the same rows.

DuckDB and Polars run as anyone would use them. In CSV that means types detected
and floats for the decimal columns, which kinkajou computes as exact decimals. The
Parquet file, written by DuckDB, has decimals for everyone.
"""
import argparse, json, os, subprocess, sys, tempfile, time

Q = {
    "count": (
        "T | agg n = count()",
        "select count(*) from T",
        lambda pl, t, z: t.select(pl.len()),
    ),
    "sum + mean": (
        "T | agg s = sum(fare), m = mean(tip)",
        "select sum(fare), avg(tip) from T",
        lambda pl, t, z: t.select(s=pl.col.fare.sum(), m=pl.col.tip.mean()),
    ),
    "filter, 8 groups": (
        "T | filter fare > 50 and passengers >= 2 | group city agg n = count(), f = mean(fare), t = sum(tip) | sort city",
        "select city, count(*), avg(fare), sum(tip) from T where fare > 50 and passengers >= 2 group by city order by city",
        lambda pl, t, z: t.filter((pl.col.fare > 50) & (pl.col.passengers >= 2)).group_by("city")
        .agg(n=pl.len(), f=pl.col.fare.mean(), t=pl.col.tip.sum()).sort("city"),
    ),
    "1M groups, top 10": (
        "T | group user agg n = count(), s = sum(fare) | sort s desc, user | head 10",
        "select user_, count(*), sum(fare) s from T group by user_ order by s desc, user_ limit 10",
        lambda pl, t, z: t.group_by("user").agg(n=pl.len(), s=pl.col.fare.sum())
        .sort(["s", "user"], descending=[True, False]).head(10),
    ),
    "distinct users per city": (
        "T | group city agg u = n_unique(user) | sort city",
        "select city, count(distinct user_) from T group by city order by city",
        lambda pl, t, z: t.group_by("city").agg(u=pl.col.user.n_unique()).sort("city"),
    ),
    "median per city": (
        "T | group city agg m = median(fare) | sort city",
        "select city, median(fare) from T group by city order by city",
        lambda pl, t, z: t.group_by("city").agg(m=pl.col.fare.median()).sort("city"),
    ),
    "join, group": (
        "T | join Z on city | group zone agg r = sum(fare * rate), n = count() | sort zone",
        "select zone, sum(fare * rate), count(*) from T join Z using (city) group by zone order by zone",
        lambda pl, t, z: t.join(z, on="city").group_by("zone").agg(r=(pl.col.fare * pl.col.rate).sum(), n=pl.len()).sort("zone"),
    ),
    "top 10": (
        "T | sort fare desc, id | head 10",
        "select * from T order by fare desc, id limit 10",
        lambda pl, t, z: t.sort(["fare", "id"], descending=[True, False]).head(10),
    ),
    "full sort": (
        "T | sort user, id | agg a = last(id), b = first(id), n = count()",
        # A table keeps insertion order; last() over a subquery would not.
        "create temp table s as select id, user_ from T order by user_, id; "
        "select (select id from s offset (select count(*) - 1 from s)), (select id from s limit 1), (select count(*) from s)",
        lambda pl, t, z: t.sort(["user", "id"]).select(a=pl.col.id.last(), b=pl.col.id.first(), n=pl.len()),
    ),
}


def generate(d, rows, kind):
    import duckdb

    t, z = os.path.join(d, f"trips-{rows}.{kind}"), os.path.join(d, "zones.csv")
    how = "header" if kind == "csv" else "format parquet"
    if not os.path.exists(t):
        duckdb.sql(f"""
            copy (select i as id, hash(i * 7) % 1000000 as "user",
                ['NYC','Boston','Chicago','Denver','Seattle','Austin','Miami','Los Angeles'][(1 + hash(i * 11) % 8)::int] as city,
                (date '2024-01-01' + (hash(i * 13) % 366)::int){'::varchar' if kind == 'csv' else ''} as date,
                ((hash(i * 17) % 10000)::int * 0.01)::decimal(9, 2) as fare,
                ((hash(i * 19) % 2000)::int * 0.01)::decimal(9, 2) as tip,
                1 + hash(i * 23) % 6 as passengers
            from range({rows}) r(i)) to '{t}.tmp' ({how})""")
        os.rename(t + ".tmp", t)
    with open(z, "w") as f:
        f.write("city,zone,rate\nNYC,NE,1.5\nBoston,NE,1.2\nChicago,MW,1.1\nDenver,W,0.9\nSeattle,W,1.3\nAustin,S,0.8\n")
    return t, z


def child(engine, query, t, z):
    """Runs in its own process: one query, printed as JSON."""
    if engine == "duckdb":
        import duckdb

        sql = Q[query][1].replace("user_", '"user"').replace(" T", f" '{t}'").replace(" Z", f" '{z}'")
        t0 = time.perf_counter()
        rows = duckdb.sql(sql).fetchall()
    else:
        import polars as pl

        t0 = time.perf_counter()
        scan = pl.scan_csv if t.endswith("csv") else pl.scan_parquet
        rows = Q[query][2](pl, scan(t), pl.scan_csv(z)).collect(engine="streaming").rows()
    print(json.dumps({"s": time.perf_counter() - t0, "rows": [[str(v) for v in r] for r in rows]}))


def run(cmd):
    # Peak memory survives exec, so a direct child would report at least this
    # script's own. GNU time in between gives the command a fresh count.
    with tempfile.NamedTemporaryFile("r") as mem:
        t0 = time.perf_counter()
        p = subprocess.run(["/usr/bin/time", "-f", "%M", "-o", mem.name, *cmd], stdout=subprocess.PIPE)
        s = time.perf_counter() - t0
        if p.returncode:
            sys.exit(f"failed: {' '.join(cmd)}")
        return s, int(mem.read()) / 1024, p.stdout.decode()


def geo(a):
    """Count points per polygon: kinkajou with all threads and with one, GeoPandas."""
    import geopandas, numpy as np, pyarrow as pa, pyarrow.parquet as pq, shapely

    r = np.random.default_rng(1)
    n = 2_000_000
    p, z = os.path.join(a.data, "points.parquet"), os.path.join(a.data, "areas.geojson")
    x, y = r.uniform(-10, 10, n), r.uniform(-10, 10, n)
    pq.write_table(pa.table({"x": x, "y": y}), p)
    # A 50 x 50 grid of wobbly discs with 64 corners each.
    t = np.linspace(0, 2 * np.pi, 64, endpoint=False)
    shapes = []
    for i in range(50):
        for j in range(50):
            q = 0.19 * (1 + 0.15 * np.sin(5 * t + i * j))
            shapes.append(shapely.Polygon(np.c_[-9.8 + 0.4 * i + q * np.cos(t), -9.8 + 0.4 * j + q * np.sin(t)]))
    geopandas.GeoDataFrame({"id": range(2500)}, geometry=shapes, crs="OGC:CRS84").to_file(z, driver="GeoJSON", COORDINATE_PRECISION=15)
    query = f"{p} | join {z} on within(point(x, y), geometry) | group id agg n = count() | sort id"
    for name, opt in (("kinkajou", []), ("kinkajou, 1 thread", ["--threads", "1"])):
        s, mb, out = min(run([os.path.abspath(a.kj), "--csv", *opt, query]) for _ in range(a.runs))
        print(f"{name}: {s * 1000:.0f} ms, {mb:.0f} MB")
    best = None
    for _ in range(min(a.runs, 3)):
        t0 = time.perf_counter()
        d = pq.read_table(p)
        g = geopandas.GeoDataFrame(geometry=geopandas.points_from_xy(d["x"], d["y"]), crs="OGC:CRS84")
        j = geopandas.sjoin(g, geopandas.read_file(z), predicate="within")
        c = j.groupby("id").size().sort_index()
        s = time.perf_counter() - t0
        best = s if best is None else min(best, s)
    print(f"GeoPandas {geopandas.__version__}: {best * 1000:.0f} ms")
    mine = [tuple(map(int, l.split(","))) for l in out.splitlines()[1:]]
    print(f"{n:,} points, 2,500 polygons, {sum(m[1] for m in mine):,} matches;", "same counts" if mine == list(c.items()) else "COUNTS DIFFER")


def norm(rows):
    def cell(v):
        try:
            return f"{float(v):.4f}"
        except ValueError:
            return v

    return [[cell(v) for v in r] for r in rows]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("kj")
    ap.add_argument("--rows", type=int, default=5_000_000)
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--data", default=os.path.join(tempfile.gettempdir(), "kinkajou-bench"))
    ap.add_argument("--parquet", action="store_true")
    ap.add_argument("--geo", action="store_true")
    a = ap.parse_args()
    os.makedirs(a.data, exist_ok=True)
    if a.geo:
        return geo(a)
    t, z = generate(a.data, a.rows, "parquet" if a.parquet else "csv")
    import duckdb, polars

    cpu = next((l.split(":")[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name")), "?")
    print(f"{cpu}, {os.cpu_count()} threads; {a.rows:,} rows, {os.path.getsize(t) / 1e6:.0f} MB; "
          f"DuckDB {duckdb.__version__}, Polars {polars.__version__}; best of {a.runs}\n")
    print("| query | kinkajou | DuckDB | Polars |\n|---|---:|---:|---:|")
    for name, (fq, _, _) in Q.items():
        cells, answers = [], []
        for engine in ("kinkajou", "duckdb", "polars"):
            best = None
            for _ in range(a.runs):
                if engine == "kinkajou":
                    q = " ".join({"T": t, "Z": z}.get(w, w) for w in fq.split(" "))
                    s, mb, out = run([os.path.abspath(a.kj), "--csv", q])
                    rows = [l.split(",") for l in out.splitlines()[1:]]
                else:
                    _, mb, out = run([sys.executable, os.path.abspath(__file__), "--child", engine, name, t, z])
                    r = json.loads(out)
                    s, rows = r["s"], r["rows"]
                if best is None or s < best[0]:
                    best = (s, mb)
            cells.append(f"{best[0] * 1000:.0f} ms, {best[1]:.0f} MB")
            answers.append(norm(rows))
        same = answers[0] == answers[1] == answers[2]
        print(f"| {name} | {' | '.join(cells)} |{'' if same else '  <- RESULTS DIFFER'}", flush=True)
        if not same:
            for e, r in zip(("kinkajou", "duckdb", "polars"), answers):
                print(f"    {e}: {r[:3]}")


if sys.argv[1:2] == ["--child"]:
    child(*sys.argv[2:])
else:
    main()
