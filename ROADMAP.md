# Roadmap

Where kinkajou is going, and in what order. A milestone is finished when what it says is true, so there are no dates.
Today it is version 0.4: it works and is well tested, but it is **not** ready for production. What that would take is
in [docs/stability.md](docs/stability.md).

## What it is for

**Business rules that change often and have to be defended later.** Commissions, prices, discounts, eligibility: the
hard part is seldom the amount of data. It is whether the new rule is right, what it changes, and which version of it
produced the number from last March. kinkajou should answer all three:

1. **Check** a rule on every input it allows, before it sees any data.
2. **Compare** it with the old one on real history.
3. **Ship** rule and engine as one small file.
4. **Prove** later that the file is genuine, by rebuilding it from the source it carries.

It is for people who have to stand behind a number: billing, finance and audit, published statistics, research. After
them come scripts and CI jobs that need a small tool which starts at once, and people who match points to areas without
setting up a GIS.

It is not for those who need SQL, notebooks, a cluster, or the fastest aggregation of very large data. DuckDB, Polars and
Spark serve them better. On a big platform kinkajou is one step, fed with Parquet or Arrow by the steps around it.

This is a bet. The technique has been tried in a prototype; whether people want it has not. Three to five of them
should have used it on a rule of their own before milestone 0.5 is called finished.

### Why Ultra

It began as a way to try the language. What it turned out to give in return is step 3 and 4 above: every binary carries
its source, the compiler is a single file of 4.5 MB, and it rebuilds the whole engine in half a second, byte for byte.
To a user the language is otherwise a cost, and should never be something they have to care about. What we have learned
about it is in [docs/ultra-notes.md](docs/ultra-notes.md).

## Milestones

### 0.3 Solid ground

- [x] Move to a current UltraLang: v0.89, with native floats, function references and a license. Four small
      [patches](toolchain/README.md) are left.
- [x] Give memory back after every query, and close its files. A session stays as large as the frames it keeps.
- [x] Running out of memory fails the query, and a limit can be set: `kj --memory 2G`, or `kj_limit` in the library. The
      session goes on as if the query had never been asked.
- [x] Output files appear complete or not at all, whether kinkajou is killed or the disk is full. Links and
      permissions stay.

### 0.4 Public

- [x] The files that contributors expect; see [below](#open-to-others).
- [x] CI: `make -j test` for every change, the full fuzz and format checks every night.
- [x] A [release](https://github.com/tacio/kinkajou/releases) with checksums, which anyone can
      [rebuild to the same bytes](docs/releasing.md).
- [x] The README is a front page. The language reference and the internals are in `docs/`.

### 0.5 Rules

- [ ] First move to the next release of UltraLang, because what a rule can look like depends on it. The prototype writes
      `tier: 0..2` in a function, which is an error since 2026-12-27: only the model checker still has ranges. We have asked for
      them, and for a check on every input, in [#168](https://github.com/leostera/ultralang/issues/168). Without them `kj` reads
      the ranges itself, as the prototype already does, and has to take them out before it compiles a rule.
- [ ] A rule is a pure Ultra function in a file of its own. The same compiled code is checked and run on the data.
- [ ] `kj check` tries every allowed input against the promises in the file, such as *a larger sale never earns less*, and
      the worked examples, such as *gold, 800.00 gives 120*. It reports the smallest input that breaks one.
- [ ] A page that checks a rule in the browser: paste a rule, see the first input that breaks it. Nothing to install, and the
      rule never leaves the machine, so it is also the cheapest way to find the people this milestone needs. A first trial:
      `commission`, with its ranges taken out by hand, became 3 KB of WebAssembly and tried 300 million inputs in about 4
      seconds on one thread, under Node. Ultra's site already runs the compiler in the browser. It needs only the rules, not
      the engine, whose compiler patches are for Linux on x86-64.
- [ ] Data outside the range that a rule was checked for is an error, never a guess.
- [ ] `kj build` makes a program out of a query and its rules, and refuses if a check fails. `kj verify` rebuilds such a
      program from its own source and compares the bytes.
- [ ] A receipt with the hashes of the inputs, the program and the result.
- [ ] Sums of floats that do not depend on the number of threads. In rare cases their last digit does.

What the [prototype](experiments/rules/README.md) taught us:

- Promises are not enough. They caught 17 of 40 small changes to a rule; with five worked examples it was 40 of 40.
  `kj check` should warn about a rule that has none.
- It tried 300 million inputs per second on 12 threads, for up to three parameters. Two amounts of up to 10,000.00 in the
  same rule are 10¹² cases, about an hour. That needs reasoning about ranges instead of trying them all, and is the open
  problem of this milestone.

### 0.6 Expressive

- [ ] First reading JSON lines, since orders and events often come that way. Nested objects become columns `a.b`, as in
      Parquet; lists wait for 0.8.
- [ ] And the rest of JSON that is refused today, so that it is not mistaken for CSV: an array of objects,
      `[{"a": 1}, ...]`, as most web services answer, and JSON after a byte order mark, as some Windows programs write it,
      GeoJSON included. `other_json_is_refused_and_not_taken_for_csv` in `tests/formats_test.ultra` has every case.
- [ ] Then what comparing data needs: full and right joins, `union`, and the difference between two files.
- [ ] Real pipes. Today standard input is read to its end before a query starts, and a result is complete before any of it
      is written. With column types that are declared instead of guessed, a scan never has to start again, and rows can
      come out as they come in.
- [ ] Then regular expressions, standard deviation and quantiles, window functions, pivots, several files as one source,
      and upper and lower case beyond ASCII.

### 0.7 Fast, and larger than memory

- [ ] Narrower cells and dictionary codes. On Parquet, grouping and sorting take about 3 times as long as in DuckDB, and
      eight bytes for every cell are the likely reason.
- [ ] Sorts, groups and joins that spill to disk.
- [ ] Win back what exact midpoints cost `within` and `contains`: about 21 % for polygons within areas of 200 corners, and
      10 % for lines; points and `intersects` lost nothing. `locate_mid` in `geo/relate` compares exactly for every edge that
      its first, rounded test cannot rule out. The idea: try the rounded midpoint first, and go exact only when it is
      closer to an edge than the rounding could have moved it, which should be rare. Not tried yet, so profile first. The
      answers must stay the same: the test `borders_that_all_but_coincide_are_told_apart`, and `make geo-fuzz` with
      several seeds.

### 0.8 Reach

- [ ] Linux on ARM64, and macOS.
- [ ] A Python package that talks to the program through Arrow streams.
- [ ] Lists, and conversion between coordinate systems.

### 1.0

- [ ] Everything in [docs/stability.md](docs/stability.md) holds.

### Later, maybe

Neither is decided, and neither comes before what it builds on.

- **Rules on a stream**, after 0.5 and real pipes: one process that keeps running totals and saves its state, so that the
  rule that was checked runs on live events and on history alike, and a replay of March gives the number of March. One
  process per partition; spreading the work is left to Kafka or whatever feeds it. It also needs a more mature Ultra: in
  v0.89, saved state is limited to plain numbers, and saving its write-ahead log empties the old one first, without a flush.
- **Reading [Vortex](https://github.com/vortex-data/vortex)**, after 0.7. Much of its appeal is working on data that is
  still compressed, and kinkajou turns every value into eight bytes first. The oldest stable edition of the format has 23
  encodings of arrays, and its C library would be our first dependency. Until then, convert to Arrow or Parquet.

**Not planned:** a server, a cluster, transactions, a dialect of SQL.

## Tools

For users: `--profile` with time, rows and memory per stage; `kj schema FILE`; errors that point at the place in the
query; completion in the shell.

For developers:

- Compare two builds in alternating runs, over several code layouts. Moving code by a few bytes changes some timings
  by 10 to 15 %, so a single comparison proves little.
- Damage files at random and compare what two versions make of them.
- Shrink a failing fuzz case to the smallest one that still fails.

## Benchmarks

The [ones we have](docs/benchmarks.md) are ours: one machine, one data set. To add, with raw results and the script that made them:

- [ ] TPC-H and ClickBench, always with the number of queries that kinkajou can express at all. That number is a
      better measure of progress than the times.
- [ ] The group-by and join set of db-benchmark.
- [ ] Data larger than memory, once 0.7 is done.
- [ ] Miller and qsv, which are probably its closest relatives at the shell.
- [ ] A check in CI that fails when a query gets slower in several layouts, not just in one.

## Open to others

The source is on GitHub. Before we invite anyone:

- [x] A license: [Apache 2.0](LICENSE).
- [x] [CONTRIBUTING](CONTRIBUTING.md): how to build and test, and what a change needs. [SECURITY](SECURITY.md): today, do not
      feed it hostile files. A [changelog](CHANGELOG.md), and templates for issues.
- [x] A short written [proposal](docs/proposals/README.md) for every change to the query language, since those are promises
      that last.
- [x] [First tasks](CONTRIBUTING.md#first-tasks) for newcomers. The [table](docs/internals.md#adding-to-it) in the internals names the
      places: a function, a format, a kind of join.

## Essays

The reasons behind the design, for `docs/ideas/`. Each has a thesis and no text yet.

- **A type is a conjecture.** CSV has no types, only guesses that the next row may refute. So a guess has to be cheap to
  make, checked on every row, and given up without shame.
- **Exact until asked.** What it means for two numbers, or two shapes, to be equal, and why rounding should be a
  decision that somebody made.
- **What is missing?** Null can mean unknown, absent or not applicable. One symbol for all three has a price.
- **The same answer on any number of threads.** Order is part of a result. What it costs to keep it, and what it costs
  others when it is lost.
- **One cell, eight bytes.** How much simplicity buys, and the point where it starts to be paid for in speed.
- **How would we know that it is right?** A second implementation, a model, an invariant: three kinds of evidence, and
  what each one cannot see.
- **What does it take to believe a number?** The data, the rule, the program, the compiler, the compiler's compiler.
  Where trust has to stop, and why it should stop somewhere you can point at.
- **Why write it in Ultra?** What a young language gave, what it cost, and what would make us leave.
