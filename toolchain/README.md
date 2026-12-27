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

### Calls that can be quit

Ultra has no exceptions, and an allocator that has nothing left to give is called from deep inside everything else.
`0003-calls-that-can-be-quit.patch` adds the way out:

| | |
|---|---|
| `call_ind(try_ref, f, a, b, c)` | the same as `f(a, b, c)` |
| `try_quit(v)` | the innermost such call on this thread returns `v` at once. Without one it does nothing and returns 0 |

`try_ref` is the address of a few instructions that note where the stack is before they call `f`. To its caller the call
looks like any other, whichever way it ends, so nothing else in the compiler has to know. Whatever was going on inside is
dropped as it is: locks stay locked and files open. [base/heap](../lib/kinkajou/base/heap.ultra) has the only use of it.
`tests/lang/kj_try.ultra` tests it.

### System calls

`0004-system-calls.patch` adds `sys_call(nr, a, b, c, d, e)`: any system call of Linux, with up to five arguments, and what it
answers. An error is a negative number, so unlike with `io_write` one can say what went wrong. It needs all six effects,
because it may do anything, and passes addresses on unseen. [base/draft](../lib/kinkajou/base/draft.ultra) uses it to
replace files safely, which takes a flush, permissions and links, and to ask an open file what it is.
`tests/lang/kj_sys_call.ultra` tests it.

### A test that fails

One of Ultra's own tests, `fn_ref_effect_bounds_and_stored_handler_rejection`, asserts the rule that this patch changes,
and fails with it (`0002`).

## Moving on

Upstream changes by the hour. [references/compiler.md](../.claude/skills/ultra/references/compiler.md) of the `ultra`
skill says how to try a newer version. The commits we tried from `1fb31ad` to `17bf75b`, both of 2026-12-24, could not build
themselves on Linux x86-64. v0.88.2, v0.89, `4d2d91f` of 2026-12-25 and `8aa3749` of 2026-12-26 can.

On 2026-12-26 we looked at `8aa3749`, 312 commits after v0.89, and stayed. There was no release since; the code generator had
a new register allocator and optimizer, a day old, with several fixes for wrong code right after it; patches `0001` and
`0002` conflict; and 13 of the 77 facts about the language had changed. What the move will take:

- `mod`, `sel`, `str_eq`, `vec_len x` and `#` comments are gone. `ultra tidy` rewrites most of that.
- A variable or a parameter that is declared `i64` no longer takes a struct. Without a type it does, and so does a field,
  which is what kinkajou mostly uses to hand things through layers that must not know their type.
- `0001` and `0002` have to be redone by hand. All four are still needed.

Worth it for ranges that are checked, effects that are all reported at once, `==` for text, and floats that print.
**Move with the next release, and before milestone 0.5.**

[docs/ultra-notes.md](../docs/ultra-notes.md) has what we would like to show the author.
