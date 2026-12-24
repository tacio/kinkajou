# Notes on UltraLang

What building kinkajou taught us about the language, kept for the day we show it to its author. **Nothing here has been
sent.** Each entry says what we saw, how to see it, and what we would suggest.

Checked on 2026-12-24 on Linux x86-64, with two compilers:

- **pin**: commit `75a9184`, which kinkajou uses, with our patches;
- **main**: commit `404e9f2` of 14:11 that day, stage 1, built by the v0.83.0 seed. Where a note needs the `ultra`
  command it was `8227b69` of 12:59, the last commit that bootstraps here.

Ultra had 78 commits between the two, so check again before quoting anything: `facts.py` of the skill can run against
another compiler, see [Keeping this up to date](#keeping-this-up-to-date).

## Show first

What is worth leading with, because it is good news and rare.

- **A whole query engine in Ultra.** 15,500 lines, 62 modules, no dependencies: decompression, Parquet, Arrow,
  geometry, a thread pool, a query language. It builds in 0.2 s to 730 KB, and queries that
  stream over CSV are about level with Polars.
- **A binary that proves where it came from.** `ultra pull`, build, compare: byte-identical, with nothing but the
  compiler, in 0.2 s. We changed one constant in the machine code of such a program; it still ran and gave wrong
  totals, and rebuilding exposed it. Ultra's README shows `pull`;
  rebuilding and comparing is the part that deserves the headline.
- **The model checker earned its place.** The model of our thread pool ([models/pool.ultra](../models/pool.ultra)) covers
  a bug that the fuzzer had found first, and shows in a moment that the fixed design holds for every interleaving.
- **Checked business rules**, the prototype behind milestone 0.5 of the [roadmap](../ROADMAP.md). See
  [below](#a-direction-to-suggest).

## Report now

### Main does not bootstrap on Linux x86-64

Since `1fb31ad`, "perf(compiler): add innermost loop bounds-check versioning and pointer hoisting". Its parent `8227b69`
works. The newest commit we tried, `e62313e` of 14:15, does not.

```bash
./seed build --native examples/ultrac --lib-dir lib -o s1    # the v0.83.0 seed
./s1   build --native examples/ultrac --lib-dir lib -o s2
./s2   build --native examples/ultrac --lib-dir lib -o s3    # segmentation fault
```

So stage 1 generates wrong code for the compiler itself. At `404e9f2` it dies in a loop that reads
`mov (%rsi,%rax,8),%rax` with `rsi = 0x12f598` and `rax = 0x7fffeb519a70`: the index register looks like a pointer. More
stack does not help. Its CI has a Linux x86-64 job, so this may be known by now.

## Mistakes that pass in silence

The theme that matters most to us. Ultra is meant to be written by agents, and an agent corrects what it is told about.
Each of these cost us time because nothing was said.

| you write | what happens | pin | main |
|---|---|:-:|:-:|
| `io min (a, b)`, or `add`, `rem`, `eq`, ... | the built-in is called, your function never | yes | yes |
| `f("abc")`, where `f` takes `bytes` | the characters are read as a header: wild memory | yes | yes |
| `f(b[..5])`, where `f` takes `bytes` | the same | yes | yes |
| `x: Nope = 3` | an unknown type is accepted | yes | yes |
| `fn rate (tier: 0..3) -> 0..12` that returns 15 | no error, and 15 at run time; `rate(99)` runs too | yes | yes |
| the same under `ultra check` | "accepted", "exhaustive:true" | yes | yes |
| `v[1000000] = 7` past the end | the write is dropped | yes | yes |
| a missing `use`, when another module has it | compiles until that module changes | yes | yes |
| using memory of a thread after `thread_join` | a crash, far from the cause | yes | yes |
| `"{f("x")}"` | printed garbage | yes | now an error |

What we would suggest: an error for the first four. For ranges, see the next section. For the rest a warning, or a
`--strict` mode, would do.

Messages that mislead: a function called `new` or `alloc` gives "unknown struct in alloc/new", and
`if a; x = 1; else s.f = 2; end` gives "undefined identifier".

## A direction to suggest

**Let `ultra check` prove what a `fn` says about itself.** The syntax is there: `fn rate (tier: 0..3, cents: 0..1000000)
-> 0..150` is a complete claim over a finite set of inputs, and the function is pure. Today only a division by zero is
found. Our prototype tries every input with the compiled function and reports the first that breaks the range, or a
promise:

```
# always: a larger sale never earns less
fn larger_is_better (tier: 0..2, sale: 0..999999) -> b1
  return commission(tier, sale) <= commission(tier, sale + 1)
end
```

| | |
|---|---|
| speed | 11 million cases in about 50 ms, 230 million a second on 12 threads |
| planted mistakes | 4 of 4 found, each with a concrete input |
| small changes to a rule | 17 of 40 found by promises, 40 of 40 with five worked examples as well |
| a real surprise | a "raise" from 8 to 9 % between 700 and 900 paid less from 800 on |

The compiler could do better than we can: its new range analysis might settle many cases without trying them, which is
what rules with two large amounts would need. Three parts would make it whole:

- `ultra check` tries, or proves, the declared range of every pure function, and says how much it covered;
- promises and examples have a place in the language, not in comments as in our prototype;
- **`ultra verify BINARY`**: pull, rebuild, compare. One command for something no one else offers.

It is a story that people outside of systems programming understand: *a program that was checked on every input, and can
prove that it is the one that was checked.*

## What a data engine needs

| need | why | pin | main |
|---|---|---|---|
| floats | everything | our patch | **there**, as `f64` |
| calls through a reference | formats and sinks that do not know each other | our patch | `call_ind`, but at most four arguments, and only functions without I/O. A file reader is exactly what we call that way |
| typed references | nobody counts the arguments | no | no |
| read at a position | threads that share a file | our patch | no |
| high half of a product, `clz`, `ctz` | exact decimals, decompression | our patch | no |
| a futex, or a sleep | idle threads wait on an empty poll. `sleep_us` is in the specification of the pin, but does not compile | no | no |
| giving memory back | a session that runs for days | no | allocators have just arrived; not tried |
| an error instead of a crash when memory runs out | the same | no | "OOM-safe growth" is in the log; not tried |
| fast search for short text | separators, `contains` | `mem_find` with two bytes: 25 times slower than `mem_find_u8` | 10 times |
| printing an `f64` | `"{x}"` shows the bits as a whole number, and there is no hint for floats | | missing |

## Smaller things

- `ultra build` refuses to replace a file. We delete the old one first; `--force` would be nicer.
- `ultra pull` returns the source without its comments. For someone who has to trust a program, the comments matter.
- A binary contains the paths given to the compiler. With absolute ones that is the name of whoever built it, and the
  build stops being repeatable elsewhere. Paths relative to the project would fix both.
- "2x less tokens" does not match the table in Ultra's README, where Python needs 1,731 tokens and Ultra 1,717. Against
  C, with 4,146, it holds. A reader who checks will trust the other numbers less.

## Living with its pace

Within two days effects became mandatory, `io` became `fn`, comments went from `#` to `//`, and structs changed their
layout. All of it is for the better, and every line of kinkajou has to change for it.
What would help those who build on Ultra: tagged versions that stay supported for a while, notes on how to move, and a
command that rewrites old code.

## Keeping this up to date

1. When Ultra surprises you, write a fact for it: `.claude/skills/ultra/scripts/facts.txt`.
2. If the author should know, add it here, with what you saw on the pin.
3. Before showing any of this, build the newest compiler and run the facts against it. It prints what has changed:

   ```bash
   .claude/skills/ultra/scripts/facts.py --build "path/to/s1 build --native" --lib path/to/lib
   ```
