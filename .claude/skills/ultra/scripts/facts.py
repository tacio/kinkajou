#!/usr/bin/env python3
"""Check what the skill says about Ultra against the compiler.

    facts.py                                              the pinned compiler
    facts.py --build "path/to/s1 build --native" --lib path/to/lib    another one

A function in facts.txt that does not declare its effects is given all of them, or
`pure` if it is a `fn`, to keep the programs short.

facts.txt has a program per fact. After its `=== name` comes what to expect:

    out TEXT      it prints exactly this, with \\n for a new line
    exit N        it ends with this code
    error TEXT    it does not compile, and the message has this in it
    not TEXT      it compiles, but does not print this: the result is garbage or a crash
    check TEXT    `ultra check` says this; only with the pinned compiler

A line `@@ file.ultra` starts another file next to it.
"""
import argparse
import concurrent.futures
import pathlib
import re
import shlex
import subprocess
import sys
import tempfile

import probe


ap = argparse.ArgumentParser()
ap.add_argument("--build")
ap.add_argument("--lib", type=pathlib.Path, default=probe.ROOT / "lib")
opt = ap.parse_args()
BUILD = shlex.split(opt.build) if opt.build else [probe.ULTRA, "build"]
BUILD[0] = pathlib.Path(BUILD[0]).resolve()
ALL = " effects(read, write, alloc, io, state, trap)"


def adapt(text):
    text = re.sub(r"^(io \w+ \([^()]*\)(?: -> \S+)?)$", r"\1" + ALL, text, flags=re.M)
    return re.sub(r"^(fn \w+ \([^()]*\) -> \S+)$", r"\1 effects(pure)", text, flags=re.M)


def check(fact):
    name, kind, want, body = fact
    want = want.replace("\\n", "\n")
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        first, *more = re.split(r"^@@ (\S+)\n", body, flags=re.M)
        (d / "main.ultra").write_text(adapt(first))
        for file, text in zip(more[::2], more[1::2]):
            (d / file).parent.mkdir(exist_ok=True)
            (d / file).write_text(adapt(text))
        if kind == "check":
            r = subprocess.run([probe.ULTRA, "check", d / "main.ultra"], capture_output=True, text=True)
            ok, out, code = True, r.stdout + r.stderr, r.returncode
        else:
            ok, out, code = probe.run(d / "main.ultra", cwd=d, build=BUILD, lib=opt.lib.resolve())
    out = out.strip()
    good = {
        "out": ok and out == want and code == 0,
        "exit": ok and str(code) == want,
        "error": not ok and want in out,
        "not": ok and out != want,
        "check": want in out,
    }[kind]
    return name, good, f"expected {kind} {want!r}, got {out!r}, " + (f"exit {code}" if ok else "does not compile")


text = (pathlib.Path(__file__).parent / "facts.txt").read_text()
facts = re.findall(r"^=== (\w+)\n(out|exit|error|not|check) ?([^\n]*)\n(.*?)(?=^=== |\Z)", text, re.S | re.M)
assert len(facts) == len(re.findall(r"^===", text, re.M)), "a fact does not say what to expect"
if opt.build:
    facts = [f for f in facts if f[1] != "check"]
with concurrent.futures.ThreadPoolExecutor(6) as pool:
    results = list(pool.map(check, facts))
for name, good, why in results:
    if not good:
        print(f"{name}: {why}")
bad = sum(not good for _, good, _ in results)
print(f"{len(facts) - bad} of {len(facts)} facts hold")
sys.exit(bad > 0)
