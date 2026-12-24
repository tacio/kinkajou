---
name: ultra
description: Read BEFORE writing or changing any .ultra file, also for a throwaway script or prototype. Write, debug, test and optimize UltraLang code, and patch its compiler. Use for any work on .ultra files, on the `ultra` toolchain, or on kinkajou's engine in lib/kinkajou, including questions about what Ultra can do.
---

# Developing in UltraLang

Ultra is young, small and quiet about mistakes: much of what other compilers reject compiles here and does something
else. There is little about it in training data and the web describes other versions. So **probe instead of assuming**.
A probe takes milliseconds:

```bash
.claude/skills/ultra/scripts/probe.py <<'END'
io main () effects(read, write, alloc, io, state, trap)
  println "{-7 / 2} {-7 >> 1}"
  exit(0)
END
```

Everything below was checked that way against the pinned compiler, `.toolchain/ultra` (commit `8227b69` plus the
patches in `toolchain/`). `scripts/facts.py` checks it again; run it after changing the compiler. **When Ultra surprises
you, add a fact there**, and if its author should know, a line in [docs/ultra-notes.md](../../../docs/ultra-notes.md).

- `.toolchain/ultra spec` prints the language on 105 lines. Read it before writing Ultra for the first time in a session,
  but note that it also lists things that do not exist here, such as `sleep_us`.
- [references/pitfalls.md](references/pitfalls.md): what goes wrong silently, by topic. Read it before writing more than
  a few lines, and first when a result makes no sense.
- [references/compiler.md](references/compiler.md): adding a builtin to the compiler, and bootstrapping it.

## The language in one page

```
# comment
use ./cell                        # sibling; ../base/cell; or a package from the library path

const LIMIT = 1 << 20
const POW = [1, 10, 100]
enum Kind { None, Text, Number }  # 0, 1, 2; written Kind.Text

struct Node                       # one 8-byte slot per field, whatever its type
  name: bytes
  size: i64
  kids: Vec<Node>
end

# Parameters without a type are i64. The last expression is the result. Effects come last.
io node_new (name: bytes, size) -> Node effects(write, alloc)
  n = alloc Node                  # zeroed, and never freed
  n.name = name
  n.size = size
  n.kids = vec_new(4)
  n

io total (n: Node) -> i64 effects(read)
  sum = n.size
  for i in 0..n.kids.len; sum += total(n.kids[i]); end
  sum

io main () effects(read, write, alloc, io, trap)
  root = node_new(fmt "root", 1)  # fmt makes `bytes`; a plain "..." is only a pointer
  vec_push(root.kids, node_new(fmt "leaf", 2))
  kind = if root.kids.len > 0 then Kind.Number else Kind.None end
  match kind
    Kind.None => println "nothing"
    Kind.Text | Kind.Number =>
      t = total(root)
      println "{root.name:s}: {t}"
  end
  exit(0)                         # or main's last value becomes the exit code
```

- **Every function declares its effects**, and the compiler checks them against its body and everything it calls: `pure`,
  or some of `read write alloc io state trap`. Dividing and `exit` need `trap`; `thread_spawn` and `fn_call` need all six,
  since they can run anything. More than needed is allowed. Do not work them out by hand: write `effects(pure)` and run
  `tools/effects.py`, which asks the compiler and also updates the callers.
- `io` functions do everything; `fn` functions are scalar code, called `f(x)` like the others. Ranges such as
  `fn rate (tier: 0..3) -> 0..12` are documentation: nothing enforces them, and `ultra check` accepts a function that
  leaves its range. It only finds a division by zero. To rely on a range, test it yourself.
- There is one runtime type, the 64-bit integer. A struct, `vec`, `map` or `bytes` is a handle, so assignment shares
  and `==` compares addresses. Types tell the compiler what `.field` and `[i]` mean. It rejects one struct where
  another is expected, but an `i64` passes for anything, and anything for an `i64`. That is how kinkajou stores what a module
  must not know the type of: `r: Rows = w.sink`.
- Floats are bit patterns in an `i64`: `fadd fsub fmul fdiv fsqrt flt fle feq i2f f2i` (from our patch).
- `fn_ref(f)` is the address of an `io` function and `fn_call(r, a, ...)` calls it, with up to five arguments that
  nobody counts (also from our patch). Write the signature in a comment where the reference is stored.
- Tests are `test some_name ... end` blocks with `assert_eq(a, b)`, run by `ultra test FILE [--filter p]`.

## The six that bite most

1. **No quotes inside the holes of a string.** `println "{f("x")}"` compiles and prints garbage. Use a variable.
2. **A `bytes` parameter needs `bytes`.** A literal `"x"` or a slice `b[..5]` passed there reads wild memory. Pass
   `fmt "x"`, or a copy (`str_dup` in kinkajou).
3. **An unknown type name is not an error**, nor is a missing `use` when another module of the program has it. Compile each
   module alone: `ultra check FILE`; for kinkajou `tools/modules.py`.
4. **`&` and `|` bind looser than `==`**, as in C: write `(x & 1) == 0`.
5. **What a thread allocates dies with it.** `thread_join` unmaps its heap, so results must live elsewhere, or the thread
   must not end; kinkajou's workers never do.
6. **A function named like a built-in is never called.** `io min (a, b)` compiles, and `min(1, 2)` still means the
   built-in. The same goes for `max add sub mul div rem mod eq ne lt le gt ge and or xor shl shr`. As variables they are fine.

## Working on kinkajou

Read "How it works" in [README.md](../../../README.md) first: it has the layers, and a table of where to hook in a new
format, function, sink or kind of join.

1. Put code in the lowest layer that can hold it. A lower layer never imports a higher one. When it has to call one, the
   higher layer hands it an `fn_ref`: see `Src.scan`, `stage_sink`, `ColFile`, `join_emit` and `WriteJob`.
2. Do not write `use` lines by hand: `tools/modules.py --fix`. Without `--fix` it checks layers, imports, cycles,
   duplicate and unused names, and compiles every module alone.
3. Then `tools/effects.py`, if a function does more than before. `make && ./kj '...'` takes under a second.
4. `make -j test` after every change. `make -j fuzz` for changes to parsing, types or the engine, and `make -j formats`
   for files and geometry (needs `uv`). Reproduce a failure with the seed it prints.
5. For speed, compare two binaries in alternating runs on the same data. Be suspicious of anything under 20 %: moving the
   code by a few bytes, with an `if` that is never true in `ty_put`, changes scans of CSV by 10 to 15 %. Compare a few such
   layouts of both versions before believing in a gain.

Conventions: names are `module_verb`; `_new` allocates; a job is `io job_x (w: Worker, arg)` and claims its tasks with
`claim(w)`. A failing function returns 0 after `fail(c, msg)`. Comments say what the code cannot: why, units, who owns
the memory. State that a worker keeps for one module hangs off an untyped slot of `Worker`, is made on first use on the
worker's own thread, and is 0 for a worker that never ran.

## Fast code

- Hot loops read cells with `ptr_read_i64(p, i << 3)`; `v[i]` checks bounds on every access.
- Memory is never given back. Allocate per batch from an `Arena` that is reset, and reuse `bytes` with `bytes_clear`.
- Copy fields that a loop reads into locals first.
- An array field such as `[i64; 7]` takes a single slot in a normal struct, so it does not pad anything. Counters that
  threads fight over would need an allocation of their own; for kinkajou's, separating them made no measurable difference.
- `mem_find_u8`, `mem_count_u8`, `mem_eq` and `mem_copy` are fast. `mem_find` with a short needle was 20
  times slower than `mem_find_u8`.
