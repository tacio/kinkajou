#!/usr/bin/env python3
"""Check the module structure of lib/kinkajou, and write the imports.

    tools/modules.py           check; exit 1 if something is wrong
    tools/modules.py --fix     rewrite the `use` lines of every module, then check
    tools/modules.py --graph   print what each module imports, and from where

The rules:

  * lib/kinkajou is cut into layers, one directory each. A module may only use its own
    layer and the ones before it in LAYERS.
  * A module imports exactly the modules whose names it mentions. Ultra itself is
    laxer: behind an umbrella such as lib.ultra a missing import goes unnoticed,
    and an unknown type is not even an error.
  * There are no cycles, no name is defined twice, and none is left unused.
  * Every module compiles on its own.
"""
import collections
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
LIB = ROOT / "lib" / "kinkajou"
LAYERS = ["base", "codec", "geo", "core", "query", "engine", "format"]
UMBRELLA = "lib"

DEF = re.compile(r"^(io|fn|const|struct|enum)[ \t]+([A-Za-z_]\w*)[ \t]*(\([ \t]*\))?", re.M)
USE = re.compile(r"^use [./\w]+\n", re.M)


def strip(text):
    """The code without comments and literals, except for what `fmt` interpolates."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c == "#":
            while i < n and text[i] != "\n":
                i += 1
        elif c == "'":
            i += 4 if text[i + 1] == "\\" else 3
            out.append("0")
        elif c == '"':
            j = i + 1
            while text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            holes = re.findall(r"\{([^{}]*)\}", text[i + 1 : j])
            # Not `(`, which would make a call of the word before the string.
            out.append('"' + " ".join(holes) + '"')
            i = j + 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def without_members(code):
    """Members of an enum are not mentions of the things they are named after."""
    return re.sub(r"^(enum \w+)[^}]*\}", r"\1", code, flags=re.M)


class Module:
    def __init__(self, path):
        self.path = path
        self.name = str(path.relative_to(LIB).with_suffix(""))
        self.layer = self.name.split("/")[0] if "/" in self.name else None
        self.text = path.read_text()
        self.code = without_members(strip(USE.sub("", self.text)))
        self.uses = [
            str((path.parent / u).resolve().relative_to(LIB.resolve()))
            for u in re.findall(r"^use (\.[./\w]+)$", self.text, re.M)
        ]


def mentions(mod, defs):
    """Names that `mod` takes from elsewhere, by module."""
    found = collections.defaultdict(set)
    for m in re.finditer(r"(?<![.\w])[A-Za-z_]\w*", mod.code):
        name = m.group()
        if name not in defs or defs[name][0] == mod.name:
            continue
        where, kind, bare = defs[name]
        after = mod.code[m.end() :]
        if kind in ("io", "fn"):
            # A function and a variable may share a name. It is the function when it
            # is called, or referred to; without parameters it needs no brackets.
            called = after.startswith("(")
            referred = re.search(r"\b(fn_ref|thread_spawn)\($", mod.code[: m.start()])
            plain = bare and not re.match(r"\s*(:|=[^=]|\+=|-=)", after)
            applied = kind == "fn" and re.match(r" +[\w(]", after)
            if not (called or referred or plain or applied):
                continue
        found[where].add(name)
    return found


def link(mod, target):
    a, b = mod.name.split("/")[:-1], target.split("/")
    if a and a[0] == b[0]:
        return "./" + b[-1]
    return "../" * len(a) + target if a else "./" + target


def fix(mods, found):
    order = {layer: i for i, layer in enumerate(LAYERS)}
    for mod in mods.values():
        names = sorted(found[mod.name], key=lambda m: (order[m.split("/")[0]], m))
        lines = "".join(f"use {link(mod, m)}\n" for m in names)
        text = USE.sub("", mod.text).replace("@USES@\n", "")
        # They go below the comment that opens the file.
        head = re.match(r"(?:#.*\n)+", text).group()
        body = text[len(head) :].lstrip("\n")
        new = head + "\n" + (lines + "\n" if lines else "") + body
        if new != mod.text:
            mod.path.write_text(new)


def cycles(found):
    state, stack, out = {}, [], []

    def visit(m):
        state[m] = 1
        stack.append(m)
        for d in sorted(found[m]):
            if state.get(d) == 1:
                out.append(" -> ".join(stack[stack.index(d) :] + [d]))
            elif d not in state:
                visit(d)
        stack.pop()
        state[m] = 2

    for m in sorted(found):
        if m not in state:
            visit(m)
    return out


def load():
    mods = {}
    for path in sorted(LIB.rglob("*.ultra")):
        mod = Module(path)
        mods[mod.name] = mod
    return mods


def main():
    flags = set(sys.argv[1:])
    if flags - {"--fix", "--graph"}:
        sys.exit(__doc__)
    mods = load()
    bad, defs = [], {}
    for mod in mods.values():
        if mod.layer not in LAYERS and mod.name != UMBRELLA:
            bad.append(f"{mod.name}: not in one of the layers {' '.join(LAYERS)}")
        for kind, name, bare in DEF.findall(mod.code):
            if name in defs:
                bad.append(f"{mod.name}: {name} is also defined in {defs[name][0]}")
            defs[name] = (mod.name, kind, bool(bare))
    if bad:
        sys.exit("\n".join(bad))
    found = {m.name: mentions(m, defs) for m in mods.values()}

    if "--fix" in flags:
        fix(mods, found)
        mods = load()
    if "--graph" in flags:
        for name in sorted(found):
            print(name)
            for m in sorted(found[name]):
                print(f"  {m}: {' '.join(sorted(found[name][m]))}")
        return

    rank = {layer: i for i, layer in enumerate(LAYERS)}
    for mod in mods.values():
        need, have = set(found[mod.name]), set(mod.uses)
        for m in sorted(need - have):
            bad.append(f"{mod.name}: `use {link(mod, m)}` is missing, for {' '.join(sorted(found[mod.name][m]))}")
        for m in sorted(have - need):
            bad.append(f"{mod.name}: `use {link(mod, m)}` is not needed")
        for m in sorted(need) if mod.name != UMBRELLA else []:
            if m == UMBRELLA or rank[m.split("/")[0]] > rank[mod.layer]:
                bad.append(f"{mod.name}: uses {m} ({' '.join(sorted(found[mod.name][m]))}), which is in a later layer")
    bad += [f"import cycle: {c}" for c in cycles(found)]

    outside = "".join(
        strip(p.read_text()) for d in ("cli", "tests", "examples") for p in sorted((ROOT / d).glob("*.ultra"))
    )
    words = collections.Counter(re.findall(r"[A-Za-z_]\w*", outside + "".join(m.code for m in mods.values())))
    for name, (where, _, _) in sorted(defs.items()):
        if words[name] == 1 and where != UMBRELLA:
            bad.append(f"{where}: {name} is never used")

    if not bad:
        for mod in mods.values():
            run = subprocess.run(
                [ROOT / ".toolchain" / "ultra", "check", mod.path], capture_output=True, text=True, cwd=ROOT
            )
            if run.returncode:
                bad.append(f"{mod.name}: {(run.stdout + run.stderr).strip()}")
    if bad:
        sys.exit("\n".join(bad))
    print(f"modules ok: {len(mods)} in {len(LAYERS)} layers")


main()
