# Changing the compiler

Ultra is written in Ultra. kinkajou pins a commit and patches it; `toolchain/README.md` says what the patches add and what is
missing before they could be proposed upstream. Patch the compiler when kinkajou needs something that the language cannot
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

Our ids are 230 to 246. Search for the next one before taking it; upstream took two of our old ones. A new builtin also
needs its effects in `__u_builtin_effects`; without that it asks for all six.

The compiler's own source is compiled by the published seed, which has none of our builtins. So the compiler must not use
them itself.

## Workflow

```bash
W=$(mktemp -d); C=.toolchain/cache; R=$PWD
mkdir $W/src && git -C $C/src.git archive $(sed -n 's/^COMMIT=//p' toolchain/build.sh) | tar -x -C $W/src
cd $W/src && git init -q && git add -A && git -c user.name=x -c user.email=x@x commit -qm base
for p in $R/toolchain/*.patch; do git apply $p; git add -A; git -c user.name=x -c user.email=x@x commit -qm "$(basename $p)"; done
# ... edit, then
git diff > $R/toolchain/0003-what-it-adds.patch
cd $R && toolchain/build.sh      # seed -> stage 1 -> 2 -> 3; stages 2 and 3 must be identical
```

`build.sh` rebuilds when a patch changes, takes a few seconds and replaces `.toolchain/ultra` only if the bootstrap reaches
its fixed point and the tests pass. Then:

1. `.claude/skills/ultra/scripts/facts.py`: does the language still behave as this skill says?
2. `make -j test`. A patch that only adds something must leave `./kj` identical: compare `sha256sum kj` before and after.
3. Document the addition in `toolchain/README.md`.

## Moving to a newer commit

We are on `8227b69`, and moved there on 2026-12-24. To move again, change `COMMIT` in `build.sh`, and the seed with its hash
if the release changed. First try the commit in a scratch folder:

1. Does it bootstrap? Build stages 1 to 3 without our patches and compare 2 and 3. On 2026-12-24 everything from `1fb31ad`
   to `17bf75b` crashed in stage 3 on Linux x86-64.
2. What has changed? `facts.py --build "path/to/s1 build --native" --lib path/to/lib` runs the facts against it and
   prints those that no longer hold.
3. What can go? Main has a native `f64`, `fn_ref` and `call_ind`, so most of our patches; `toolchain/README.md` says what is
   still missing.

Expect to touch every file: `io` is becoming `fn`, comments start with `//`, and structs have their natural layout, so nothing
may assume eight bytes per field.

When a change needs an answer for every function, let the compiler give it. For the move to `effects(...)` a scratch copy of it
had 25 more lines in `__u_check_effects`: a loop that collects what each function needs until nothing changes, and prints
it. That was exact for all 700 functions, in one run.
