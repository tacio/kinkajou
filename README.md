# kinkajou

*Named after the honey bear: small, quick, and strictly speaking not a bear.*

![A kinkajou hangs from a branch by its tail and lifts one glowing cell out of a column of honeycomb.](docs/banner.jpg)

[![test](https://github.com/tacio/kinkajou/actions/workflows/test.yml/badge.svg)](https://github.com/tacio/kinkajou/actions/workflows/test.yml)
[![nightly](https://github.com/tacio/kinkajou/actions/workflows/nightly.yml/badge.svg)](https://github.com/tacio/kinkajou/actions/workflows/nightly.yml)

Ask questions of CSV, Parquet, Arrow and GeoJSON files from the shell. kinkajou is a dataframe engine in one static binary
of about 480 KB that depends on nothing. The command is `kj`.

```console
$ cat sales.csv
rep,region,amount,date
Ana,north,120.10,2024-05-02
Bo,south,80.20,2024-05-03
Ana,north,40.20,2024-06-11
Cy,south,300.00,2024-06-12

$ kj 'sales.csv | group region agg n = count(), total = sum(amount) | sort total desc'
region    n   total
str     int  dec(2)
──────  ───  ──────
south     2  380.20
north     2  160.30
[2 rows x 3 columns]
```

It knows about geometry too, so matching points to areas takes no GIS:

```console
$ kj 'stops.csv | join left areas.geojson on within(point(lon, lat), geometry) | select stop, area'
stop      area
str       str
────────  ──────
Rossio    centre
Belém     west
Oriente   null
Cacilhas  null
[4 rows x 2 columns]
```

**It is version 0.4: well tested, but not ready for production.** Do not feed it files from people you do not trust.
[docs/stability.md](docs/stability.md) says what is missing.

## Why you might like it

- **Numbers are exact.** `0.1 + 0.2` is `0.3`, because decimals stay decimals until you ask for floats. Nothing overflows
  silently, and `00501` stays a zip code.
- **Types come from all of the data**, not just the first rows. If row 40 million disagrees with the guess, the guess is
  corrected and the scan starts again.
- **The same answer every time**, in the same order, on any number of threads. The one exception is the last digit of a sum of
  floats, in rare cases.
- **It starts in under a millisecond and streams.** Filters, joins to a small table and top-K over CSV need under 20 MB,
  however large the file.
- **Output files are complete or not there**, whether kj is killed or the disk is full.
- **It carries its own source**, and anyone can [rebuild a release](docs/releasing.md#rebuild-a-release) to the same bytes.

Look elsewhere for SQL, notebooks, a cluster, or the fastest aggregation of very large data: DuckDB, Polars and Spark do
those better.

## Install

For Linux on x86-64. Download the archive and `SHA256SUMS` from the
[latest release](https://github.com/tacio/kinkajou/releases/latest) into one folder, then:

```console
$ sha256sum --ignore-missing -c SHA256SUMS
$ tar xzf kinkajou-*-linux-x86_64.tar.gz
$ install -Dm755 kinkajou-*-linux-x86_64/kj ~/.local/bin/kj
```

Or build it, which needs `make`, `git` and `curl`, and no compiler, because it brings its own:

```console
$ git clone https://github.com/tacio/kinkajou && cd kinkajou
$ make
$ ./kj --help
```

## A short tour

A query is a source and a pipeline of verbs: `filter`, `with`, `select`, `drop`, `rename`, `group`, `agg`, `distinct`,
`sort`, `head`, `tail` and `join`. Quote it, so that the shell leaves the bars alone.

```bash
kj 'trips.csv | filter fare > 50 and city != "NYC" | sort fare desc | head 10'
kj 'trips.csv | with rate = tip / fare | group m = month(date) agg rate = mean(rate)'
kj 'trips.csv | join zones.parquet on city | group zone agg n = count()' -o zones.arrow
curl -s https://example.com/data.csv | kj --json '- | distinct city'
kj --explain 'trips.csv | filter fare > 50 | group city agg n = count()'
```

The format of an input follows from its content, that of `-o` from its name.

## How fast

5 million rows on a laptop with 12 threads, against DuckDB and Polars; time and peak memory:

| | kinkajou | DuckDB | Polars |
|---|---:|---:|---:|
| CSV: filter, 8 groups | 213 ms, 16 MB | 574 ms, 340 MB | 215 ms, 428 MB |
| CSV: 1M groups, top 10 | 794 ms, 593 MB | 664 ms, 574 MB | 289 ms, 462 MB |
| Parquet: filter, 8 groups | 92 ms, 42 MB | 66 ms, 134 MB | 52 ms, 181 MB |
| Parquet: full sort | 615 ms, 380 MB | 223 ms, 304 MB | 474 ms, 465 MB |

So it is level with the best when it streams over CSV, and the slowest of the three on most Parquet. All queries, how they
were measured, and a spatial join against GeoPandas are in [docs/benchmarks.md](docs/benchmarks.md).

## More

| | |
|---|---|
| [The query language](docs/language.md) | verbs, functions, files, types, geometry, exact semantics and limits |
| [As a library](docs/library.md) | using it from an UltraLang program |
| [How it works](docs/internals.md) | the layers, where to add something, and how it is tested |
| [Roadmap](ROADMAP.md) | where it is going, first of all to [business rules](experiments/rules/README.md) that are checked on every input they allow |
| [Changelog](CHANGELOG.md) | what changed for users |
| [Contributing](CONTRIBUTING.md) | how to build and test, what a change needs, and first tasks |
| [Security](SECURITY.md) | what is safe today, and how to report a hole |

## About UltraLang

kinkajou is written entirely in [UltraLang](https://github.com/leostera/ultralang), a young language that moves fast. So it
pins the compiler, adds [four small patches](toolchain/README.md), and `make` bootstraps the result into `.toolchain/`. What
we learned about the language, good and bad, is in [docs/ultra-notes.md](docs/ultra-notes.md). You do not need to know any of
it to use kj.

## License

Copyright 2026 Tacio Medeiros. Licensed under the [Apache License 2.0](LICENSE).

The compiler is not part of this repository: `toolchain/build.sh` downloads it. The patches next to that script change
UltraLang, which is Copyright 2026 Leo Ostera and has its own license, [MIT](toolchain/LICENSE-ultralang).
