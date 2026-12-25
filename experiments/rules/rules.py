#!/usr/bin/env python3
"""Business rules that are checked and run as the same machine code. A prototype: see README.md.

    rules.py check  RULES.ultra                     try every input the rules allow
    rules.py build  RULES.ultra 'QUERY' -o JOB      check, then make a program of the query;
                                                    $1, $2 ... in it are the program's arguments
    rules.py verify JOB [RULES.ultra]               is JOB what its own source builds, and does
                                                    it contain these rules?
"""
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
from fractions import Fraction

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
ULTRA = ROOT / ".toolchain/ultra"
MOST = 200_000_000_000
TY = {"int": (2, 0), "bool": (1, 0), "date": (6, 0)}


def die(m):
    sys.exit(f"rules: {m}")


def unit(u):
    u = u.strip()
    if m := re.fullmatch(r"dec\((\d)\)", u):
        return 3, int(m[1]), None
    if u in TY:
        return *TY[u], None
    if "|" in u:
        return 2, 0, [w.strip() for w in u.split("|")]
    die(f"unknown unit `{u}`")


def span(t):
    if t == "b1":
        return 0, 1
    m = re.fullmatch(r"(-?\d+)\.\.(-?\d+)", t)
    return (int(m[1]), int(m[2])) if m else None


def parse(text):
    """The functions of a rules file that carry a `units` or an `always` line."""
    out, units, note, examples = [], {}, None, []
    for line in text.split("\n"):
        if m := re.match(r"// (units|always):\s*(.+)", line):
            note = m[1], m[2].strip()
        elif m := re.match(r"// example:\s*(\w+)\((.*)\)\s*=\s*(\S+)", line):
            examples.append((m[1], [x.strip() for x in m[2].split(",")], m[3], line[12:].strip()))
        elif m := re.match(r"fn (\w+) \((.*?)\)\s*->\s*(\S+)", line):
            if note:
                ps = [tuple(x.strip() for x in p.split(":")) for p in m[2].split(",")]
                rs, ret = [span(t) for _, t in ps], span(m[3])
                if None in rs or ret is None or len(ps) > 3:
                    die(f"{m[1]}: needs one to three parameters and a result, all with ranges")
                f = dict(name=m[1], ps=[n for n, _ in ps], rs=rs, ret=ret, claim=None)
                if note[0] == "units":
                    a, r = note[1].split("->")
                    f["us"], f["ru"] = [unit(u) for u in a.split(",")], unit(r)
                    if len(f["us"]) != len(ps):
                        die(f"{m[1]}: {len(ps)} parameters but {len(f['us'])} units")
                    for (_, _, words), (lo, hi) in zip(f["us"], rs):
                        if words and (lo, hi) != (0, len(words) - 1):
                            die(f"{m[1]}: {len(words)} words for a range of {lo}..{hi}")
                    units.update(zip(f["ps"], f["us"]))
                else:
                    f["claim"], f["us"], f["ru"], f["ret"] = note[1], None, (2, 0, None), (1, 1)
                out.append(f)
            note = None
    for f in out:
        f["us"] = f["us"] or [units.get(p, (2, 0, None)) for p in f["ps"]]
    known = {f["name"]: f for f in out if f["claim"] is None}
    for i, (name, args, want, line) in enumerate(examples):
        f = known.get(name) or die(f"example of an unknown rule: {line}")
        # One input, number 0, for which the kernel compares with the expected result.
        test = f"{name}({', '.join(cell(a, u) for a, u in zip(args, f['us'], strict=True))}) == {cell(want, f['ru'])}"
        out.append(dict(name=f"example_{i}", ps=["example"], rs=[(0, 0)], ret=(1, 1), claim=line, us=[(2, 0, None)], ru=(2, 0, None), test=test))
    if not any(f["claim"] is None for f in out):
        die("no function has a `// units:` line")
    return out


def cell(text, u):
    if u[2]:
        return str(u[2].index(text))
    v = Fraction(text) * 10 ** u[1]
    return str(int(v)) if v.denominator == 1 else die(f"{text} has more than {u[1]} decimals")


def esc(s):
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("{", "\\{").replace("}", "\\}")


def b(s):
    return f'str_lit("{esc(s)}", {len(s.encode())})'


def glue(fs, query):
    o = ["use kinkajou", "use ./rules", "", "fn str_lit (z, n) -> bytes effects(read, write, alloc)", "  b = bytes_new(n + 1)", "  bytes_push(b, z, n)", "  b", ""]
    for f in fs:
        n = len(f["ps"])
        o += [f"fn k_{f['name']} (args, d, n) -> i64 effects(read, write, trap)", "  bad = 0"]
        o += [f"  a{k} = ptr_read_i64(args, {8 * k})" for k in range(n)]
        o += ["  for i in 0..n", "    o = i << 3", "    r = NULL_CELL"]
        o += [f"    x{k} = ptr_read_i64(a{k}, o)" for k in range(n)]
        o += ["    if " + " && ".join(f"x{k} != NULL_CELL" for k in range(n)), "      r = REFUSED"]
        o.append("      if " + " && ".join(f"x{k} >= {lo} && x{k} <= {hi}" for k, (lo, hi) in enumerate(f["rs"])))
        o += ["        r = " + (f.get("test") or f"{f['name']}({', '.join(f'x{k}' for k in range(n))})"),
              f"        if r < {f['ret'][0]} || r > {f['ret'][1]}; r = REFUSED; end", "      end",
              "      if r == REFUSED; bad = 1; end", "    end", "    ptr_write_i64(d, o, r)", "  end", "  bad", ""]
    o += ["const NULL_CELL = 1 << 63", "const REFUSED = (1 << 63) + 1", "", "fn main () effects(read, write, alloc, io, state, trap)",
          "  check = arg_count == 1 && str_eq(arg_ptr(0), arg_len(0), \"--check\", 7)",
          "  c = kj_new(0)"]
    for f in fs:
        ty, sc, _ = f["ru"]
        o.append(f"  r = kj_rule(c, {b(f['name'])}, {b(f['claim']) if f['claim'] else 0}, fn_ref(k_{f['name']}), {ty}, {sc}, {f['ret'][0]}, {f['ret'][1]})")
        for p, (lo, hi), (ty, sc, words) in zip(f["ps"], f["rs"], f["us"]):
            w = "0"
            if words:
                o.append(f"  w = vec_new({len(words)})")
                o += [f"  vec_push(w, {b(x)})" for x in words]
                w = "w"
            o.append(f"  kj_rule_param(r, {b(p)}, {ty}, {sc}, {lo}, {hi}, {w})")
    o += ["  if check", "    t = bytes_new(1024)", f"    ok = kj_check(c, t, {MOST})", "    io_write(1, t)", "    exit(ok == 0)", "  end"]
    parts = re.split(r"\$(\d)", query or "")
    o.append("  q = bytes_new(1024)")
    need = 0
    for i, p in enumerate(parts):
        if i % 2:
            need = max(need, int(p))
            o.append(f"  if arg_count >= {p}; bytes_push(q, arg_ptr({int(p) - 1}), arg_len({int(p) - 1})); end")
        elif p:
            o.append(f"  bytes_push(q, {b(p)})")
    o += [f"  if arg_count != {need} || q.len == 0; io_write(2, \"usage: JOB --check, or JOB with {need} argument(s)\\n\"); exit(2); end",
          "  df = kj_query(c, q)", "  if df == 0; io_write(2, fmt \"kj: {c.err:s}\\n\"); exit(1); end",
          "  exit(kj_print(c, df) == 0)"]
    return "\n".join(o) + "\n"


def sh(*a, **k):
    return subprocess.run(a, capture_output=True, text=True, **k)


def engine(w):
    """kinkajou with rules, in `w`. Paths relative to it keep local names out of programs."""
    shutil.copytree(ROOT / "lib", w / "lib")
    r = sh("git", "apply", HERE / "engine.patch", cwd=w, env={**os.environ, "GIT_CEILING_DIRECTORIES": str(w.parent)})
    if r.returncode:
        die("engine.patch does not fit the engine any more:\n" + r.stderr)


def compile_(rules, query, w):
    text = pathlib.Path(rules).read_text()
    fs = parse(text)
    engine(w)
    (w / "rules.ultra").write_text(text)
    (w / "job.ultra").write_text(glue(fs, query))
    for what in (["check", "rules.ultra"], ["build", "job.ultra", "--lib-dir", "lib", "-o", "job"]):
        r = sh(ULTRA, *what, cwd=w)
        if r.returncode:
            die("the compiler refuses the rules:\n" + (r.stderr + r.stdout).strip())
    return w / "job"


def code(text):
    """The lines of a program, without comments and blank lines."""
    lines = (re.sub(r"\s*//.*", "", l).rstrip() for l in text.split("\n"))
    return [l for l in lines if l.strip()]


def verify(job, rules, w):
    src = w / "s.ultra"
    if sh(ULTRA, "pull", job, "-o", src).returncode:
        die("there is no intact source in this file")
    if sh(ULTRA, "build", "s.ultra", "-o", "again", cwd=w).returncode:
        die("its source does not build")
    if pathlib.Path(job).read_bytes() != (w / "again").read_bytes():
        die("NOT GENUINE: the program is not what its source builds")
    print("genuine: its source builds these exact bytes")
    if rules:
        want = code(pathlib.Path(rules).read_text())
        if not any(code(m) == want for m in re.split(r"#@mod \d+ .*\n", src.read_text())):
            die(f"its rules differ from {rules}")
        print(f"rules:   the same as {rules}")


def main(a):
    if not ULTRA.exists():
        die("run `make` in the project first")
    with tempfile.TemporaryDirectory() as w:
        w = pathlib.Path(w)
        if len(a) == 2 and a[0] == "check":
            return subprocess.run([compile_(a[1], None, w), "--check"]).returncode
        if len(a) == 5 and a[0] == "build" and a[3] == "-o":
            job = compile_(a[1], a[2], w)
            if subprocess.run([job, "--check"]).returncode:
                die("not built, because the rules do not hold")
            shutil.move(job, a[4])
        elif len(a) in (2, 3) and a[0] == "verify":
            verify(a[1], a[2] if len(a) == 3 else None, w)
        else:
            die(__doc__.strip())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
