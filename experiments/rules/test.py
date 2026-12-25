#!/usr/bin/env python3
"""Test the prototype, and measure how many wrong rules it catches. Takes about 20 seconds."""
import pathlib
import random
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

HERE = pathlib.Path(__file__).resolve().parent
RULES = HERE / "rules/commission.ultra"
TEXT = RULES.read_text()
QUERY = "$1 | with c = commission(tier, sale)"
failures = 0


def tool(*a):
    r = subprocess.run([sys.executable, HERE / "rules.py", *map(str, a)], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def expect(name, good, seen=""):
    global failures
    failures += not good
    print(f"ok   {name}" if good else f"FAIL {name}\n{seen}")


def check(text, d, name):
    p = d / f"{name}.ultra"
    p.write_text(text)
    return tool("check", p)


def by_hand(tier, sale):
    """The rule again, written independently, on exact decimals."""
    rate = "0.050" if sale < 500 else "0.080" if sale < 800 else "0.150" if tier == "gold" else "0.100"
    return sale * Decimal(rate)


def mistakes(d):
    for name, old, new, says in [
        ("a boundary off by one", "sale < 80000", "sale <= 80000", "commission(gold, 800.00) = 120"),
        ("tiers mixed up", "tier == GOLD", "tier < GOLD", "a higher tier never earns less"),
        ("a rate that is too high", "GOLD) 150 100", "GOLD) 160 100", "nobody gets more than 15% of a sale"),
        ("a larger sale that earns less", "return 80;", "return 120;", "a larger sale never earns less"),
    ]:
        assert TEXT.count(old) == 1
        code, out = check(TEXT.replace(old, new), d, "mistake")
        expect(f"finds {name}", code == 1 and any("BROKEN" in l and says in l for l in out.split("\n")), out)
    code, out = check(TEXT.replace("  if sale < 50000;", "  println \"{sale}\"\n  if sale < 50000;"), d, "impure")
    expect("refuses a rule that does more than compute", code == 1 and "effect" in out, out)
    code, out = tool("check", HERE / "rules/change.ultra")
    expect("shows who loses by a change", code == 1 and "tier = basic, sale = 800.00" in out, out)


def values(d):
    job = d / "job"
    code, out = tool("build", RULES, QUERY, "-o", job)
    expect("builds a program", code == 0, out)
    rnd = random.Random(7)
    edges = ["0.00", "499.99", "500.00", "799.99", "800.00", "10000.00"]
    rows = [(rnd.choice(["basic", "silver", "gold", ""]), rnd.choice(edges) if rnd.random() < 0.1 else f"{rnd.randint(0, 1000000) / 100:.2f}") for _ in range(200_000)]
    (d / "s.csv").write_text("tier,sale\n" + "".join(f"{t},{s}\n" for t, s in rows))
    r = subprocess.run([job, d / "s.csv"], capture_output=True, text=True)
    got = [l.split(",")[2] for l in r.stdout.split("\n")[1:-1]]
    want = [by_hand(t, Decimal(s)) if t else None for t, s in rows]
    same = len(got) == len(want) and all((g == "") if w is None else (g != "" and Decimal(g) == w) for g, w in zip(got, want))
    expect(f"gives the same results as Python for {len(rows):,} sales", same, r.stderr)
    for name, row, says in [("an unknown tier", "bronze,5.00", "basic, silver or gold"), ("a sale out of range", "gold,10000.01", "0.00 to 10000.00"),
                            ("too many decimals", "gold,1.005", "dec(2)"), ("a float", "gold,1e-3", "dec(2)")]:
        (d / "bad.csv").write_text(f"tier,sale\n{row}\n")
        r = subprocess.run([job, d / "bad.csv"], capture_output=True, text=True)
        expect(f"refuses {name}", r.returncode == 1 and says in r.stderr, r.stdout + r.stderr)
    return job


def genuine(job, d):
    code, out = tool("verify", job, RULES)
    expect("recognizes a genuine program", code == 0, out)
    # The threshold 80000 in the machine code, not in the source that is stored with it.
    raw = job.read_bytes()
    at = [m.start() for m in re.finditer(re.escape((80000).to_bytes(4, "little")), raw)]
    expect("finds the threshold in the machine code", len(at) > 0)
    fake = bytearray(raw)
    for i in at:
        fake[i : i + 4] = (90000).to_bytes(4, "little")
    (d / "fake").write_bytes(fake)
    code, out = tool("verify", d / "fake", RULES)
    expect("exposes a program with another threshold", code == 1 and "NOT GENUINE" in out, out)


def altered(d):
    """Every number one up, one down, doubled, halved and zero, and some operators swapped."""
    lines, muts = TEXT.split("\n"), []
    end = next(i for i, l in enumerate(lines) if l.startswith("// always"))
    for n, l in enumerate(lines[:end]):
        if l.startswith(("//", "fn")) or not l.strip():
            continue
        for m in re.finditer(r"(?<![\w.])\d+(?!\w)", l):
            v = int(m[0])
            muts += [(n, l[: m.start()] + str(w) + l[m.end() :]) for w in sorted({v - 1, v + 1, v * 2, v // 2, 0} - {v}) if w >= 0]
        muts += [(n, l.replace(a, b, 1)) for a, b in ((" < ", " <= "), (" < ", " > "), (" == ", " != "), (" * ", " + ")) if a in l]

    def run(k):
        n, l = muts[k]
        text = "\n".join([*lines[:n], l, *lines[n + 1 :]])
        code, out = check(text, d, f"m{k}")
        broken = [x for x in out.split("\n") if x.startswith("BROKEN")]
        assert code == 0 or broken, out
        return code != 0, any(" = " not in x for x in broken)

    with ThreadPoolExecutor(4) as pool:
        res = list(pool.map(run, range(len(muts))))
    every, alone = sum(a for a, _ in res), sum(b for _, b in res)
    print(f"     {len(muts)} altered rules: {alone} caught by ranges and promises, {every} with the examples as well")
    expect("catches every altered rule", every == len(muts))


with tempfile.TemporaryDirectory() as tmp:
    tmp = pathlib.Path(tmp)
    mistakes(tmp)
    genuine(values(tmp), tmp)
    altered(tmp)
sys.exit(failures > 0)
