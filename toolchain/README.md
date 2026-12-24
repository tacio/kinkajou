# The compiler

kinkajou builds with UltraLang at commit `8227b69` plus the patches in this directory. `build.sh` fetches the seed
compiler of release v0.83.0 (checking its SHA-256) and the source, applies the patches, and bootstraps until the
compiler reproduces itself. The result goes to `.toolchain/`; nothing is installed.

## What the patches add

### Hardware intrinsics

`0001-hardware-intrinsics.patch` adds built-in functions that each become a few machine instructions, for Linux on
x86-64. Floats are their bit patterns in an `i64`, so the type system stays as it is.

| | |
|---|---|
| `fadd fsub fmul fdiv fsqrt` | IEEE double arithmetic |
| `flt fle feq` | comparisons, 0 when either side is NaN |
| `i2f f2i` | conversion; `f2i` truncates |
| `f32to64 f64to32` | to and from single precision |
| `umulh` | high half of an unsigned 128-bit product |
| `clz ctz` | leading and trailing zeros, 64 for 0 |
| `io_pread(fd, p, n, off)` | read at a position, so that threads can share a file |

All but `io_pread` also have code for Windows on x86-64, which has not been run. On any other target the compiler
refuses to compile them rather than produce wrong results. `tests/lang/hw_intrinsics.ultra` in the patch tests them,
and `build.sh` runs it.

### Function references

`0002-function-references.patch` makes functions values. Ultra could already take the address of a function, but only
inside `thread_spawn`.

| | |
|---|---|
| `fn_ref(f)` | the address of `f`, an `io` function, as an `i64` |
| `fn_call(r, a, ...)` | call it, with up to five arguments |

`fn_call` cannot check the number of arguments: too few leave the rest of the parameters undefined. Nobody knows what the
function will do either, so a caller has to declare every effect, as Ultra asks for `thread_spawn`. It has the same
targets as the arithmetic above, and `tests/lang/fn_refs.ultra` tests it.

## Why this commit

`8227b69` is the last one that works for us. Every later commit we tried, up to `17bf75b` of 2026-12-24 14:48, crashes on
Linux x86-64 while it compiles itself; the first is the one right after, `1fb31ad`. Upstream changes by the hour, so try again
from time to time.

What moving on would bring, as of that day:

- **The MIT license**, which the author added to the repository an hour after our commit.
- A native `f64` type, and `fn_ref` with `call_ind`. They would replace most of our patches, except:
  - `io_pread`, `umulh`, `clz` and `ctz`, for which there is nothing yet;
  - `call_ind` takes four arguments and refuses functions that do I/O. We need five, and I/O.
- More changes to every file: `io` becomes `fn`, comments start with `//`, and fields of a struct get their natural width.

[docs/ultra-notes.md](../docs/ultra-notes.md) has the details, and what else we would like to show the author.
