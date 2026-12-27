# Pitfalls

Each was reproduced with the pinned compiler; `scripts/facts.py` has the programs. "Silent" means that it compiles.

## Strings

| you write | what happens |
|---|---|
| `"{f("x")}"`, `"{map_get_i64(m, "k", 0)}"` | error, "unexpected trailing tokens": the string ends at the inner quote. Use a variable |
| `f("x")` or `f(b[..5])` where `f (b: bytes)` | error, "expected bytes, got str" or "got slice". Pass `fmt "x"`, or a copy |
| `m = b[..5]` then `m.len` | error, "field access on non-struct variable" |
| `a == b` for two `bytes` | silent: compares addresses; use `str_eq(a, b)` |
| `p = bytes_ptr(b)`, then pushing to `b` | silent: `p` may point to the old memory. Handles stay valid |

Builtins such as `bytes_push(b, "x")`, `file_read("x")` and `io_write(1, "x")` do take literals. A NUL inside a literal is
kept. Every `fmt` makes a new `bytes`. `{{` and `}}` print braces.

## Statements

| you write | what happens |
|---|---|
| a call spread over several lines | error, "unclosed '('": a statement is one line |
| `if x & 1 == 0` | silent: means `x & (1 == 0)` |
| `for i in 0..v.len` while pushing to `v` | the bound is taken once, before the loop |
| changing `i` inside `for i in ...` | works, and skips |
| a variable set only in a branch not taken | silent: it is 0. Variables belong to the whole function |
| `main` without `exit(0)` | the last value is the exit code, so `println` last means a random-looking one |
| `file_write(p, b)` as a statement | error, "unused return value from fallible"; write `_ = file_write(p, b)` |
| `a = [1, 2, 3]` in a function | error, "unexpected token in expression": arrays are for `const` |

`if` and `match` at the end of a function give its result, as do their one-line forms. `&&` and `||` stop early and give 0 or 1.

## Numbers

| | |
|---|---|
| `x / 0`, `x % 0` | 0, no trap |
| `-7 / 2`, `-7 % 2` | -3 and -1. `mod(-7, 2)` is -1 as well, although the spec calls it Euclidean |
| overflow | wraps |
| `1 << 64` | 1: only the low six bits of the count are used |
| `>>` | keeps the sign; `ushr(a, n)` does not. `ult ule ugt uge` compare without sign |
| `fn f (x: 0..10) -> 0..5` | neither range is enforced, and `ultra check` does not notice a result outside. An error after v0.89 |
| `"{x}"` for an `f64` | silent: prints its bits as a whole number |
| `i64_from_f64(x)` | cuts off, stops at the largest and smallest `i64`, and gives 0 for NaN |

## Structs, vectors, types

| | |
|---|---|
| a field of a type that is declared further down | error, "unknown type". Two structs cannot name each other: one side stays an untyped `i64` or `vec`, with a function like `worker_at` to read it |
| `b: B = a`, for an `A`; `f(a)` where `f (b: B)` | error, "type mismatch: expected struct, got struct" |
| the same through an `i64`: `p: i64 = a`, `b: B = p` | silent: `b.y` reads whatever is in that place |
| `s: S = p + 8` | error, "expected struct, got i64", though `s: S = p` is fine. Write `s = ptr_cast(S, p + 8)` |
| `v[0].field` for a plain `vec` | error; declare `v: Vec<S>`, or `s: S = v[0]` |
| `v[i]` out of range | ends the program with exit code 1 and names the line, reading and writing |
| `b[i]` out of range, for `bytes` | silent: reads 0 |
| `ptr_read_*` out of range | reads whatever is there, or crashes |
| a field `u8`, `i32`, `[i64; 7]` | takes its natural size. Values that do not fit are cut off in silence. Use `offsetof` and `sizeof`, never eight bytes per field |
| a field of a struct or `vec` type | a handle, 0 until assigned |
| `f(1)` for `f (a, b)` | error, "wrong number of arguments"; but `call_ind` does not count |

`alloc` and `buf_alloc` return zeroed memory. `mk().x` works, except after `call_ind(...)`: assign its result to a typed
variable first. `call_ind` on a null reference gives 0, and it takes at most four arguments.

## Names

A function named like a built-in (`min`, `add`, `new`, ...) is an error: "is shadowed by". As variables such names are fine,
except `exit`, `end`, `if`, `match` and `use`.

## Modules

- All names of a program share one space. Two modules that define the same name: "ambiguous symbol", where it is used.
- `use ./dir` takes `dir/lib.ultra`. `use ./m as q` allows `q.name`.
- `_name` is private to its file. A line `export a b` hides everything else of the module.
- A missing `use` goes unnoticed as long as any module of the program imports the other one. It breaks when the module is compiled
  alone, or when the other user goes away.
- Import cycles are errors and print the path. Unused imports are fine with the compiler.
- Undefined functions are errors, even in code that never runs.

## Memory

- The default allocator gives nothing back: `vec_free` and the like do nothing, and what a container has outgrown is lost.
- `alloc_set(a)` makes `a` the allocator of this thread, for everything from `alloc` to `fmt`, and returns the one before.
  A new thread starts without one.
- A container that was made while an allocator was active grows there for good, also from another thread. So an allocator
  whose containers are shared needs a lock.
- **A container made without one grows in whatever is active at that moment**, and dangles when that is dropped. What
  outlives a query has to be made in a heap of its own; see `lib/kinkajou/base/heap.ultra`.
- While the runtime calls an allocator, none is active: `alloc_get` is 0 in there, and what it allocates comes from the default.
- `try_quit(v)` leaves everything between it and the `call_ind(try_ref, ...)` as it is: a lock stays locked, a file open. So
  record a descriptor where the cleanup finds it before allocating again, and do not use `file_read` for large files inside
  a query: it opens the file before it asks for memory.
- Memory from `mem_map` is untouched. A page that is read before it is written costs two page faults, which made
  grouping by a hash table 20 % slower: touch such memory at once, as `slots_new` does.
- `thread_join` returns the result of the thread and unmaps its heap: `bytes`, structs and vectors made there are gone. But only
  the first 4 MB go back to the system. What a thread used beyond that stays, so do not start threads in a loop.

## Files, time, tools

- `fd_open(path, 1)` neither creates the file nor empties it. The second argument goes to the system as it is, so
  `0x241` does both, with permissions 0644.
- A file that somebody may need complete is written with `base/draft`, not in its place.
- `path_stat` does not follow links: a link is -3, like a pipe or a device. A folder is -2, and nothing there is -1. To learn
  what a file is that will be read, open it and ask `fd_size` in `base/draft`.
- A pipe can have a name, such as `/dev/stdin` or `<(...)` of the shell, and be opened again, but what was read is gone. So
  `src_open` reads whatever has no size whole, once.
- `io_write`, `fd_open` and the `path_*` functions do not say why they failed. `sys_call(nr, a, b, c, d, e)`, which is ours, returns
  the error as a negative number. It wants paths with a zero at the end: `path_z` in `base/draft`.
- `arg_ptr(0)` is the first argument, not the program.
- `sleep_us` is in the spec and does not compile. There is no futex. `net_poll_wait(net_poll_new(), fds, evs, ms)` waits;
  kinkajou does that in `idle` in `lib/kinkajou/core/pool.ultra`.
- A fiber is made without parentheses, `f = fiber_new gen 5`; `fiber_new(gen, 5)` is an error. `tcp_listen`, `tcp_accept` and
  `net_poll_*` compile, `tcp_port` does not.
- `ultra test` finds `./lib` of a parent directory, or set `ULTRA_LIB_PATH`.
- A binary contains its source (`ultra pull`) without the comments, and builds again from it to the same bytes. Changing the
  text of a comment changes nothing; adding or removing a line does.
- It also contains the paths given to the compiler. Use relative ones: absolute paths show who built it, and make the result
  differ from folder to folder.
- `ultra build` does not replace a file: "build destination already exists". Delete the old one first.
