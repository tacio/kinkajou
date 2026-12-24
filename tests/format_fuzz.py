#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.9"
# dependencies = ["pyarrow>=19", "polars>=1.0", "duckdb>=1.5", "geopandas>=1.0", "shapely>=2.0", "numpy"]
# ///
"""Check that kinkajou reads and writes the same data as Arrow, Polars and DuckDB.

    tests/format_fuzz.py ./kj [--cases N] [--seed S] [--only KIND]

parquet, arrow  random tables with columns of every type, written by Arrow in
                random encodings, codecs, page formats and group sizes
other           files written by Polars and DuckDB, which prefer other encodings
write           the same through kinkajou's own writers, read by the other three
prune           filters on Parquet, which skips row groups by their statistics,
                against the same on Arrow, which reads everything
geo, geojson    GeoParquet, GeoArrow and GeoJSON, both ways
"""
import argparse, datetime as dt, decimal, json, math, os, random, re, subprocess, sys, tempfile, uuid
from decimal import Decimal

import numpy as np
import pyarrow as pa
import duckdb
import geopandas
import polars as pl
import pyarrow.compute
import pyarrow.ipc
import pyarrow.parquet as pq
import shapely
import shapely.geometry as sg

decimal.getcontext().prec = 60
UTC = dt.timezone.utc
EPOCH = dt.datetime(1970, 1, 1)
WORDS = ["", "a", "Zürich", "São Paulo", 'quo"te', "new\nline", "comma, here", "x" * 70, "żółć", "0", "-1.5", "prefix_one", "prefix_two", "prefix_three"]


def iso(v, digits, utc):
    """An integer number of 10^-digits seconds, printed the way kinkajou does."""
    p = 10 ** digits
    s, f = divmod(v, p)
    days, s = divmod(s, 86400)
    d = (dt.date(1970, 1, 1) + dt.timedelta(days=days)).isoformat()
    t = f"{d}T{s // 3600:02}:{s // 60 % 60:02}:{s % 60:02}"
    if f:
        t += f".{f:0{digits}}"
    return t + ("Z" if utc else "")


def clock(v, digits):
    s, f = divmod(v, 10 ** digits)
    return f"{s // 3600:02}:{s // 60 % 60:02}:{s % 60:02}" + (f".{f:0{digits}}" if f else "")


def to_dec(x, scale):
    """Decimals keep at most nine digits, rounded half away from zero."""
    return x if scale <= 9 else x.quantize(Decimal(1).scaleb(-9), rounding=decimal.ROUND_HALF_UP)


class Gen:
    def __init__(self, rnd):
        self.r = rnd
        self.n = np.random.default_rng(rnd.randrange(1 << 30))

    def ints(self, n, lo, hi):
        k = self.r.random()
        if k < 0.25:
            a, b = max(lo, -50), min(hi, 50)
        elif k < 0.4:
            a = b = self.r.randint(lo, hi)
        elif k < 0.6:
            step = self.r.randint(0, 5)
            start = self.r.randint(max(lo, 0), max(lo, 0) + 10)
            return [min(hi, start + i * step) for i in range(n)]
        else:
            a, b = lo, hi
        return [self.r.randint(a, b) for _ in range(n)]

    def column(self, n, kinds):
        """An Arrow array, and the values kinkajou should show for it."""
        r = self.r
        k = r.choice(kinds)
        big = 2 ** 62 - 1
        if k == "bool":
            v = [r.random() < 0.5 for _ in range(n)]
            return pa.array(v), v
        if k in ("int8", "int16", "int32", "uint8", "uint16", "uint32"):
            bits = int(k.lstrip("uint"))
            lo, hi = (0, 2 ** bits - 1) if k[0] == "u" else (-(2 ** (bits - 1)), 2 ** (bits - 1) - 1)
            v = self.ints(n, lo, hi)
            return pa.array(v, getattr(pa, k)()), v
        if k == "int64":
            v = self.ints(n, -big, big)
            return pa.array(v, pa.int64()), v
        if k in ("wide", "uwide"):
            # Some values need more than kinkajou's 63 bits: the column becomes text.
            v = self.ints(n, -(2 ** 63), 2 ** 63 - 1) if k == "wide" else self.ints(n, 0, 2 ** 64 - 1)
            want = v if all(abs(x) <= big for x in v) else [str(x) for x in v]
            return pa.array(v, pa.int64() if k == "wide" else pa.uint64()), ("wide", v)
        if k in ("float64", "float32", "float16"):
            t = np.dtype(k)
            v = self.n.normal(0, 10.0 ** r.randint(-3, 3 if k == "float16" else 12), n).astype(t)
            if r.random() < 0.3:
                v[self.n.random(n) < 0.1] = r.choice([np.nan, np.inf, -np.inf, 0.0, -0.0])
            return pa.array(v), [float(x) if math.isfinite(x) else None for x in v]
        if k in ("dec", "dec_wide"):
            p = r.randint(1, 18) if k == "dec" else r.randint(19, 38)
            s = r.randint(0, min(p, 9 if k == "dec" else 30))
            top = min(10 ** p - 1, 4 * 10 ** (18 + max(0, s - 9)))
            v = [Decimal(x).scaleb(-s) for x in self.ints(n, -top, top)]
            return pa.array(v, pa.decimal128(p, s)), [to_dec(x, s) for x in v]
        if k in ("str", "large_str", "binary", "dict", "view"):
            m = r.random()
            if m < 0.6:
                v = [r.choice(WORDS) for _ in range(n)]
            elif m < 0.8:
                v = [f"user-{r.randrange(10 ** 6)}@example.org" for _ in range(n)]
            else:
                v = sorted(f"key/{r.randrange(1000):05}/{r.choice(WORDS)}" for _ in range(n))
            if k == "binary":
                return pa.array([x.encode() for x in v], pa.binary()), v
            a = pa.array(v, {"large_str": pa.large_string(), "view": pa.string_view()}.get(k, pa.string()))
            return (a.dictionary_encode() if k == "dict" else a), v
        if k == "fixed":
            m = r.randint(1, 12)
            v = ["".join(r.choice("abcdef") for _ in range(m)) for _ in range(n)]
            return pa.array([x.encode() for x in v], pa.binary(m)), v
        if k == "uuid":
            v = [uuid.UUID(int=r.getrandbits(128)) for _ in range(n)]
            return pa.array([x.bytes for x in v], pa.uuid()), [str(x) for x in v]
        if k in ("date32", "date64"):
            v = self.ints(n, -100000, 100000)
            d = [dt.date(1970, 1, 1) + dt.timedelta(days=x) for x in v]
            return pa.array(d, pa.date32() if k == "date32" else pa.date64()), [x.isoformat() for x in d]
        if k == "time":
            unit, dg = r.choice([("ms", 3), ("us", 6), ("ns", 9)])
            v = self.ints(n, 0, 86400 * 10 ** dg - 1)
            return pa.array(v, pa.time32(unit) if dg == 3 else pa.time64(unit)), [clock(x, dg) for x in v]
        if k == "stamp":
            unit, dg = r.choice([("s", 0), ("ms", 3), ("us", 6), ("ns", 9)])
            tz = r.choice([None, "UTC", "America/Sao_Paulo"])
            lim = 4 * 10 ** 9 * 10 ** dg
            v = self.ints(n, -lim, lim)
            return pa.array(v, pa.timestamp(unit, tz)), ("stamp", v, dg, tz is not None)
        if k == "span":
            unit, dg = r.choice([("s", 0), ("ms", 3), ("us", 6), ("ns", 9)])
            v = self.ints(n, -(10 ** 15), 10 ** 15)
            return pa.array(v, pa.duration(unit)), [Decimal(x).scaleb(-dg) for x in v]
        if k in ("dec32", "dec64", "dec256"):
            p, s = {"dec32": (9, 3), "dec64": (18, 7), "dec256": (50, 12)}[k]
            v = [Decimal(x).scaleb(-s) for x in self.ints(n, -(10 ** min(p, 18)) + 1, 10 ** min(p, 18) - 1)]
            return pa.array(v, {"dec32": pa.decimal32, "dec64": pa.decimal64, "dec256": pa.decimal256}[k](p, s)), [to_dec(x, s) for x in v]
        if k == "odd_dict":
            words = r.sample(WORDS, r.randint(1, len(WORDS)))
            at = [r.randrange(len(words)) for _ in range(n)]
            return pa.DictionaryArray.from_arrays(pa.array(at, r.choice([pa.int8(), pa.uint8(), pa.int16(), pa.uint32(), pa.int64()])), pa.array(words)), [words[i] for i in at]
        assert k == "null"
        return pa.nulls(n), [None] * n

    def table(self, n, kinds):
        cols, want = {}, {}
        for i in range(self.r.randint(1, 7)):
            a, v = self.column(n, kinds)
            nulls = self.r.choice([0, 0, 0.02, 0.5, 1])
            keep = [self.r.random() >= nulls for _ in range(n)]
            wide = isinstance(v, tuple) and v[0] == "wide"
            vals = v[1] if isinstance(v, tuple) else v
            if nulls and not pa.types.is_null(a.type):
                if isinstance(a, (pa.DictionaryArray, pa.ExtensionArray)):
                    a = a.take(pa.array([j if q else None for j, q in enumerate(keep)], pa.int64()))
                elif pa.types.is_string_view(a.type) or "decimal" in str(a.type):
                    a = pa.array([x if q else None for x, q in zip(a.to_pylist(), keep)], a.type)
                else:
                    a = pa.compute.if_else(pa.array(keep), a, pa.scalar(None, a.type))
                vals = [x if q else None for x, q in zip(vals, keep)]
            if wide and any(x is not None and abs(x) > 2 ** 62 - 1 for x in vals):
                vals = [None if x is None else str(x) for x in vals]
            if isinstance(v, tuple) and v[0] == "stamp":
                vals = ("stamp", vals, v[2], v[3])
            if self.r.random() < 0.12 and n:
                # A struct, null in places, holding this column.
                ok = [self.r.random() > 0.2 for _ in range(n)]
                s = pa.StructArray.from_arrays([a if not isinstance(a, pa.ExtensionArray) else a.storage, pa.array(range(n))], ["v", "k"], mask=pa.array([not x for x in ok])) \
                    if not isinstance(a, pa.ExtensionArray) else None
                if s is not None:
                    cols[f"c{i}"] = s
                    f = lambda z: [x if q else None for x, q in zip(z, ok)]
                    want[f"c{i}.v"] = ("stamp", f(vals[1]), *vals[2:]) if isinstance(vals, tuple) else f(vals)
                    want[f"c{i}.k"] = f(range(n))
                    continue
            cols[f"c{i}"] = a
            want[f"c{i}"] = vals
        return pa.table(cols), want


def settle(want, coarse=None):
    """Turn timestamps into text, given that a writer may have changed their unit."""
    out = {}
    for k, v in want.items():
        if isinstance(v, tuple):
            _, vals, dg, tz = v
            to = coarse(dg) if coarse else dg
            v = [None if x is None else iso(x * 10 ** max(0, to - dg) // 10 ** max(0, dg - to), to, tz) for x in vals]
        out[k] = v
    return out


def kj(exe, query, *opts, data=None):
    p = subprocess.run([exe, *opts, query], input=data, capture_output=True)
    return p.returncode, p.stdout, p.stderr.decode()


def read(exe, path, r, data=None):
    opts = ["--json", "--threads", str(r.choice([1, 3, 8]))]
    if r.random() < 0.5:
        opts += ["--block", str(r.choice([7, 64, 1000]))]
    rc, out, err = kj(exe, path, *opts, data=data)
    if rc:
        raise AssertionError(f"rc {rc}: {err}")
    return [json.loads(l, parse_float=str) for l in out.decode().splitlines()]


def same(got, want):
    if want is None or got is None:
        return got is None and want is None
    if isinstance(want, float):
        return float(got) == want
    if isinstance(want, Decimal):
        return Decimal(got) == want
    return type(got) is type(want) and got == want or isinstance(want, int) and not isinstance(want, bool) and got == want


def compare(rows, want, n):
    if n == 0 and not rows:
        return
    names = list(want)
    assert len(rows) == n, f"{len(rows)} rows, not {n}"
    assert list(rows[0]) == names, f"columns {list(rows[0])}, not {names}"
    for c in names:
        for i in range(n):
            if not same(rows[i][c], want[c][i]):
                raise AssertionError(f"column {c}, row {i}: got {rows[i][c]!r}, want {want[c][i]!r}")


KINDS = ["bool", "int8", "int16", "int32", "int64", "uint8", "uint16", "uint32", "wide", "uwide", "float64", "float32", "float16",
         "dec", "dec_wide", "str", "large_str", "binary", "dict", "fixed", "uuid", "date32", "date64", "time", "stamp", "null"]


def parquet_case(exe, tmp, r):
    g = Gen(r)
    n = r.choice([0, 1, 3, 100, 1000, 1000, 5000])
    t, want = g.table(n, KINDS)
    path = os.path.join(tmp, "t.parquet")
    opt = dict(compression=r.choice(["none", "snappy", "gzip", "zstd", "lz4"]), version=r.choice(["1.0", "2.4", "2.6"]),
               data_page_version=r.choice(["1.0", "2.0"]), row_group_size=r.choice([1, 7, 333, 10 ** 6]) if n <= 1000 else r.choice([999, 10 ** 6]),
               data_page_size=r.choice([64, 1000, 10 ** 6]), use_dictionary=r.random() < 0.5, write_batch_size=r.choice([5, 100, 1024]))
    if n > 100 and opt["row_group_size"] == 1:
        opt["row_group_size"] = 7
    if r.random() < 0.2:
        opt["store_decimal_as_integer"] = True
    if r.random() < 0.15 and opt["version"] != "1.0":
        opt["use_deprecated_int96_timestamps"] = True
    if not opt["use_dictionary"] and r.random() < 0.8:
        enc = {}
        for f in t.schema:
            y = f.type
            if pa.types.is_struct(y) or pa.types.is_dictionary(y) or isinstance(y, pa.ExtensionType):
                continue
            c = ["PLAIN"]
            if pa.types.is_integer(y) or pa.types.is_temporal(y):
                c += ["DELTA_BINARY_PACKED"] * 2 + ["BYTE_STREAM_SPLIT"]
            elif pa.types.is_floating(y) or pa.types.is_fixed_size_binary(y):
                c += ["BYTE_STREAM_SPLIT"] * 2
            elif pa.types.is_string(y) or pa.types.is_large_string(y) or pa.types.is_binary(y):
                c += ["DELTA_LENGTH_BYTE_ARRAY", "DELTA_BYTE_ARRAY"]
            elif pa.types.is_boolean(y):
                c += ["RLE"]
            enc[f.name] = r.choice(c)
        if opt.get("use_deprecated_int96_timestamps"):
            enc = {k: v for k, v in enc.items() if not pa.types.is_timestamp(t.schema.field(k).type)}
        opt["column_encoding"] = enc
    try:
        pq.write_table(t, path, **opt)
    except (pa.ArrowException, NotImplementedError, OSError) as e:
        return None
    if opt.get("use_deprecated_int96_timestamps"):
        # These carry no zone, and kinkajou reads them to the microsecond.
        want = {k: (*v[:3], False) if isinstance(v, tuple) else v for k, v in want.items()}
        coarse = lambda dg: 6
    else:
        coarse = {"1.0": lambda d: 3 if d == 0 else 6 if d == 9 else d, "2.4": lambda d: 3 if d == 0 else 6 if d == 9 else d, "2.6": lambda d: 3 if d == 0 else d}[opt["version"]]
    data = None
    if r.random() < 0.1:
        data, path = open(path, "rb").read(), "-"
    compare(read(exe, path, r, data), settle(want, coarse), n)
    return opt


def arrow_case(exe, tmp, r):
    g = Gen(r)
    n = r.choice([0, 1, 3, 100, 1000, 5000, 70000 if r.random() < 0.1 else 2000])
    kinds = KINDS + ["view", "span", "dec32", "dec64", "dec256", "odd_dict", "odd_dict"]
    t, want = g.table(n, kinds)
    path = os.path.join(tmp, "t.arrow")
    codec = r.choice([None, "lz4", "zstd"])
    stream = r.random() < 0.5
    opt = pa.ipc.IpcWriteOptions(compression=codec, emit_dictionary_deltas=r.random() < 0.5, unify_dictionaries=not stream)
    size = r.choice([1, 9, 1000, 10 ** 6]) if n <= 1000 else r.choice([999, 10 ** 6])
    try:
        with (pa.ipc.new_stream if stream else pa.ipc.new_file)(path, t.schema, options=opt) as w:
            for b in t.to_batches(max_chunksize=size):
                if stream and r.random() < 0.5:
                    # Give this batch dictionaries of its own, so that they get replaced.
                    b = pa.RecordBatch.from_arrays([c.dictionary_decode().dictionary_encode() if isinstance(c, pa.DictionaryArray) and c.type.index_type == pa.int32() else c
                                                    for c in b.columns], schema=b.schema)
                w.write_batch(b)
    except pa.ArrowException:
        return None
    data = None
    if r.random() < 0.2:
        data, path = open(path, "rb").read(), "-"
    compare(read(exe, path, r, data), settle(want), n)
    return True


def shown(t):
    """The columns of an Arrow table as kinkajou would show them."""
    out = {}
    for f, c in zip(t.schema, t.columns):
        y = f.type
        if pa.types.is_timestamp(y):
            dg = {"s": 0, "ms": 3, "us": 6, "ns": 9}[y.unit]
            v = [None if x is None else iso(x, dg, y.tz is not None) for x in c.cast(pa.int64()).to_pylist()]
        elif pa.types.is_date(y):
            v = [None if x is None else x.isoformat() for x in c.to_pylist()]
        elif pa.types.is_floating(y):
            v = [x if x is None or math.isfinite(x) else None for x in c.to_pylist()]
        else:
            v = c.to_pylist()
        out[f.name] = v
    return out


def trim(cols):
    """Without trailing zeros in times: other engines have units of their own."""
    f = lambda x: re.sub(r"(:\d\d)(?:(\.\d*?)0*)?(Z?)$", lambda m: m[1] + (m[2] if m[2] and m[2] != "." else "") + m[3], x) if isinstance(x, str) and re.match(r"-?\d+-\d\d-\d\dT", x) else x
    return {k: [f(x) for x in v] for k, v in cols.items()}


def as_rows(cols):
    names = list(cols)
    return [dict(zip(names, x)) for x in zip(*cols.values())]


def check_stats(path, t):
    """No value may lie outside the bounds noted for its row group."""
    f = pq.ParquetFile(path)
    for g in range(f.metadata.num_row_groups):
        part = f.read_row_group(g)
        for i in range(f.metadata.num_columns):
            s = f.metadata.row_group(g).column(i).statistics
            assert s is not None and s.null_count == part.column(i).null_count, "null count"
            v = part.column(i).drop_null()
            if s.has_min_max and len(v):
                if pa.types.is_floating(v.type):
                    v = v.filter(pa.compute.invert(pa.compute.is_nan(v)))
                m = pa.compute.min_max(v).as_py()
                assert s.min <= m["min"] and s.max >= m["max"], f"bounds {s.min}..{s.max} of column {i} do not cover {m}"


def write_case(exe, tmp, r):
    g = Gen(r)
    n = r.choice([0, 1, 3, 100, 1000, 5000, 40000 if r.random() < 0.3 else 2000])
    t, want = g.table(n, [k for k in KINDS if k not in ("wide", "uwide", "dec_wide")])
    src = os.path.join(tmp, "in.arrow")
    with pa.ipc.new_file(src, t.schema) as w:
        w.write_table(t)
    want = settle(want)
    kind = r.choice(["parquet", "parquet", "arrow", "arrows", "stdout"])
    path = os.path.join(tmp, "out." + kind)
    if os.path.exists(path):
        os.remove(path)
    rc, out, err = kj(exe, src, *(["--arrow"] if kind == "stdout" else ["-o", path]), "--threads", str(r.choice([1, 4])), *(["--block", "7"] if r.random() < 0.3 else []))
    assert rc == 0, err
    if kind == "stdout":
        open(path, "wb").write(out)
    if kind == "parquet":
        a = pq.read_table(path)
        check_stats(path, a)
        a.validate(full=True)
        if n:
            b = pl.read_parquet(path).to_arrow()
            compare(as_rows(trim(shown(b))), trim(want), n)
            d = duckdb.sql(f"select * from read_parquet('{path}')").to_arrow_table()
            compare(as_rows(trim(shown(d))), trim(want), n)
    else:
        a = (pa.ipc.open_file if kind == "arrow" else pa.ipc.open_stream)(path).read_all()
        a.validate(full=True)
        if n and kind == "arrow":
            compare(as_rows(trim(shown(pl.read_ipc(path).to_arrow()))), trim(want), n)
    assert a.num_rows == n
    compare(as_rows(shown(a)), want, n)
    compare(read(exe, path, r), want, n)
    return True


def other_case(exe, tmp, r):
    g = Gen(r)
    n = r.choice([1, 10, 1000, 5000, 30000 if r.random() < 0.2 else 2000])
    t, _ = g.table(n, ["bool", "int8", "int16", "int32", "int64", "uint8", "uint16", "uint32", "float64", "float32", "dec", "str", "str", "large_str", "dict", "date32", "stamp"])
    t = pa.table({k: c for k, c in zip(t.column_names, t.columns) if not pa.types.is_struct(c.type)} or {"z": range(n)})
    who = r.choice(["polars", "polars arrow", "polars stream", "duckdb"])
    path = os.path.join(tmp, "x." + ("arrow" if "arrow" in who or "stream" in who else "parquet"))
    size = r.choice([100, 2048, 10 ** 6])
    if who == "duckdb":
        opt = f"compression {r.choice(['snappy', 'zstd', 'gzip', 'uncompressed', 'lz4_raw'])}, parquet_version {r.choice(['v1', 'v2'])}, row_group_size {size}"
        duckdb.sql(f"copy t to '{path}' (format parquet, {opt})")
        try:
            back = pq.read_table(path)
        except OSError:
            # Arrow cannot read all of DuckDB's DELTA pages.
            back = duckdb.sql(f"from '{path}'").to_arrow_table()
    else:
        d = pl.from_arrow(t)
        if who == "polars":
            d.write_parquet(path, compression=r.choice(["lz4", "uncompressed", "snappy", "gzip", "zstd"]), row_group_size=size, data_page_size=r.choice([None, 500, 5000]))
            back = pq.read_table(path)
        elif who == "polars arrow":
            d.write_ipc(path, compression=r.choice(["uncompressed", "lz4", "zstd"]))
            back = pa.ipc.open_file(path).read_all()
        else:
            d.write_ipc_stream(path, compression=r.choice(["uncompressed", "lz4", "zstd"]))
            back = pa.ipc.open_stream(path).read_all()
    # DuckDB has units of its own for time, so leave those out of the comparison.
    rows = read(exe, path, r)
    compare(as_rows(trim({k: [x[k] for x in rows] for k in rows[0]})), trim(shown(back)), n)
    return True


def literal(r, f, v):
    """A constant of kinkajou's language near one of the values of a column."""
    y = f.type
    if pa.types.is_timestamp(y):
        return json.dumps(iso(v, 6, y.tz is not None))
    if pa.types.is_date(y):
        return json.dumps(v.isoformat())
    if pa.types.is_string(y):
        return json.dumps(r.choice([v, v + "a", v[:-1]]), ensure_ascii=False)
    if pa.types.is_boolean(y):
        return "true" if v else "false"
    if pa.types.is_floating(y):
        return repr(float(v)) if math.isfinite(v) else "0"
    v = r.choice([v, v, v + 1])
    return f"{v:f}" if isinstance(v, Decimal) else r.choice([str(v), f"{v}.5"])


def condition(r, t, depth=0):
    if depth < 2 and r.random() < 0.4:
        a, b = condition(r, t, depth + 1), condition(r, t, depth + 1)
        return f"({a} {r.choice(['and', 'or'])} {b})" if r.random() < 0.85 else f"not ({a})"
    f = r.choice(list(t.schema))
    if r.random() < 0.15:
        return f"{f.name} is {r.choice(['', 'not '])}null"
    c = t.column(f.name)
    if pa.types.is_timestamp(f.type):
        c = c.cast(pa.int64())
    v = c[r.randrange(len(c))].as_py()
    if v is None:
        return f"{f.name} is null"
    op = r.choice(["<", "<=", ">", ">=", "==", "==", "!="])
    if pa.types.is_boolean(f.type):
        op = "=="
    a, b = f.name, literal(r, f, v)
    return f"{b} {op} {a}" if r.random() < 0.2 else f"{a} {op} {b}"


SEEN = [0, 0]


def prune_case(exe, tmp, r):
    g = Gen(r)
    n = r.choice([50, 1000, 3000])
    cols = {}
    for i in range(r.randint(1, 5)):
        k = r.choice(["int32", "int64", "uint32", "float64", "float32", "dec", "str", "date32", "bool", "stamp"])
        if k == "stamp":
            a = pa.array([r.randint(-10 ** 15, 10 ** 15) for _ in range(n)], pa.timestamp("us", r.choice([None, "UTC"])))
        else:
            a = g.column(n, [k])[0]
        if r.random() < 0.6:
            a = a.take(pa.compute.sort_indices(a))
        if r.random() < 0.4:
            # Long stretches without a value.
            gap = r.randint(1, n)
            a = pa.compute.if_else(pa.array([(j // gap) % 2 == 0 for j in range(n)]), a, pa.scalar(None, a.type))
        cols[f"c{i}"] = a
    t = pa.table(cols)
    p, q = os.path.join(tmp, "p.parquet"), os.path.join(tmp, "p.arrow")
    pq.write_table(t, p, row_group_size=r.choice([10, 100, 500]), version=r.choice(["1.0", "2.6"]), store_decimal_as_integer=r.random() < 0.5)
    with pa.ipc.new_file(q, t.schema) as w:
        w.write_table(t)
    for _ in range(4):
        c = condition(r, t)
        a = kj(exe, f"{p} | filter {c}", "--csv", "--time")
        b = kj(exe, f"{q} | filter {c}", "--csv")
        assert a[0] == b[0], f"{c}: {a[2]} / {b[2]}"
        assert a[1] == b[1], f"filter {c}: {a[1].count(10)} lines, not {b[1].count(10)}"
        if a[0] == 0:
            x = a[2].splitlines()[-1].split()
            SEEN[0] += int(x[0])
            SEEN[1] += int(x[2])
    return True


def shape(r, depth=0):
    x, y = r.uniform(-170, 170), r.uniform(-80, 80)
    if r.random() < 0.3:
        x, y = round(x), round(y)
    near = lambda k: [(x + r.uniform(-1, 1), y + r.uniform(-1, 1)) for _ in range(k)]
    k = r.randrange(9)
    if k <= 2:
        return sg.Point(x, y)
    if k == 3:
        return sg.LineString(near(r.randint(2, 6)))
    if k == 4:
        return sg.box(x, y, x + r.random(), y + r.random()) if r.random() < 0.5 else sg.Point(x, y).buffer(1, 4).difference(sg.Point(x, y).buffer(0.4, 2))
    if k == 5:
        return sg.MultiPoint(near(r.randint(1, 4)))
    if k == 6:
        return sg.MultiLineString([near(2), near(3)])
    if k == 7:
        return sg.MultiPolygon([sg.box(x, y, x + 1, y + 1), sg.box(x + 2, y, x + 3, y + 1)])
    return sg.GeometryCollection([shape(r, depth + 1) for _ in range(r.randint(1, 3))]) if depth < 2 else sg.Point(x, y)


def shapes(r, n):
    out = [shape(r) for _ in range(n)] if r.random() < 0.6 else [sg.Point(i * 300 / n - 150, r.uniform(-1, 1)) for i in range(n)]
    for i in range(n):
        if r.random() < 0.05:
            out[i] = r.choice([None, sg.Point(), sg.Polygon(), sg.LineString()])
    return out


def same_shape(got, want):
    if want is None or got is None:
        return want is got
    got = shapely.from_geojson(json.dumps(got)) if isinstance(got, dict) else got
    return got.geom_type == want.geom_type and shapely.to_wkb(shapely.normalize(got)) == shapely.to_wkb(shapely.normalize(want)) or got.is_empty and want.is_empty and got.geom_type == want.geom_type


def geo_rows(exe, path, r, col="geometry"):
    rc, out, err = kj(exe, path, "--json", "--threads", str(r.choice([1, 4])))
    assert rc == 0, err
    return [json.loads(l) for l in out.decode().splitlines()]


def geo_case(exe, tmp, r):
    n = r.choice([1, 20, 300])
    want = shapes(r, n)
    crs = r.choice([None, "OGC:CRS84", "EPSG:4326", "EPSG:3857", "EPSG:31983"])
    kind = r.choice(["geoparquet", "geoparquet", "duckdb", "wkb", "wkt", "point"])
    path = os.path.join(tmp, "g." + ("parquet" if kind in ("geoparquet", "duckdb") else "arrow"))
    group = r.choice([5, 50, 1000])
    if kind == "geoparquet":
        d = geopandas.GeoDataFrame({"i": range(n)}, geometry=want, crs=crs)
        d.to_parquet(path, write_covering_bbox=r.random() < 0.6, row_group_size=group, compression=r.choice(["snappy", "zstd"]))
    elif kind == "duckdb":
        # Geometry as a type of Parquet itself, with extents among the statistics.
        # DuckDB forgets the type when there is no value at all.
        if all(w is None for w in want):
            return None
        crs = None
        t = pa.table({"i": range(n), "w": [None if x is None else x.wkt for x in want]})
        want = [None if x is None else shapely.from_wkt(x.wkt) for x in want]
        duckdb.sql(f"copy (select i, w::geometry as geometry from t) to '{path}' (format parquet, row_group_size {max(group, 50)})")
    else:
        if kind == "point":
            want = [x if x is None or x.geom_type == "Point" and not x.is_empty else sg.Point(1, 2) for x in want]
            a = pa.StructArray.from_arrays([pa.array([0.0 if p is None else p.x for p in want]), pa.array([0.0 if p is None else p.y for p in want])], ["x", "y"],
                                           mask=pa.array([p is None for p in want]))
        elif kind == "wkb":
            be = r.random() < 0.3
            a = pa.array([None if x is None else shapely.to_wkb(x, byte_order=0 if be else 1) for x in want], r.choice([pa.binary(), pa.large_binary()]))
        else:
            text = [None if x is None else x.wkt for x in want]
            want = [None if x is None else shapely.from_wkt(x) for x in text]
            a = pa.array(text)
        meta = {} if crs is None else {"crs": crs, "crs_type": "authority_code"}
        f = pa.field("geometry", a.type, metadata={"ARROW:extension:name": "geoarrow." + kind, "ARROW:extension:metadata": json.dumps(meta)})
        with pa.ipc.new_file(path, pa.schema([pa.field("i", pa.int64()), f])) as w:
            w.write_table(pa.table([pa.array(range(n), pa.int64()), a], schema=w_schema(f)))
    rows = geo_rows(exe, path, r)
    assert len(rows) == n
    for i, x in enumerate(want):
        y = rows[i]["geometry"]
        assert same_shape(y, x), f"{kind} row {i}: {y} not {x}"
    # Through kinkajou's writer and back into GeoPandas, coordinate system included.
    out = os.path.join(tmp, "o.parquet")
    rc, _, err = kj(exe, path, "-o", out)
    assert rc == 0, err
    d = geopandas.read_parquet(out)
    for i, x in enumerate(want):
        y = d.geometry.iloc[i]
        assert same_shape(None if y is None else y, x), f"{kind} written, row {i}: {y} not {x}"
    if kind == "geoparquet" and crs:
        assert d.crs == ("OGC:CRS84" if crs == "EPSG:4326" and d.crs != crs else crs), f"{d.crs} not {crs}"
    # Searching a rectangle must not lose anything by skipping row groups.
    x, y, s = r.uniform(-170, 170), r.uniform(-80, 80), r.choice([1, 20, 100])
    box = shapely.box(x, y, x + s, y + s)
    q = f"filter {r.choice(['intersects(geometry, g)', 'within(geometry, g)', 'intersects(g, geometry)'])} | select i".replace("g)", f'geom("{box.wkt}"))').replace("(g,", f'(geom("{box.wkt}"),')
    op = shapely.within if "within" in q else shapely.intersects
    ok = [w is not None and w.geom_type != "GeometryCollection" for w in want]
    hits = [i for i, w in enumerate(want) if ok[i] and op(w, box)]
    for f in (path, out):
        rc, got, err = kj(exe, f'{f} | {q}', "--csv", "--time")
        if rc and "coordinate" in err:
            continue
        assert rc == 0, err
        got = [int(v) for v in got.split()[1:]]
        assert [v for v in got if ok[v]] == hits, f"{kind} {q}: {got} not {hits}"
        if f.endswith("parquet"):
            v = err.splitlines()[-1].split()
            SEEN[0] += int(v[0])
            SEEN[1] += int(v[2])
    return True


def w_schema(f):
    return pa.schema([pa.field("i", pa.int64()), f])


def geojson_case(exe, tmp, r):
    n = r.choice([0, 1, 20, 300])
    want = shapes(r, n)
    kinds = {k: r.choice(["int", "dec", "float", "str", "bool", "mix", "nest"]) for k in r.sample(["a", "b b", 'q"x', "é", "id2", "geometry"], r.randint(0, 4))}

    def value(k):
        if r.random() < 0.1:
            return None
        return {"int": lambda: r.randint(-10 ** 6, 10 ** 6), "dec": lambda: round(r.uniform(-100, 100), 2), "float": lambda: r.uniform(-1, 1) * 10 ** r.randint(-20, 20),
                "str": lambda: r.choice(WORDS + ["tab\t", "\\ back", "\u0001", "😀"]), "bool": lambda: r.random() < 0.5,
                "mix": lambda: r.choice([1, 2.5, "x", True]), "nest": lambda: r.choice([[1, 2], {"k": "v"}, []])}[k]()
    feats = []
    for w in want:
        geom = None if w is None else json.loads(shapely.to_geojson(w))
        if geom and r.random() < 0.2:
            geom = dict(reversed(geom.items()))
        f = {"type": "Feature", "properties": {k: value(v) for k, v in kinds.items() if r.random() < 0.95}, "geometry": geom}
        if r.random() < 0.1:
            f = dict(reversed(f.items()))
        feats.append(f)
    kinds = {k: v for k, v in kinds.items() if any(k in f["properties"] for f in feats)}
    path = os.path.join(tmp, "t.geojson")
    lines = r.random() < 0.3 and n > 0
    opt = dict(ensure_ascii=r.random() < 0.5, indent=None if lines else r.choice([None, 1]))
    top = {"type": "FeatureCollection", "name": "x", "features": feats}
    if r.random() < 0.2:
        top = dict(reversed(top.items()))
    open(path, "w").write("\n".join(json.dumps(f, **opt) for f in feats) if lines else json.dumps(top, **opt))

    def check(rows, geo):
        assert len(rows) == n, f"{len(rows)} rows, not {n}"
        for i, f in enumerate(feats):
            for k, v in kinds.items():
                x, y = rows[i].get(k), f["properties"].get(k)
                if v in ("mix", "nest") and y is not None:
                    # A column of mixed or nested values is text.
                    if not isinstance(x, str):
                        assert x == y, f"row {i} {k}: {x!r} not {y!r}"
                        continue
                    if not isinstance(y, str):
                        x = json.loads(x)
                # A whole number may be read as an exact one, even from 1.2e+17.
                close = x == y or isinstance(y, float) and isinstance(x, int) and float(x) == y
                assert close and isinstance(x, bool) == isinstance(y, bool), f"row {i} {k}: {x!r} not {y!r}"
            assert same_shape(rows[i][geo], want[i]), f"row {i}: {rows[i][geo]} not {want[i]}"
    if n == 0:
        return True
    geo = "geometry_2" if any("geometry" in f["properties"] for f in feats) else "geometry"
    check(geo_rows(exe, path, r), geo)
    out = os.path.join(tmp, r.choice(["o.geojson", "o.geojsonl"]))
    rc, _, err = kj(exe, path, "-o", out)
    assert rc == 0, err
    d = json.load(open(out))["features"] if out.endswith("n") else [json.loads(l) for l in open(out)]
    check([{**f["properties"], geo: f["geometry"]} for f in d], geo)
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("kj")
    ap.add_argument("--cases", type=int, default=100)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--only")
    o = ap.parse_args()
    jobs = {"parquet": parquet_case, "arrow": arrow_case, "other": other_case, "write": write_case, "prune": prune_case, "geo": geo_case, "geojson": geojson_case}
    bad = 0
    with tempfile.TemporaryDirectory() as tmp:
        for name, job in jobs.items():
            if o.only and o.only != name:
                continue
            done = 0
            for i in range(o.cases):
                seed = f"{name}/{o.seed}/{i}"
                try:
                    done += job(o.kj, tmp, random.Random(seed)) is not None
                except (AssertionError, pa.ArrowException) as e:
                    bad += 1
                    if bad <= 8:
                        print(f"MISMATCH in {seed}: {str(e)[:400]}")
            print(f"{name}: {done} cases" + (f", {SEEN[0]} of {SEEN[1]} row groups read" if SEEN[1] else ""))
            SEEN[:] = [0, 0]
    if bad:
        sys.exit(f"{bad} mismatches")
    print("ok")


main()
