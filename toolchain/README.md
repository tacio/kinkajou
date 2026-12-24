# The compiler

floe builds with UltraLang at commit `75a9184` plus the patches in this directory. `build.sh` fetches the seed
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

## Before proposing it upstream

- **Rebase.** Later commits require functions to declare their effects, which changes the signatures these
  functions would need, and floe's own code with them. That is why the commit is pinned.
- **Other targets.** ARM64, WebAssembly, the C backend and the JIT need their versions of both patches.
- **A design discussion.** Bit patterns in an `i64` were the smallest change that works. The author may well prefer
  a real float type, and typed references such as `Ref<fn(i64, i64)>` that let the compiler count arguments.
- **License.** The repository had none at this commit. Ask the author first.
