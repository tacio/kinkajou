# Changing the compiler

Ultra is written in Ultra. kinkajou pins a commit and patches it; `toolchain/README.md` says what the patches add. Patch the compiler when kinkajou needs something that the language cannot
express, not to save a few lines.

## Where a builtin lives

Everything is in the source tree under `lib/compiler`. The patches in `toolchain/` are the best examples:
`0001` adds plain built-ins, `0002` changes how effects are checked, `0003` adds a non-local return,
`0004` a raw system call.

| file | what to add |
|---|---|
| `ir.ultra` | parsing: a name with its number of arguments, or a branch in `__u_parse_atom_context` for special syntax; ends in `__u_emit_builtin c ID args n` |
| `x86_64.ultra` | code: a branch `if bid == ID` in `__nx_emit_builtin`. Up to six arguments arrive in `rdi rsi rdx rcx r8 r9`, the result goes to `rax` |
| `targets.ultra` | the new id in `native_target_supports`, so that other targets refuse it. Without that they silently yield 0 |
| `tests/lang/*.ultra` | a test; `toolchain/build.sh` has to run it |

Our ids are 198, 199, 217 to 219, 228, 229, 248 and 249. Search for the next one before taking it; upstream took several of our old
ones. A new builtin also needs its effects in `__u_builtin_effects`; without that it asks for all six.

The compiler's own source is compiled by the published seed, which has none of our builtins. So the compiler must not use
them itself.

`r15` points to the state of the thread in memory; `active_alloc_off` is where its allocator is, and the eight bytes after
that are ours, for `try_quit`. `rbx rbp r12 r13 r14` belong to the caller, as in C.

## Workflow

```bash
W=$(mktemp -d); C=.toolchain/cache; R=$PWD
mkdir $W/src && git -C $C/src.git archive $(sed -n 's/^COMMIT=//p' toolchain/build.sh) | tar -x -C $W/src
cd $W/src && git init -q && git add -A && git -c user.name=x -c user.email=x@x commit -qm base
for p in $R/toolchain/*.patch; do git apply $p; git add -A; git -c user.name=x -c user.email=x@x commit -qm "$(basename $p)"; done
# ... edit, then
git diff > $R/toolchain/0005-what-it-adds.patch    # tests included: git add -N them first
cd $R && toolchain/build.sh      # seed -> stage 1 -> 2 -> 3; stages 2 and 3 must be identical
```

`build.sh` rebuilds when a patch changes, takes a few seconds and replaces `.toolchain/ultra` only if the bootstrap reaches
its fixed point and the tests pass. Then:

1. `.claude/skills/ultra/scripts/facts.py`: does the language still behave as this skill says?
2. `make -j test`. A patch that only adds something must leave `./kj` identical: compare `sha256sum kj` before and after.
3. Document the addition in `toolchain/README.md`.

## Trying what else Ultra has

The library of Ultra (`actor`, `fiber`, `storage`, `net`, `std/dst` and more) is not in `.toolchain`, so `use actor` is not found.
Unpack the source as above, without the patches, and build with `--lib-dir $W/src/lib`. Before calling something broken:

- Some of its tests start a compiler, named by `ULTRA_ULTRAC` and `ULTRA_TEST_COMPILER`. They want `ultrac`, which is
  `.toolchain/cache/seed`, and end with 127 when they find none, or 2 when they get our `ultra`, which takes other arguments.
- What a README or a comment promises may not be there. Read the function: see `storage/wal` in `docs/ultra-notes.md`.

## Sending something upstream

Only when the user asks for it. `docs/ultra-notes.md` lists what was sent. Pull requests are off: push a branch to the fork
`tacio/ultralang` and open an issue with a link to the diff and the lines to cherry-pick it.

1. Work on a clone of the newest `main`, not on ours, and see that nobody has reported or fixed it.
2. Add a test that fails without the change. Tests for one system ask for `native_image_target`: 4 is Linux on x86-64.
3. Build stages 1 to 3 with and without the change. Then run the tests of `lib`, `tests/lang` and `tests/compiler` with both, and
   compare. Use `ultra test`: `ultrac test` goes through C unless it gets `--native`, and so tests nothing of ours. Set
   `ULTRA_ULTRAC` and `ULTRA_TEST_COMPILER` as above. One file per process, ten at a time, takes about two minutes.
4. Say what was not run. The author works on macOS, so what we can add is Linux.

## Moving to a newer commit

We are on v0.89, commit `553ab6b`, and moved there on 2026-12-25. `toolchain/README.md` says what we found when we last looked at
a newer one, and what the move will take. To move again, change `COMMIT` in `build.sh`, and the seed
with its hash (`SHA256SUMS` of the release). Prefer a tagged version. First try it in a scratch folder:

1. Does it bootstrap? Build stages 1 to 3 without our patches and compare 2 and 3. For a day in December 2026 nothing did.
2. What has changed? `facts.py --build "path/to/s1 build --native" --lib path/to/lib` runs the facts against it and
   prints those that no longer hold.
3. Do the patches still apply, and are our ids free? What can go, because Ultra has it now?
4. `ultra tidy --only legacy-syntax` rewrites old syntax. Then compile every module alone, with `tools/modules.py`; the first
   error of each says what else has changed.

When a change needs an answer for every function, let the compiler give it. For the move to `effects(...)` a scratch copy of it
had 25 more lines in `__u_check_effects`: a loop that collects what each function needs until nothing changes, and prints
it. That was exact for all 700 functions, in one run.
