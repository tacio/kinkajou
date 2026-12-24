#!/usr/bin/env python3
"""Add the effects that functions are missing, until everything compiles.

    tools/effects.py              the library, the command, tests and examples
    tools/effects.py FILE...      these programs

Ultra reports one function per run, and an effect that a function gains has to be
declared by everyone who calls it. This repeats the compiler until it is quiet.
It only adds. An effect that is no longer needed stays until you remove it: to get
the exact list of a function, set it to `effects(pure)` and run this.
"""
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
ORDER = ["read", "write", "alloc", "io", "state", "trap"]
MISSING = re.compile(r"(\S+\.ultra):(\d+): effect contract violated in (\w+): (?:missing|declared).*?(?:requires effects\((.*)\))?$", re.M)
HEADER = re.compile(r"^((?:io|fn|tx) \w+ \([^()]*\)(?: -> [^\s#]+)?)(?: effects\(([^)]*)\))?(.*)$")


def names(text):
    return {e.strip() for e in (text or "").split(",")} - {"", "pure"}


def fix(main):
    n = 0
    while True:
        r = subprocess.run([ROOT / ".toolchain/ultra", "check", main, "--lib-dir", "lib"], cwd=ROOT, capture_output=True, text=True)
        if r.returncode == 0:
            return n
        m = MISSING.search(r.stdout + r.stderr)
        if not m:
            sys.exit((r.stdout + r.stderr).strip())
        path, line = ROOT / m[1], int(m[2]) - 1
        lines = path.read_text().split("\n")
        h = HEADER.match(lines[line])
        if not h:
            sys.exit(f"{m[1]}:{m[2]}: cannot read this header: {lines[line]}")
        all_ = names(h[2]) | names(m[4])
        new = f"{h[1]} effects({', '.join(e for e in ORDER if e in all_) or 'pure'}){h[3]}"
        if new == lines[line]:
            sys.exit(m[0])
        print(f"{m[1]}:{m[2]}: {m[3]}: {', '.join(e for e in ORDER if e in all_) or 'pure'}")
        lines[line] = new
        path.write_text("\n".join(lines))
        n += 1


mains = sys.argv[1:] or ["cli/main.ultra", *sorted(str(p.relative_to(ROOT)) for d in ("tests", "examples") for p in (ROOT / d).glob("*.ultra"))]
print(f"{sum(fix(m) for m in mains)} functions changed")
