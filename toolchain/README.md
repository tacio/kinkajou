# The compiler

kinkajou builds with UltraLang at commit `75a9184` plus the patches in this directory. `build.sh` fetches the seed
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

`fn_call` cannot check the number of arguments: too few leave the rest of the parameters undefined. It has the same
targets as the arithmetic above, and `tests/lang/fn_refs.ultra` tests it.

## What upstream has now

Upstream has since gone its own way, and mostly a better one. As of 2026-12-24 its main branch has a native `f64` type,
`fn_ref` with `call_ind`, and the MIT license, which this commit is older than. What is left of the patches there:

- `io_pread`, `umulh`, `clz` and `ctz`, for which there is no replacement yet.
- `call_ind` takes four arguments and refuses functions that do I/O. We need five, and I/O.

So the next step is to move to a newer commit and drop what it makes unnecessary, not to propose these patches. That
changes every signature, because functions have to declare their effects now.
[docs/ultra-notes.md](../docs/ultra-notes.md) has the details, and what else we would like to show the author.
