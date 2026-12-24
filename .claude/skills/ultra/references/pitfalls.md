# Pitfalls

Each was reproduced with the pinned compiler; `scripts/facts.py` has the programs. "Silent" means that it compiles.

## Strings

| you write | what happens |
|---|---|
| `"{f("x")}"`, `"{map_get_i64(m, "k", 0)}"` | silent: the string ends at the inner quote and prints `{f(` |
| `f("x")` where `f (b: bytes)` | silent: the characters are read as if they were a `bytes` header |
| `f(b[..5])` where `f (b: bytes)` | silent: a garbage length, or a crash |
| `m = b[..5]` then `m.len` | error, "field access on non-struct variable" |
| `a == b` for two `bytes` | silent: compares addresses; use `str_eq(a, b)` |
| `p = bytes_ptr(b)`, then pushing to `b` | silent: `p` may point to the old memory. Handles stay valid |

Builtins such as `bytes_push(b, "x")`, `file_read("x")` and `io_write(1, "x")` do take literals. A NUL inside a literal is
kept. Every `fmt` makes a new `bytes`, and nothing frees it. `{{` and `}}` print braces.

## Statements

| you write | what happens |
|---|---|
| `if a; x = 1; else s.f = 2; end` | error, "undefined identifier". `else x = 2` and `else f(s)` are fine; put a field on its own line |
| a call spread over several lines | error, "unclosed '('": a statement is one line |
| `if x & 1 == 0` | silent: means `x & (1 == 0)` |
| `for i in 0..v.len` while pushing to `v` | the bound is taken once, before the loop |
| changing `i` inside `for i in ...` | works, and skips |
| a variable set only in a branch not taken | silent: it is 0. Variables belong to the whole function |
| `io main ()` without `exit(0)` | the last value is the exit code, so `println` last means a random-looking one |

`if` and `match` at the end of a function give its result, as do their one-line forms. `&&` and `||` stop early and give 0 or 1.

## Numbers

| | |
|---|---|
| `x / 0`, `x % 0` | 0, no trap |
| `-7 / 2`, `-7 % 2` | -3 and -1. `mod(-7, 2)` is -1 as well, although the spec calls it Euclidean |
| overflow | wraps |
| `1 << 64` | 1: only the low six bits of the count are used |
| `>>` | keeps the sign; `ushr(a, n)` does not. `ult ule ugt uge` compare without sign |
| `fn f (x: 0..10) -> 0..5` | neither range is enforced, and `ultra check` does not notice a result outside |

## Structs, vectors, types

| | |
|---|---|
| `x: Typo = ...` | silent; only `x.field` fails, with "field access on non-struct variable" |
| `b: B = a`, for an `A`; `f(a)` where `f (b: B)` | error, "type mismatch: expected struct, got struct" |
| the same through an `i64`: `p: i64 = a`, `b: B = p` | silent: `b.y` reads whatever is in that slot |
| `f(5)` where `f (b: B)` | silent: a crash when it is used |
| `v[0].field` for a plain `vec` | error; declare `v: Vec<S>`, or `s: S = v[0]` |
| `v[i]` out of range | reads 0, and writes are dropped. The same goes for `b[i]` and constant arrays |
| `ptr_read_*` out of range | reads whatever is there, or crashes |
| `[i64; 7]` as a field | one slot. Only `@repr(C)` structs lay it out in full, but those embed fields of a struct type |
| a field of a struct or `vec` type | a handle, 0 until assigned |
| `f(1)` for `f (a, b)` | error, "wrong number of arguments"; but `fn_call` does not count |

`alloc` and `buf_alloc` return zeroed memory. `mk().x` works, except after `fn_call(...)`: assign its result to a typed
variable first.

## Names

| you write | what happens |
|---|---|
| `io min (a, b)`, also `max add sub mul div rem mod eq ne lt le gt ge and or xor shl shr` | silent: calls go to the built-in, never to yours |
| `io abs`, `not`, `neg`, `sel`, `call`, `array`, `exit`, `clock_ns` | an error about the arguments of the built-in |
| `io new`, `io alloc` | error, "unknown struct in alloc/new" |
| any of these as a variable | fine, except `exit`, `end`, `if`, `match` and `use` |

## Modules

- All names of a program share one space. Two modules that define the same name: "ambiguous symbol", where it is used.
- `use ./dir` takes `dir/lib.ultra`. `use ./m as q` allows `q.name`.
- `_name` is private to its file. A line `export a b` hides everything else of the module.
- A missing `use` goes unnoticed as long as any module of the program imports the other one. It breaks when the module is compiled
  alone, or when the other user goes away.
- Import cycles are errors and print the path. Unused imports are fine with the compiler.
- Undefined functions are errors, even in code that never runs.

## Files, threads, time

- `fd_open(path, 1)` neither creates the file nor empties it. `file_write(path, fmt "")` first.
- `arg_ptr(0)` is the first argument, not the program.
- `sleep_us` is in the spec and does not compile. There is no futex. kinkajou sleeps in an empty poll, see `idle` in
  `lib/kinkajou/core/pool.ultra`.
- `thread_join` returns the result of the thread and unmaps its heap: `bytes`, structs and vectors made there are gone.
- `ultra test` has no `--lib-dir`; it finds `./lib` of a parent directory, or set `ULTRA_LIB_PATH`.
- A binary contains its source (`ultra pull`) without the comments, and builds again from it to the same bytes. Changing the
  text of a comment changes nothing; adding or removing a line does.
- It also contains the paths given to the compiler. Use relative ones: absolute paths show who built it, and make the result
  differ from folder to folder.
- `ultra build` does not replace a file: "build destination already exists". Delete the old one first.
