# Changing the compiler

Ultra is written in Ultra. floe pins a commit and patches it; `toolchain/README.md` says what the patches add and what is
missing before they could be proposed upstream. Patch the compiler when floe needs something that the language cannot
express, not to save a few lines.

## Where a builtin lives

Everything is in the source tree under `lib/compiler`. The patches in `toolchain/` are the best examples:
`0001` adds plain instructions, `0002` adds syntax of its own.

| file | what to add |
|---|---|
| `ir.ultra` | parsing: a name with its number of arguments, or a branch in `__u_parse_atom_context` for special syntax; ends in `__u_emit_builtin c ID args n` |
| `x86_64.ultra` | code: a branch `if bid == ID` in `__nx_emit_builtin`. Up to six arguments arrive in `rdi rsi rdx rcx r8 r9`, the result goes to `rax` |
| `targets.ultra` | the new id in `native_target_supports`, so that other targets refuse it. Without that they silently yield 0 |
| `tests/lang/*.ultra` | a test; `toolchain/build.sh` has to run it |

Our ids are 210 to 226. Search for the next one before taking it.

The compiler's own source is compiled by the published seed, which has none of our builtins. So the compiler must not use
them itself.

## Workflow

```bash
W=$(mktemp -d); C=.toolchain/cache; R=$PWD
mkdir $W/src && git -C $C/src.git archive 75a918424e66650ec3d7e82929e6dd3bd0d7466d | tar -x -C $W/src
cd $W/src && git init -q && git add -A && git -c user.name=x -c user.email=x@x commit -qm base
for p in $R/toolchain/*.patch; do git apply $p; git add -A; git -c user.name=x -c user.email=x@x commit -qm "$(basename $p)"; done
# ... edit, then
git diff > $R/toolchain/0003-what-it-adds.patch
cd $R && toolchain/build.sh      # seed -> stage 1 -> 2 -> 3; stages 2 and 3 must be identical
```

`build.sh` rebuilds when a patch changes, takes a few seconds and replaces `.toolchain/ultra` only if the bootstrap reaches
its fixed point and the tests pass. Then:

1. `.claude/skills/ultra/scripts/facts.py`: does the language still behave as this skill says?
2. `make -j test`. A patch that only adds something must leave `./floe` identical: compare `sha256sum floe` before and after.
3. Document the addition in `toolchain/README.md`.

## Moving to a newer commit

Change `COMMIT` in `build.sh`, and the seed with its hash if the release changed. Later commits require functions to declare
their effects, so expect to touch most signatures. Run `facts.py` first: it lists what has changed.
