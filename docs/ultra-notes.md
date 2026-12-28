# Notes on UltraLang

What building kinkajou taught us about [UltraLang](https://github.com/leostera/ultralang), written for its author and for
anyone who builds something with it. Each entry says what we saw, how to see it, and what we would suggest. We like the
language; that is why this is long.

Checked on 2026-12-25 on Linux x86-64 with v0.89, commit `553ab6b`, which kinkajou uses with
[four patches](../toolchain/README.md). Ultra changes by the hour, so check again before quoting anything: `facts.py` of the
skill can run against another compiler, see [Keeping this up to date](#keeping-this-up-to-date).

## What works well

- **A whole query engine in Ultra.** 16,500 lines, 65 modules, no dependencies: decompression, Parquet, Arrow,
  geometry, a thread pool, a query language. It builds in half a second to 480 KB, and queries that stream over CSV are
  about level with Polars.
- **A binary that proves where it came from.** `ultra pull`, build, compare: byte-identical, with nothing but the
  compiler, in under a second. We changed one constant in the machine code of such a program; it still ran and gave wrong
  totals, and rebuilding exposed it. Ultra's README shows `pull`; rebuilding and comparing is the part that deserves the
  headline.
- **The model checker earned its place.** The model of our thread pool ([models/pool.ultra](../models/pool.ultra)) covers
  a bug that the fuzzer had found first, and shows in a moment that the fixed design holds for every interleaving.
- **Checked business rules**, the prototype behind milestone 0.5 of the [roadmap](../ROADMAP.md). See
  [below](#a-direction-to-suggest).

## What the last days brought

We moved from a commit of 2026-12-24 to v0.89 of the next day. Better for us:

- **Mistakes are now errors** that cost us hours before: a literal or a slice passed as `bytes`, an unknown type, a function
  named like a built-in, quotes inside the hole of a string, an index out of range in a `vec`.
- **Native floats, `call_ind`, `bswap`.** Our patches went from 300 lines to 130, before we added two more.
- **The binary shrank** from 751 to 473 KB, at the same speed.
- **`ultra tidy --only legacy-syntax`** rewrote 70 files without a mistake.
- **`alloc_set`** made it possible to give memory back, see [below](#allocators).
- The compiler builds itself again on Linux x86-64. The commits we tried between `1fb31ad` and `17bf75b` did not.

### And since then

We looked at `0297c2b` of 2026-12-27, 387 commits later, without moving to it. Much of what this page asks for is there:

- One error names every function whose effects have to change, and what to write there. Effects also have an order, so
  `effects(io)` includes reading, writing and allocating. That settles most of [Declaring effects](#declaring-effects).
- `"{x}"` prints an `f64`, `==` compares text, and a struct is refused where an `i64` is declared.
- Two structs can name each other, and `sleep_us` is gone from the specification.

One thing went the other way. **A range on a function is an error now.** For a day the compiler checked the declared range of a
result, by intervals, and refused our commission rule with a rate of 151 instead of 150. Then ranges were taken out of
everything but registers and transactions, since no program used them
([RFD 0064](https://github.com/leostera/ultralang/blob/main/docs/rfds/RFD0064-ranges-belong-to-the-model.md)). We do, see
[below](#a-direction-to-suggest).

Still as below: `call_ind` with too few arguments, `b[i]` out of range, what `path_stat` says of links, and what references
may do.

### What we sent

| | | |
|---|---|---|
| [#14](https://github.com/leostera/ultralang/issues/14) | kinkajou, and this page | closed with thanks |
| [#167](https://github.com/leostera/ultralang/issues/167) | `thread_join` on Linux x86-64 leaves memory behind | fixed on 2026-12-27 in [`08f5e9e`](https://github.com/leostera/ultralang/commit/08f5e9e993037f30ffd77ff38af2dc87a6d58d5e), for macOS x86-64 too; not in a release yet |
| [#168](https://github.com/leostera/ultralang/issues/168) | let `ultra check` try a pure function on every input | open, but a library for it is there since 2026-12-27: `std/property`, see [below](#a-direction-to-suggest) |

Pull requests are off there. A change goes in as an issue that links to a branch on a fork.

## Mistakes that pass in silence

What matters most to us. Ultra is meant to be written by agents, and an agent corrects what it is told about. Each of
these cost us time because nothing was said.

| you write | what happens |
|---|---|
| `fn rate (tier: 0..3) -> 0..12` that returns 15 | no error, and 15 at run time; `rate(99)` runs too |
| the same under `ultra check` | "accepted", "exhaustive:true" |
| a vec made before `alloc_set(a)`, that grows after it | it moves into `a`, and dangles once `a` is dropped |
| `"{x}"` for an `f64` | its bits, as a whole number |
| `call_ind(r, 1)` for a function of two parameters | the second one is undefined |
| a missing `use`, when another module has it | compiles until that module changes |
| using memory of a thread after `thread_join` | a crash, far from the cause |
| `b[i]` out of range, for `bytes` | 0, while a `vec` ends the program |
| a transaction whose guard fails, called from a program | it returns 0 and changes nothing |

For ranges, see [below](#a-direction-to-suggest). For the rest a warning, or a `--strict` mode, would do.

## Allocators

With `alloc_set` we gave every query a heap per worker, which is dropped at the end
([base/heap](../lib/kinkajou/base/heap.ultra)). A session that ran 8,800 queries stayed at 1.5 MB. That this took 250 lines
of Ultra, and next to nothing in the engine itself, speaks for the design. What we ran into:

- **Containers remember their allocator only if there was one.** One that was made under the default allocator grows in
  whatever is active at the moment it grows. Everywhere else a container stays where it was made, so this is a surprise,
  and the crash comes much later. Remembering "the default" as well would fix it.
- **The default allocator gives nothing back.** `vec_free` does nothing, and a `vec` that grows leaves all its old blocks
  behind. A program that runs for long needs its own allocator from the start, and the documentation should say so.
- **There is nothing to build one on.** An allocator needs memory from the system, and a way to return it. We had to add
  `mem_map` and `mem_unmap` to the compiler.
- **An allocator cannot say no.** Nobody checks for a null from `alloc`, and there are no exceptions, so all it can do is end
  the program. For a library that is too much. We added a call that can be quit from inside, about 60 lines for x86-64:
  `call_ind(try_ref, f, a, b, c)` returns early once anything in it calls `try_quit(v)`. To the caller it is an ordinary
  call, so the optimizer needs no changes. With an arena that is dropped afterwards, that is all the error handling that
  running out of memory needs: in the engine we only had to change a loop that waits for a lock, and a `file_read`.
- `file_read` opens the file before it allocates, so an allocator that does not return leaves it open. The other order would
  be safe.
- An allocator that is shared by threads needs a lock, and since containers grow where they were made, sharing happens
  without anyone asking for it. One sentence in the specification would help.

## A direction to suggest

**Let `ultra check` prove what a `fn` says about itself.** v0.89 has the syntax: `fn rate (tier: 0..3, cents: 0..1000000)
-> 0..150 effects(pure)` is a complete claim over a finite set of inputs. The effects are checked, and so is a division by
zero, but not the range. Newer versions refuse the syntax, as said above. Our [prototype](../experiments/rules/README.md) tries every input with the compiled function and
reports the first that breaks the range, or a promise:

```
// always: a larger sale never earns less
fn larger_is_better (tier: 0..2, sale: 0..999999) -> b1 effects(pure)
  return commission(tier, sale) <= commission(tier, sale + 1)
end
```

| | |
|---|---|
| speed | 11 million cases in about 35 ms, 300 million a second on 12 threads |
| planted mistakes | 4 of 4 found, each with a concrete input |
| small changes to a rule | 17 of 40 found by promises, 40 of 40 with five worked examples as well |
| a real surprise | a "raise" from 8 to 9 % between 700 and 900 paid less from 800 on |

The model checker, where ranges still are, does not do this. It stops after 256 combinations of the arguments of a transaction,
whatever `--max-param-domain` says, and tries six values of each without that option. It does say `exhaustive:false` then.

Since [`87ecf24`](https://github.com/leostera/ultralang/commit/87ecf24856e99bf16adc5b41efed05671b803841) of 2026-12-27 there is
`std/property`, whose benchmark is a commission rule too. `check_pairs<P> (finite 0 2) (finite 0 1000000) budget` tries a predicate on
every pair. We gave it the raise above, and it found the same input. What we think of it:

- **Its four answers are the right ones**: `Verified`, `Counterexample`, `Incomplete` and `Invalid`. That a budget which runs out
  is not a success is what we want `kj check` to say as well.
- It takes one or two parameters, where our prototype takes three, and uses one thread. The predicate has to be `pure`, so a rule
  that divides by a variable is refused.
- The ranges stand in the call, not in the rule, so nothing refuses data outside of them later.
- Its loop on 12 threads of our own did about 370 million cases a second, and our prototype 240 to 270 million, but that one
  checks ranges as well. So trying everything stays out of reach for two large amounts, however simple the loop.

Three parts would make it whole. The first is [#168](https://github.com/leostera/ultralang/issues/168):

- a type can have a range, which its constructor checks, and `ultra check` tries every input of a pure function over such
  types, and says how much it covered. The nominal types of
  [RFD 0069](https://github.com/leostera/ultralang/blob/main/docs/rfds/RFD0069-zero-cost-nominal-types.md) would be a good place;
- promises and examples have a place in the language, not in comments as in our prototype;
- **`ultra verify BINARY`**: pull, rebuild, compare. One command for something we have not seen anywhere else.

It is a story that people outside of systems programming understand: *a program that was checked on every input, and can
prove that it is the one that was checked.*

## What a data engine needs

| need | why | v0.89 |
|---|---|---|
| floats | everything | **there**, as `f64` |
| calls through a reference | formats and sinks that do not know each other | `call_ind`, but only for functions without I/O. A file reader is exactly what we call that way. Our patch lifts that: `call_ind` then needs the effects of all functions whose address is taken |
| typed references, more than four arguments | nobody counts the arguments | no |
| read at a position | threads that share a file | our patch |
| high half of a product, `clz`, `ctz` | exact decimals, decompression | our patch |
| memory from the system, and back | allocators, see above | our patch |
| a way out of a deep call | running out of memory in a library, see above | our patch |
| any other system call | replacing a file safely: flush it, keep its permissions, follow a link. Asking an open file for its size. And the reason of an error, which `io_write` and `path_rename` keep to themselves | our patch: `sys_call(nr, a, b, c, d, e)`, eleven lines for x86-64. With it, we could do without `io_pread`, `mem_map` and `mem_unmap` |
| a futex, or a sleep | idle threads wait on an empty poll. `sleep_us` is in the specification, but does not compile | no |
| fast search for short text | separators, `contains` | `mem_find` with two bytes is 16 times slower than `mem_find_u8` |
| printing an `f64` | `"{x}"` shows the bits as a whole number, and there is no hint for floats | no |

## Smaller things

- `thread_spawn` asks for all six effects, "a worker can perform arbitrary effects". But it names the function, so it could
  ask for the effects of that one. As it is, `state` spreads to about 50 of our functions, up to `main`, and none has any.
- `thread_join` on Linux x86-64 unmaps only the first 4 MB of what a thread used. After 40 threads with 8 MB each, 336 MB are
  still there. ARM had the same until #148. Our workers never end, so kinkajou does not notice. Sent as #167, and fixed
  upstream after v0.89.
- `path_stat` stops at a link, and says -3 for a link, a pipe and a device alike. For an open file there is nothing to ask.
  We took -3 for "no size", and so read everything behind a link as CSV, until we asked the open file with `sys_call`. A
  built-in such as `fd_stat`, or another number for links, would have shown us sooner.
- `storage/wal` calls itself crash-safe, but `wal_save_file` uses `file_write`, which empties the old file and does not flush
  the new one. If the program dies in between, the whole log is gone. Appending, or a new file that is flushed and then
  renamed, would keep the promise. Still so in `b79662c` of 2026-12-27, and since reported by someone else as
  [#212](https://github.com/leostera/ultralang/issues/212). The example `ultradb` repairs a damaged log the same way.
- Two structs cannot name each other, because a type has to be declared before it is used. A pool that knows its workers,
  who know their pool, has to leave one side untyped.
- `ultra build` refuses to replace a file. We delete the old one first; `--force` would be nicer.
- `ultra pull` returns the source without its comments. For someone who has to trust a program, the comments matter.
- A binary contains the paths given to the compiler. With absolute ones that is the name of whoever built it, and the
  build stops being repeatable elsewhere. Paths relative to the project would fix both.
- "2x less tokens" does not match the table in Ultra's README, where Python needs 1,731 tokens and Ultra 1,717. Against
  C, with 4,146, it holds. A reader who checks will trust the other numbers less.

## What the examples offer us

On 2026-12-28 we read the [examples](https://ultra.leostera.dev/examples/) at `b79662c` for ideas. None of this is decided, except
where the [roadmap](../ROADMAP.md) says so.

- **All of them run in the browser**, next to their source. The roadmap has a page that checks rules that way.
- **`ultrareplay`** runs two versions on the same input and jumps to the first step where they differ. The same would suit an old
  and a new rule on real history: the first row where they differ, then the totals.
- **Packages.** The public [catalog](https://ultra.leostera.dev/packages/) is empty so far. The engine cannot be a package while
  it needs a patched compiler, but checking rules needs no patch and could be one.
- **`mcp`**, a package for tools that AI models can call, over standard input and output. A way to offer `kj` to them, after 0.6.
- **[#20](https://github.com/leostera/ultralang/issues/20)** proposes a library that records each decision with the version of the
  rule that made it, and replays them. That is close to our "defend it later", for programs that keep state.

Looked at and left alone:

- `ultrasql` and `ultradb` work on one row or key at a time, on one thread, and flush nothing to disk.
- `mem_find_class`, which `ultracsv` uses, was at best twice as fast as a loop over bytes with v0.89 on x86-64, and hardly faster
  for fields of six bytes.
- `std/oracle` compares a program with another one on random input. Our reference in Python is written from the documentation, not
  from the engine, and we would not give that up.

## Declaring effects

We moved 700 functions to `effects(...)` in under an hour. What we think of it:

- **It is worth having.** That the compiler guarantees that a business rule looks at nothing but its inputs is a sentence we
  can say to an accountant.
- **The compiler knows the answer and does not tell.** It reports one function per run, and for that one function only
  the first effect that is missing. When a small helper gains an effect, everyone above it has to change, one run at a
  time. We gave a scratch copy of the compiler 25 more lines, a loop that collects what each function needs, and it printed
  the exact answer for all of them at once. We suggest that: report everything, or an `ultra effects --fix`. The new
  `ultra effects` prints what functions declare, and when something is missing, still only the first.
- **More than half of our functions share three lists**, such as `read, write, alloc`. If the compiler can infer
  the list, requiring it only where modules meet may be enough.

## Living with its pace

Within three days effects became mandatory, `io` became `fn`, comments went from `#` to `//`, and structs changed their
layout. All of it is for the better, and `ultra tidy` took over the dull part. What would still help those who build on
Ultra: tagged versions that stay supported for a while, and notes on how to move that name what tidy cannot fix. For us that
was the order of declarations, narrow fields, and functions that shared a name with a new built-in.

## Keeping this up to date

1. When Ultra surprises you, write a fact for it: `.claude/skills/ultra/scripts/facts.txt`.
2. If the author should know, add it here, with what you saw.
3. Before quoting any of this, build the newest compiler and run the facts against it. It prints what has changed:

   ```bash
   .claude/skills/ultra/scripts/facts.py --build "path/to/s1 build --native" --lib path/to/lib
   ```
