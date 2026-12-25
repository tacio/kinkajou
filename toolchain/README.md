# The compiler

kinkajou builds with UltraLang v0.89, commit `553ab6b`, plus the patches in this directory. `build.sh` fetches the seed
compiler of that release (checking its SHA-256) and the source, applies the patches, and bootstraps until the
compiler reproduces itself. The result goes to `.toolchain/`; nothing is installed. UltraLang is under the MIT license.

## What the patches add

### Built-in functions

`0001-builtins.patch` adds what kinkajou needs and Ultra lacks, for Linux on x86-64. Each becomes a few machine
instructions.

| | |
|---|---|
| `umulh(a, b)` | high half of an unsigned 128-bit product |
| `clz(x)`, `ctz(x)` | leading and trailing zeros, 64 for 0 |
| `io_pread(fd, p, n, off)` | read at a position, so that threads can share a file |
| `mem_map(n)` | n bytes of new, zeroed memory from the system, or 0 if there is none |
| `mem_unmap(p, n)` | give them back |

On any other target the compiler refuses to compile them rather than produce wrong results.
`tests/lang/kj_builtins.ultra` in the patch tests them, and `build.sh` runs it.

### References to functions with any effects

Ultra can call a function through a reference, with `fn_ref(f)` and `call_ind(r, ...)`, but only one that reads, writes
and allocates. A file reader also does I/O. `0002-references-with-any-effect.patch` lets `fn_ref` point to any function. In
return `call_ind` needs the effects of every function whose address is taken anywhere in the program, because it might
call any of them. `tests/lang/fn_refs_any_effect.ultra` tests it.

One of Ultra's own tests, `fn_ref_effect_bounds_and_stored_handler_rejection`, asserts the rule that this patch changes,
and fails with it.

## Moving on

Upstream changes by the hour. [references/compiler.md](../.claude/skills/ultra/references/compiler.md) of the `ultra`
skill says how to try a newer version. The commits we tried from `1fb31ad` to `17bf75b`, both of 2026-12-24, could not build
themselves on Linux x86-64. v0.88.2, v0.89 and `4d2d91f` of 2026-12-25 can.

[docs/ultra-notes.md](../docs/ultra-notes.md) has what we would like to show the author.
