# Contributing

Bug reports, test cases and changes are welcome. A query that gives a wrong answer is the most useful thing you can send.

## Build and test

You need Linux on x86-64, `make`, `git`, `curl` and Python 3, and [uv](https://docs.astral.sh/uv/) for `make formats`. The
first `make` downloads the UltraLang compiler and bootstraps it into `.toolchain/`. Nothing is installed outside this folder.

```console
$ make               # the compiler, once, and ./kj
$ make -j test       # modules, unit tests, models, output files, 300 fuzz cases: about half a minute
$ make -j formats    # files and geometry against Arrow, Polars, DuckDB and GEOS
$ make -j fuzz       # 20,000 fuzz cases against the reference
```

A fuzzer that fails prints a seed. Repeat it with `tests/fuzz.py ./kj --seed N --cases 1`, or for the other two with
`make formats SEED=N`.

## What a change needs

- **A test that fails without it.** For a bug, start with the query that shows it.
- **`make -j test` passes.** Run `make -j fuzz` too when you touch parsing, types or the engine, and `make -j formats` for files
  and geometry. GitHub runs the first for every pull request, and the other two only at night.
- **The same results as before**, down to the last digit and the order of rows, unless the change is about them.
- **The documentation says what is true afterwards.** What users notice also gets a line under "Unreleased" in the
  [changelog](CHANGELOG.md).
- **No new dependency.** Codecs, formats and geometry are all in here, and that is the point.
- **A comparison, if it is about speed**: two builds, in alternating runs on the same data. Moving code by a few bytes changes
  some timings by 10 to 15 %, so a smaller gain proves little.

A change to the query language needs [a short proposal](docs/proposals/README.md) first, because the language is a promise that
lasts. That includes a new function. Fixing something that does not do what the documentation says needs none.

## Finding your way

[docs/internals.md](docs/internals.md) has the layers, and a table of where to hook in a function, a format or a kind of join.
The code is in UltraLang, which few people know. Two pages written for Claude Code are just as good for people:
[the language on one page](.claude/skills/ultra/SKILL.md), and [what goes wrong silently](.claude/skills/ultra/references/pitfalls.md).
Two tools save the tedious part: `tools/modules.py --fix` writes the `use` lines, and `tools/effects.py` the effects.

## First tasks

Each of these can be done without knowing all of kinkajou. Say in an issue that you are at it, so that nobody does it twice.

- **Test a promise.** Pick a sentence under [Semantics worth knowing](docs/language.md#semantics-worth-knowing), see whether a test in
  `tests/kinkajou_test.ultra` fails when it is not true, and write one if not. 1.0 needs this for all of them.
- **Shrink a failing case.** `tests/fuzz.py` prints a failing query and keeps its file, however long. Let it drop rows, columns
  and verbs for as long as the case still fails. Python only.
- **Damage files at random.** About 15,000 damaged files were tried once, but the script is not in the repository. Write one that
  damages files of each format from a seed, and fails when kj crashes. Python only.
- **More benchmarks.** Add Miller and qsv to [bench/run.py](bench/run.py), for the queries they can express. Python only.
- **`minute` and `second`.** There is `hour`, but nothing finer. A good first function: the proposal is short, and the table in
  [docs/internals.md](docs/internals.md#adding-to-it) lists every place that has to know about it.

The [roadmap](ROADMAP.md) has the larger ones. Talk to us before you start on one of those.

## License

What you contribute is under the [Apache License 2.0](LICENSE), like the rest. A change to the patches in `toolchain/` is under
UltraLang's [MIT license](toolchain/LICENSE-ultralang), so that it can go upstream.
