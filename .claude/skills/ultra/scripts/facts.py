#!/usr/bin/env python3
"""Check what the skill says about Ultra against the compiler.

facts.txt has a program per fact. After its `=== name` comes what to expect:

    out TEXT      it prints exactly this, with \\n for a new line
    exit N        it ends with this code
    error TEXT    it does not compile, and the message has this in it
    not TEXT      it compiles, but does not print this: the result is garbage or a crash

A line `@@ file.ultra` starts another file next to it.
"""
import concurrent.futures
import pathlib
import re
import sys
import tempfile

import probe


def check(fact):
    name, kind, want, body = fact
    want = want.replace("\\n", "\n")
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        first, *more = re.split(r"^@@ (\S+)\n", body, flags=re.M)
        (d / "main.ultra").write_text(first)
        for file, text in zip(more[::2], more[1::2]):
            (d / file).parent.mkdir(exist_ok=True)
            (d / file).write_text(text)
        ok, out, code = probe.run(d / "main.ultra", cwd=d)
    out = out.strip()
    good = {
        "out": ok and out == want and code == 0,
        "exit": ok and str(code) == want,
        "error": not ok and want in out,
        "not": ok and out != want,
    }[kind]
    return name, good, f"expected {kind} {want!r}, got {out!r}, " + (f"exit {code}" if ok else "does not compile")


text = (pathlib.Path(__file__).parent / "facts.txt").read_text()
facts = re.findall(r"^=== (\w+)\n(out|exit|error|not) ?([^\n]*)\n(.*?)(?=^=== |\Z)", text, re.S | re.M)
assert len(facts) == len(re.findall(r"^===", text, re.M)), "a fact does not say what to expect"
with concurrent.futures.ThreadPoolExecutor(6) as pool:
    results = list(pool.map(check, facts))
for name, good, why in results:
    if not good:
        print(f"{name}: {why}")
bad = sum(not good for _, good, _ in results)
print(f"{len(facts) - bad} of {len(facts)} facts hold")
sys.exit(bad > 0)
