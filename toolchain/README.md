# The compiler

floe builds with UltraLang at commit `75a9184` plus the patch in this directory. `build.sh` fetches the seed
compiler of release v0.83.0 (checking its SHA-256) and the source, applies the patch, and bootstraps until the
compiler reproduces itself. The result goes to `.toolchain/`; nothing is installed.

## What the patch adds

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

## Before proposing it upstream

- **Rebase.** Later commits require functions to declare their effects, which changes the signatures these
  functions would need, and floe's own code with them. That is why the commit is pinned.
- **Other targets.** ARM64, WebAssembly, the C backend and the JIT need their versions.
- **A design discussion.** Bit patterns in an `i64` were the smallest change that works. The author may well prefer
  a real float type.
- **License.** The repository had none at this commit. Ask the author first.
