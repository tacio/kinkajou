#!/usr/bin/env python3
"""Compile and run a snippet of Ultra: from standard input, or the file named.

    probe.py <<'END' ... END      add `use kinkajou` to try the engine's own functions
    probe.py file.ultra [args]

Prints what the program prints, and its exit code. A program that crashes shows a
negative one. Gives up after ten seconds.
"""
import os
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[4]
ULTRA = ROOT / ".toolchain" / "ultra"


def run(main, args=(), cwd=None, build=(ULTRA, "build"), lib=ROOT / "lib"):
    """(compiled?, output, exit code)"""
    exe = str(main) + ".bin"
    c = subprocess.run([*build, main, "--lib-dir", lib, "-o", exe], capture_output=True, text=True)
    if c.returncode:
        return False, (c.stdout + c.stderr).replace(str(pathlib.Path(main).parent) + "/", ""), c.returncode
    try:
        r = subprocess.run([exe, *args], capture_output=True, cwd=cwd, timeout=10)
    except subprocess.TimeoutExpired:
        return True, "(still running after 10 s)", None
    finally:
        os.unlink(exe)
    return True, (r.stdout + r.stderr).decode(errors="replace"), r.returncode


if __name__ == "__main__":
    if not ULTRA.exists():
        sys.exit("no compiler yet: run make first")
    with tempfile.TemporaryDirectory() as d:
        if len(sys.argv) > 1:
            text = pathlib.Path(sys.argv[1]).read_text()
        else:
            text = sys.stdin.read()
        main = pathlib.Path(d) / "probe.ultra"
        main.write_text(text)
        ok, out, code = run(main, sys.argv[2:])
        print(out, end="" if out.endswith("\n") else "\n")
        print(f"[exit {code}]" if ok else "[does not compile]")
