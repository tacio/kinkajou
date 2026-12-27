#!/usr/bin/env python3
"""Differential fuzzer: random CSVs and random pipelines, kinkajou vs. a reference.

The reference interpreter below follows docs/language.md, not kinkajou's source: it works
on rows of exact Fractions instead of columns of scaled integers, and on Python's
floats and dates. Output must match byte for byte, at random block sizes and
thread counts. A third of the cases run under a limit on memory, and may fail for that
reason only.

    tests/fuzz.py path/to/kj [--cases N] [--seed S]
"""
import argparse, datetime, math, os, random, re, subprocess, sys, tempfile
from fractions import Fraction as F

NIL, BOOL, INT, DEC, STR, FLT, DATE = "nil", "bool", "int", "dec", "str", "float", "date"
NAN = float("nan")
R = random.Random()


def rnd(x, s):
    """Round to s decimals, half away from zero."""
    y = abs(x) * 10**s
    n = (2 * y.numerator + y.denominator) // (2 * y.denominator)
    return F(-n if x < 0 else n, 10**s)


def num(ty, s, x):
    if x is None:
        return None
    if abs(x) * 10**s >= 9 * 10**17:
        raise OverflowError
    return F(x)


def nf(x):
    """One NaN, one zero."""
    return None if x is None else NAN if x != x else x + 0.0


def fl(x):
    return None if x is None else nf(float(x))


def fkey(x):
    """NaN equals itself and is greater than everything else."""
    return (x != x, 0.0 if x != x else x)


def fsum(v):
    if any(x != x for x in v) or math.inf in v and -math.inf in v:
        return NAN
    return nf(math.fsum(v))


# ---- CSV generation and typing --------------------------------------------

WORDS = ["", "a", "b", "NYC", "New York", "x,y", 'say "hi"', "two\nlines", "é", "日本", "00501",
         "true", "TRUE", "z" * 40, " pad ", "-", "1e", "2024-01-05", "2023-12-31", "2024-02-29T23:59:01", "Boston", "boston"]


def gen_cell(kind, i, n):
    if kind == "int":
        return str(R.choice([R.randint(-5, 5), R.randint(-1000, 1000), R.randint(-10**9, 10**9)]))
    if kind == "small":
        return str(R.randint(0, 3))
    if kind == "big":
        return str(R.choice([-1, 1]) * R.randint(0, 10 ** R.randint(1, 17)))
    if kind == "dec":
        return f"{R.randint(-10**5, 10**5) / 100:.{R.randint(0, 3)}f}"
    if kind == "money":
        return f"{R.randint(0, 9999) / 100:.2f}"
    if kind == "exp":
        return R.choice(["1e3", "2.5e-2", "-1.5E+2", "7", "0.125", ".5", "3."])
    if kind == "bool":
        return R.choice(["true", "false"])
    if kind == "date":
        return f"20{R.randint(20, 24)}-{R.randint(1, 12):02d}-{R.randint(1, 28):02d}"
    if kind == "word":
        return R.choice(WORDS)
    if kind == "key":
        return R.choice(["a", "b", "c", "dd", "a longer key that is not a prefix", "a longer key"])
    # Types that change part way, to force schema restarts.
    if kind == "late_dec":
        return str(R.randint(0, 99)) if i < n * 0.8 else f"{R.randint(0, 9999) / 1000:.3f}"
    if kind == "late_str":
        return str(R.randint(0, 99)) if i < n * 0.9 else R.choice(["n/a", "7", "oops"])
    raise ValueError(kind)


KINDS = ["int", "small", "small", "dec", "money", "exp", "bool", "date", "word", "key", "key", "big", "late_dec", "late_str"]


def gen_csv(path, nrows, names):
    kinds = {c: R.choice(KINDS) for c in names}
    nulls = {c: R.choice([0, 0, 0.1, 0.5, 1 if R.random() < 0.1 else 0]) for c in names}
    eol = R.choice(["\n", "\n", "\r\n"])
    quoty = R.choice([0, 0, 0.1])
    raw, lines = [], [",".join(names)]
    for i in range(nrows):
        cells, text = [], []
        for c in names:
            if R.random() < nulls[c]:
                cells.append(None)
                text.append("")
                continue
            v = gen_cell(kinds[c], i, nrows)
            cells.append(v)
            q = v == "" or any(x in v for x in ',"\n\r') or R.random() < quoty
            text.append('"' + v.replace('"', '""') + '"' if q else v)
        if len(names) == 1 and text[0] == "":
            continue  # a blank line, which is not a record
        raw.append(cells)
        lines.append(",".join(text))
        if R.random() < 0.01:
            lines.append("")
    data = eol.join(lines) + (eol if R.random() < 0.8 else "")
    with open(path, "w", newline="") as f:
        f.write(data)
    return raw


def classify(v):
    if v in ("true", "True", "TRUE"):
        return (BOOL, 0), True
    if v in ("false", "False", "FALSE"):
        return (BOOL, 0), False
    body = v[1:] if v.startswith("-") else v
    mant, _, ex = body.lower().partition("e")
    ip, dot, fp = mant.partition(".")
    ok = (ip + fp).isdigit() and (ip + fp).isascii() and (ip == "" or ip.isdigit()) and (fp == "" or fp.isdigit())
    if "e" in body.lower():
        ok = ok and ex.lstrip("+-").isdigit() and len(ex) - len(ex.lstrip("+-")) <= 1
    if not ok or (len(ip) > 1 and ip[0] == "0"):
        return (STR, 0), v
    x = F(int(ip + fp or "0"), 10 ** len(fp))
    s = len(fp)
    if "e" in body.lower():
        x *= F(10) ** int(ex)
        s = 0
        while (x * 10**s).denominator != 1:
            s += 1
    x = -x if v.startswith("-") else x
    return ((DEC, s) if s else (INT, 0)), x


def join_ty(a, b):
    if a == b or b[0] == NIL:
        return a
    if a[0] == NIL:
        return b
    if a[0] in (INT, DEC) and b[0] in (INT, DEC):
        return (DEC, max(a[1], b[1]))
    return (STR, 0)


class Table:
    def __init__(self, cols, rows):
        self.cols, self.rows = cols, rows  # cols: [(name, ty, scale)]

    def names(self):
        return [c[0] for c in self.cols]


def load(names, raw):
    cols, data = [], []
    for j, nm in enumerate(names):
        t = (NIL, 0)
        for r in raw:
            if r[j] is not None:
                t = join_ty(t, classify(r[j])[0] if r[j] != "" else (STR, 0))
        cols.append((nm, *t))
        data.append([None if r[j] is None else r[j] if t[0] == STR else classify(r[j])[1] for r in raw])
    return Table(cols, [list(x) for x in zip(*data)] if raw else [])


# ---- expressions: (text, fn(row dict), ty, scale) -------------------------


def lit_str(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def e_num(t, depth):
    cols = [c for c in t.cols if c[1] in (INT, DEC)]
    r = R.random()
    if any(c[1] == DATE for c in t.cols) and R.random() < 0.15:
        a, fa = e_date(t, depth - 1)
        if R.random() < 0.4:
            b, fb = e_date(t, depth - 1)
            return f"({a} - {b})", (lambda row: both(fa(row), fb(row), lambda x, y: F((x - y).days))), INT, 0
        fn = R.choice(["year", "month", "day"])
        return f"{fn}({a})", (lambda row: None if fa(row) is None else F(getattr(fa(row), fn))), INT, 0
    if depth <= 0 or r < 0.35:
        if cols and R.random() < 0.75:
            nm, ty, s = R.choice(cols)
            return nm, (lambda row: row[nm]), ty, s
        if R.random() < 0.5:
            v = R.randint(-20, 20)
            return (f"({v})" if v < 0 else str(v)), (lambda row: F(v)), INT, 0
        k = R.randint(0, 9999)
        return f"{k // 100}.{k % 100:02d}", (lambda row: F(k, 100)), DEC, 2
    if r < 0.75:
        op = R.choice("+-*/%")
        a, fa, ta, sa = e_num(t, depth - 1)
        b, fb, tb, sb = e_num(t, depth - 1)
        s = {"+": max(sa, sb), "-": max(sa, sb), "*": min(9, sa + sb), "/": max(6, sa), "%": max(sa, sb)}[op]

        def f(row):
            x, y = fa(row), fb(row)
            if op in "+-%":  # both sides are first brought to one scale
                num(None, s, x), num(None, s, y)
            if x is None or y is None:
                return None
            if op == "+":
                v = x + y
            elif op == "-":
                v = x - y
            elif op == "*":
                v = rnd(x * y, s)
            elif y == 0:
                return None
            elif op == "/":
                v = rnd(x / y, s)
            else:
                v = x - y * (x / y).__floor__()
            return num(None, s, v)

        return f"({a} {op} {b})", f, DEC if s or op == "/" else INT, s
    if r < 0.8:
        a, fa, ta, sa = e_num(t, depth - 1)
        return f"abs({a})", (lambda row: None if fa(row) is None else abs(fa(row))), ta, sa
    if r < 0.85:
        a, fa, ta, sa = e_num(t, depth - 1)
        d = R.randint(0, 3)
        s = min(sa, d)
        return f"round({a}, {d})", (lambda row: None if fa(row) is None else rnd(fa(row), s)), DEC if s else INT, s
    if r < 0.9:
        a, fa, ta, sa = e_num(t, depth - 1)
        fn = R.choice(["floor", "ceil", "int"])
        g = {"floor": lambda x: x.__floor__(), "ceil": lambda x: x.__ceil__(), "int": lambda x: x.__trunc__()}[fn]
        return f"{fn}({a})", (lambda row: None if fa(row) is None else F(g(fa(row)))), INT, 0
    if r < 0.92:
        # Overflows on exactly the rows the guard is there to exclude.
        a, fa, ta, sa = e_num(t, 0)
        s = min(9, sa * 2)
        lim = R.choice([10, 1000, 10**6])
        f = lambda row: None if fa(row) is None else num(None, s, rnd(fa(row) * fa(row), s)) if abs(fa(row)) < lim else num(None, s, F(0))
        return f"if(abs({a}) < {lim}, {a} * {a}, if({a} is null, {a}, 0))", f, DEC if s else INT, s
    if r < 0.95:
        c, fc = e_bool(t, depth - 1)
        a, fa, ta, sa = e_num(t, depth - 1)
        b, fb, tb, sb = e_num(t, depth - 1)
        s = max(sa, sb)
        return f"if({c}, {a}, {b})", (lambda row: num(None, s, fa(row) if fc(row) is True else fb(row))), DEC if s else INT, s
    a, fa, ta, sa = e_num(t, depth - 1)
    b, fb, tb, sb = e_num(t, depth - 1)
    s = max(sa, sb)
    return f"coalesce({a}, {b})", (lambda row: num(None, s, fb(row) if fa(row) is None else fa(row))), DEC if s else INT, s


def e_flt(t, depth):
    """A float expression."""
    cols = [c[0] for c in t.cols if c[1] == FLT]
    r = R.random()
    if cols and (depth <= 0 or r < 0.3):
        nm = R.choice(cols)
        return nm, lambda row: row[nm]
    if depth <= 0 or r < 0.4:
        if R.random() < 0.1:
            w = R.choice(["nan", "inf", "-inf", "1e-3", "x", "0.1"])
            v = None if w == "x" else nf(float(w))
            return f"float({lit_str(w)})", lambda row: v
        a, fa, *_ = e_num(t, 0)
        return f"float({a})", lambda row: fl(fa(row))
    if r < 0.8:
        op = R.choice("+-*/%")
        a, fa = e_flt(t, depth - 1)
        if R.random() < 0.6:
            b, fb = e_flt(t, depth - 1)
        else:
            b, g, *_ = e_num(t, depth - 1)
            fb = lambda row: fl(g(row))
        if R.random() < 0.3:
            a, fa, b, fb = b, fb, a, fa

        def f(row):
            x, y = fa(row), fb(row)
            if x is None or y is None or op in "/%" and y == 0:
                return None
            if op == "%":
                return NAN if math.isinf(x) else nf(x % y)
            return nf(x + y if op == "+" else x - y if op == "-" else x * y if op == "*" else x / y)

        return f"({a} {op} {b})", f
    a, fa = e_flt(t, depth - 1)
    if r < 0.86:
        return f"abs({a})", lambda row: None if fa(row) is None else nf(abs(fa(row)))
    if r < 0.92:
        # Of a value that cannot be negative.
        return f"sqrt(abs({a}))", lambda row: None if fa(row) is None else nf(math.sqrt(abs(fa(row))))
    b, fb = e_flt(t, depth - 1)
    if r < 0.96:
        c, fc = e_bool(t, depth - 1)
        return f"if({c}, {a}, {b})", lambda row: fa(row) if fc(row) is True else fb(row)
    return f"coalesce({a}, {b})", lambda row: fb(row) if fa(row) is None else fa(row)


def to_date(s):
    m = s and re.match(r"(\d{4})([-/])(\d\d)\2(\d\d)(?:$|[T ])", s, re.A)
    try:
        return datetime.date(int(m[1]), int(m[3]), int(m[4])) if m else None
    except ValueError:
        return None


def e_date(t, depth):
    cols = [c[0] for c in t.cols if c[1] == DATE]
    if cols and R.random() < 0.6:
        nm = R.choice(cols)
        return nm, lambda row: row[nm]
    if depth > 0 and R.random() < 0.6:
        a, fa = e_date(t, depth - 1)
        k, op = R.randint(-400, 400), R.choice("+-")
        return f"({a} {op} ({k}))", lambda row: None if fa(row) is None else fa(row) + datetime.timedelta(k if op == "+" else -k)
    # Any text will do, but one that is a date makes a better test.
    good = [c[0] for i, c in enumerate(t.cols) if c[1] == STR and any(to_date(r[i]) for r in t.rows[:20])]
    a, fa = e_str(t, 0)
    if good and R.random() < 0.9:
        a = R.choice(good)
        fa = lambda row: row[a]
    elif R.random() < 0.7:
        w = gen_cell("date", 0, 1)
        a, fa = lit_str(w), lambda row: w
    return f"date({a})", lambda row: to_date(fa(row))


def e_str(t, depth):
    cols = [c[0] for c in t.cols if c[1] == STR]
    if depth <= 0 or R.random() < 0.6:
        if cols and R.random() < 0.8:
            nm = R.choice(cols)
            return nm, lambda row: row[nm]
        w = R.choice(WORDS)
        return lit_str(w), lambda row: w
    a, fa = e_str(t, depth - 1)
    k = R.randint(0, 4)
    lift = lambda g: lambda row: None if fa(row) is None else g(fa(row))
    asc = lambda g: lambda s: "".join(g(c) if c.isascii() else c for c in s)
    if k == 0:
        return f"lower({a})", lift(asc(str.lower))
    if k == 1:
        return f"upper({a})", lift(asc(str.upper))
    if k == 2:
        return f"trim({a})", lift(lambda s: s.strip(" \n\t\r"))
    if k == 3:
        b, fb = e_str(t, depth - 1)
        return f"({a} + {b})", lambda row: None if fa(row) is None or fb(row) is None else fa(row) + fb(row)
    i, n = R.randint(-4, 4), R.randint(0, 5)

    def sl(s):
        b = bkey(s)
        st = max(0, len(b) + i) if i < 0 else min(i, len(b))
        return b[st : st + n].decode("utf-8", "surrogateescape")

    return f"slice({a}, {i}, {n})", lift(sl)


def bkey(s):
    return s.encode("utf-8", "surrogateescape")


def both(x, y, f):
    return None if x is None or y is None else f(x, y)


def e_bool(t, depth):
    r = R.random()
    if depth > 0 and r < 0.35:
        op = R.choice(["and", "or"])
        a, fa = e_bool(t, depth - 1)
        b, fb = e_bool(t, depth - 1)
        z = op == "or"

        def f(row):
            x = fa(row)
            if x is z:
                return z
            y = fb(row)
            if y is z:
                return z
            return None if x is None or y is None else not z

        return f"({a} {op} {b})", f
    if depth > 0 and r < 0.42:
        a, fa = e_bool(t, depth - 1)
        return f"(not {a})", lambda row: None if fa(row) is None else not fa(row)
    if r < 0.5:
        nm = R.choice(t.names())
        inv = R.random() < 0.5
        return f"({nm} is {'not ' if inv else ''}null)", lambda row: (row[nm] is None) != inv
    bools = [c[0] for c in t.cols if c[1] == BOOL]
    if bools and r < 0.55:
        nm = R.choice(bools)
        return nm, lambda row: row[nm]
    op = R.choice(["==", "!=", "<", "<=", ">", ">="])
    cmpf = {"==": lambda x, y: x == y, "!=": lambda x, y: x != y, "<": lambda x, y: x < y,
            "<=": lambda x, y: x <= y, ">": lambda x, y: x > y, ">=": lambda x, y: x >= y}[op]
    if r < 0.62:
        a, fa = e_flt(t, depth - 1)
        if R.random() < 0.5:
            b, fb = e_flt(t, depth - 1)
        else:
            b, g, *_ = e_num(t, depth - 1)
            fb = lambda row: fl(g(row))
        return f"({a} {op} {b})", lambda row: both(fa(row), fb(row), lambda x, y: cmpf(fkey(x), fkey(y)))
    if r < 0.68 and any(c[1] in (STR, DATE) for c in t.cols):
        a, fa = e_date(t, depth - 1)
        if R.random() < 0.5:
            b, fb = e_date(t, depth - 1)
        else:
            # A text constant next to a date is read as one.
            w = f"20{R.randint(20, 24)}-{R.randint(1, 12):02d}-{R.randint(1, 28):02d}"
            b, fb = lit_str(w), lambda row: to_date(w)
        return f"({a} {op} {b})", lambda row: both(fa(row), fb(row), cmpf)
    if r < 0.8 or not any(c[1] == STR for c in t.cols):
        a, fa, *_ = e_num(t, depth - 1)
        b, fb, *_ = e_num(t, depth - 1)
        return f"({a} {op} {b})", lambda row: both(fa(row), fb(row), cmpf)
    a, fa = e_str(t, depth - 1)
    if r < 0.9:
        b, fb = e_str(t, depth - 1)
        return f"({a} {op} {b})", lambda row: None if fa(row) is None or fb(row) is None else cmpf(bkey(fa(row)), bkey(fb(row)))
    if r < 0.95:
        ws = R.sample(WORDS, 2)
        return f"({a} in ({', '.join(map(lit_str, ws))}))", lambda row: None if fa(row) is None else fa(row) in ws
    fn = R.choice(["contains", "starts_with", "ends_with"])
    w = R.choice(["a", "o", "", "NY", "é", "key"])
    g = {"contains": lambda s: w in s, "starts_with": lambda s: s.startswith(w), "ends_with": lambda s: s.endswith(w)}[fn]
    return f"{fn}({a}, {lit_str(w)})", lambda row: None if fa(row) is None else g(fa(row))


def e_any(t, depth):
    r = R.random()
    if R.random() < 0.15:
        a, f = e_flt(t, depth)
        return a, f, FLT, 0
    if R.random() < 0.25 and any(c[1] in (STR, DATE) for c in t.cols):
        a, f = e_date(t, depth)
        return a, f, DATE, 0
    if r < 0.6:
        return e_num(t, depth)
    if r < 0.85 and any(c[1] == STR for c in t.cols):
        a, f = e_str(t, depth)
        return a, f, STR, 0
    a, f = e_bool(t, depth)
    return a, f, BOOL, 0


# ---- verbs ----------------------------------------------------------------

FRESH = [0]
LAST = [None]  # text of the verb being evaluated, in case that overflows


def fresh():
    FRESH[0] += 1
    return f"v{FRESH[0]}"


def dicts(t):
    ns = t.names()
    return [dict(zip(ns, r)) for r in t.rows]


def skey(ty, desc):
    class K:
        __slots__ = "v",

        def __init__(s, v):
            s.v = None if v is None else bkey(v) if ty == STR else fkey(v) if ty == FLT else v

        def __lt__(s, o):
            if s.v is None or o.v is None:
                return s.v is not None and o.v is None
            return s.v > o.v if desc else s.v < o.v

        def __eq__(s, o):
            return s.v == o.v

    return K


def agg_item(t):
    kind = R.choice(["count", "countx", "sum", "mean", "min", "max", "first", "last", "n_unique", "median"])
    if kind == "count":
        return "count()", (lambda rows: F(len(rows))), INT, 0
    if kind in ("sum", "mean", "median") and R.random() < 0.25:
        a, f = e_flt(t, 1)

        def g(rows):
            v = [x for x in map(f, rows) if x is not None]
            if kind == "sum" or not v:
                return fsum(v) if kind == "sum" else None
            if kind == "mean":
                return nf(fsum(v) / len(v))
            v.sort(key=fkey)
            m = len(v) // 2
            return v[m] if len(v) % 2 else nf((v[m - 1] + v[m]) / 2)

        return f"{kind}({a})", g, FLT, 0
    if kind in ("sum", "mean", "median"):
        a, f, ty, s = e_num(t, 1)
    else:
        a, f, ty, s = e_any(t, 1)
    vals = lambda rows: [v for v in map(f, rows) if v is not None]
    if kind == "countx":
        return f"count({a})", (lambda rows: F(len(vals(rows)))), INT, 0
    if kind == "sum":
        return f"sum({a})", (lambda rows: num(None, s, sum(vals(rows), F(0)))), ty if s else INT, s
    if kind in ("mean", "median"):
        o = max(6, s)

        def g(rows):
            v = vals(rows)
            if not v:
                return None
            if kind == "mean":
                return num(None, o, rnd(sum(v) / len(v), o))
            v.sort()
            m = len(v) // 2
            return num(None, o, rnd(v[m] if len(v) % 2 else (v[m - 1] + v[m]) / 2, o))

        return f"{kind}({a})", g, DEC, o
    if kind in ("min", "max"):
        k = bkey if ty == STR else fkey if ty == FLT else lambda x: x
        fn = min if kind == "min" else max
        return f"{kind}({a})", (lambda rows: fn(vals(rows), key=k) if vals(rows) else None), ty, s
    if kind == "n_unique":
        return f"n_unique({a})", (lambda rows: F(len(set(vals(rows))))), INT, 0
    pick = 0 if kind == "first" else -1
    return f"{kind}({a})", (lambda rows: [f(d) for d in rows][pick] if rows else None), ty, s


def verb(t, other):
    """Pick a verb; return its text and the resulting table."""
    k = R.choices(["filter", "with", "select", "drop", "rename", "group", "agg", "distinct", "sort", "head", "tail", "join"],
                  [6, 4, 2, 1, 1, 4, 1, 1, 4, 2, 1, 3 if other else 0])[0]
    ns = t.names()
    if k == "filter":
        a, f = e_bool(t, 2)
        LAST[0] = f"filter {a}"
        return LAST[0], Table(t.cols, [r for r, d in zip(t.rows, dicts(t)) if f(d) is True])
    if k == "with":
        cols, ds = list(t.cols), dicts(t)
        parts = []
        for _ in range(R.randint(1, 3)):
            nm = R.choice(ns) if R.random() < 0.3 else fresh()
            a, f, ty, s = e_any(Table(cols, []), 2)
            LAST[0] = "with " + ", ".join(parts + [f"{nm} = {a}"])
            vals = [f(d) for d in ds]
            for d, v in zip(ds, vals):
                d[nm] = v
            c = (nm, ty, s)
            at = [i for i, x in enumerate(cols) if x[0] == nm]
            if at:
                cols[at[0]] = c
            else:
                cols.append(c)
            parts.append(f"{nm} = {a}")
        return "with " + ", ".join(parts), Table(cols, [[d[c[0]] for c in cols] for d in ds])
    if k == "select":
        parts, cols, fs = [], [], []
        for c in R.sample(t.cols, R.randint(1, len(t.cols))):
            if R.random() < 0.7:
                parts.append(c[0])
                cols.append(c)
                fs.append(lambda d, n=c[0]: d[n])
            else:
                a, f, ty, s = e_any(t, 2)
                nm = fresh()
                parts.append(f"{nm} = {a}")
                cols.append((nm, ty, s))
                fs.append(f)
        LAST[0] = "select " + ", ".join(parts)
        return LAST[0], Table(cols, [[f(d) for f in fs] for d in dicts(t)])
    if k == "drop":
        if len(ns) < 2:
            return verb(t, other)
        gone = R.sample(ns, R.randint(1, len(ns) - 1))
        keep = [i for i, n in enumerate(ns) if n not in gone]
        return "drop " + ", ".join(gone), Table([t.cols[i] for i in keep], [[r[i] for i in keep] for r in t.rows])
    if k == "rename":
        i = R.randrange(len(ns))
        nm = fresh()
        cols = list(t.cols)
        cols[i] = (nm, *cols[i][1:])
        return f"rename {nm} = {ns[i]}", Table(cols, t.rows)
    if k in ("group", "agg", "distinct"):
        keys = [] if k == "agg" else R.sample(range(len(ns)), R.randint(1, min(3, len(ns))))
        text = ", ".join(ns[i] for i in keys)
        items = [] if k == "distinct" else [agg_item(t) for _ in range(R.randint(1, 4))]
        names = [fresh() for _ in items]
        groups = {}
        for r, d in zip(t.rows, dicts(t)):
            groups.setdefault(tuple(r[i] for i in keys), []).append(d)
        if k == "agg":
            groups = groups or {(): []}
        cols = [t.cols[i] for i in keys] + [(n, ty, s) for n, (_, _, ty, s) in zip(names, items)]
        body = ", ".join(f"{n} = {it[0]}" for n, it in zip(names, items))
        LAST[0] = q = {"group": f"group {text} agg {body}", "agg": f"agg {body}", "distinct": f"distinct {text}"}[k]
        rows = [list(key) + [g(ds) for _, g, _, _ in items] for key, ds in groups.items()]
        return q, Table(cols, rows)
    if k == "sort":
        by = [(i, R.random() < 0.4) for i in R.sample(range(len(ns)), R.randint(1, min(3, len(ns))))]
        rows = list(t.rows)
        for i, desc in reversed(by):
            K = skey(t.cols[i][1], desc)
            rows.sort(key=lambda r: K(r[i]))
        return "sort " + ", ".join(ns[i] + (" desc" if d else "") for i, d in by), Table(t.cols, rows)
    if k in ("head", "tail"):
        n = R.choice([0, 1, 3, 10, 100, 1000])
        return f"{k} {n}", Table(t.cols, t.rows[:n] if k == "head" else (t.rows[-n:] if n else []))
    # join
    path, right = other
    how = R.choice(["", "left ", "semi ", "anti "])
    same = lambda a, b: a[1] == b[1] or (a[1] in (INT, DEC, FLT) and b[1] in (INT, DEC))
    pairs = [(a[0], b[0]) for a in t.cols for b in right.cols if same(a, b) and a[1] != NIL]
    if not pairs:
        return verb(t, None)
    on = R.sample(pairs, 1)
    li = [ns.index(a) for a, _ in on]
    rn = right.names()
    ri = [rn.index(b) for _, b in on]
    # Next to a float key, exact numbers are taken as floats.
    as_key = fl if t.cols[li[0]][1] == FLT else lambda x: x
    index = {}
    for r in right.rows:
        key = tuple(as_key(r[i]) for i in ri)
        if None not in key:
            index.setdefault(key, []).append(r)
    rest = [i for i in range(len(rn)) if i not in ri]
    rows = []
    for r in t.rows:
        hits = index.get(tuple(r[i] for i in li), [])
        if how == "semi ":
            rows += [r] if hits else []
        elif how == "anti ":
            rows += [] if hits else [r]
        else:
            rows += [r + [h[i] for i in rest] for h in hits]
            if not hits and how:
                rows.append(r + [None] * len(rest))
    cols = list(t.cols)
    if how in ("", "left "):
        cols += [(rn[i] + "_right" if rn[i] in ns else rn[i], *right.cols[i][1:]) for i in rest]
        if len({c[0] for c in cols}) < len(cols):
            return verb(t, None)
    if len(rows) > 20000:
        return verb(t, None)
    text = ", ".join(a if a == b else f"{a} == {b}" for a, b in on)
    return f"join {how}{path} on {text}", Table(cols, rows)


def fmt(v, ty, s):
    if v is None:
        return ""
    if ty == BOOL:
        return "true" if v else "false"
    if ty == STR:
        q = v == "" or any(c in v for c in ',"\n\r')
        return '"' + v.replace('"', '""') + '"' if q else v
    if ty == FLT:
        return "NaN" if v != v else repr(v)
    if ty == DATE:
        return v.isoformat()
    n = v * 10**s
    assert n.denominator == 1, (v, ty, s)
    n = n.numerator
    if s == 0:
        return str(n)
    a = str(abs(n)).rjust(s + 1, "0")
    return ("-" if n < 0 else "") + a[:-s] + "." + a[-s:]


def render(t):
    out = [",".join(t.names())]
    for r in t.rows:
        cells = [fmt(v, c[1], c[2]) for v, c in zip(r, t.cols)]
        out.append(",".join(cells) if len(cells) > 1 or cells[0] else '""')
    return ("\n".join(out) + "\n").encode("utf-8", "surrogateescape")


def stops_early(verbs):
    for v in verbs:
        w = v.split()[0]
        if w == "head":
            return True
        if w in ("group", "agg", "distinct", "sort", "tail"):
            return False
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("kj")
    ap.add_argument("--cases", type=int, default=500)
    ap.add_argument("--seed", type=int, default=None)
    a = ap.parse_args()
    kj = os.path.abspath(a.kj)
    base = a.seed if a.seed is not None else random.randrange(10**9)
    ran = overflow = restarts = short = 0
    verbs = {}
    with tempfile.TemporaryDirectory() as tmp:
        for case in range(a.cases):
            seed = base + case
            R.seed(seed)
            FRESH[0] = 0
            p1, p2 = os.path.join(tmp, "a.csv"), os.path.join(tmp, "b.csv")
            n1 = [f"c{i}" for i in range(R.randint(1, 6))]
            n2 = [f"{R.choice('ccd')}{i}" for i in range(R.randint(1, 4))]
            t = load(n1, gen_csv(p1, R.choice([0, 1, 5, 50, 300, 3000]), n1))
            right = load(n2, gen_csv(p2, R.choice([0, 1, 10, 60]), n2))
            q = [p1]
            want = None
            try:
                for _ in range(R.randint(0, 6)):
                    LAST[0] = None
                    text, t = verb(t, (p2, right))
                    q.append(text)
                want = render(t)
            except OverflowError:
                # kinkajou has a little more headroom and skips unused columns, so it
                # may succeed; if it fails it must say why.
                overflow += 1
                q += [LAST[0]] if LAST[0] else []
            query = " | ".join(q)
            opts = ["--csv", "--time", "--threads", str(R.choice([1, 2, 12]))]
            # `head` straight after the scan stops reading early, so types come
            # from the rows that were read. Only then keep the file in one block.
            if not stops_early(q[1:]) and R.random() < 0.8:
                opts += ["--block", str(R.choice([1, 13, 64, 301, 5000]))]
            # Sniffing the separator is a heuristic; the fuzzer always means commas.
            opts += ["--sep", ","]
            if R.random() < 0.33:
                opts += ["--memory", f"{int(2 ** R.uniform(8, 15))}K"]
            try:
                r = subprocess.run([kj, *opts, query], capture_output=True, timeout=30)
                got, err, rc = r.stdout, r.stderr.decode(), r.returncode
            except subprocess.TimeoutExpired:
                got, err, rc = b"", "TIMEOUT", -1
            if rc == 1 and "--memory" in opts and err.startswith("kj: out of memory: the limit is") and not got:
                short += 1
                continue
            if want is None and (rc == 0 or rc == 1 and ("out of range" in err or "too large" in err)):
                continue
            if want is None:
                want = b"a result or an out-of-range error"
            if got != want or rc != 0:
                keep = os.path.join(tempfile.gettempdir(), f"kinkajou-fuzz-{seed}")
                os.makedirs(keep, exist_ok=True)
                for p in (p1, p2):
                    with open(p, "rb") as f, open(os.path.join(keep, os.path.basename(p)), "wb") as g:
                        g.write(f.read())
                query = query.replace(tmp, keep)
                for nm, b in (("want", want), ("got", got)):
                    with open(os.path.join(keep, nm), "wb") as g:
                        g.write(b)
                print(f"FAIL seed={seed} rc={rc} {err.strip()[:300]}")
                print(f"  kj {' '.join(opts)} '{query}'")
                w, g = want.split(b"\n"), got.split(b"\n")
                for i in range(max(len(w), len(g))):
                    x, y = (w[i] if i < len(w) else None), (g[i] if i < len(g) else None)
                    if x != y:
                        print(f"  line {i + 1}: want {x!r}\n  {' ' * len(str(i + 1))}       got {y!r}")
                        break
                return 1
            ran += 1
            restarts += ", 0 schema" not in err
            for text in q[1:]:
                v = text.split()[0]
                verbs[v] = verbs.get(v, 0) + 1
    print(f"ok: {ran} cases from seed {base} ({restarts} hit a schema restart, {overflow} more overflowed cleanly, {short} ran out of memory)")
    print("    " + ", ".join(f"{k} {v}" for k, v in sorted(verbs.items(), key=lambda x: -x[1])))
    return 0


sys.exit(main())
