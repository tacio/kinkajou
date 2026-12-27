# kinkajou

*Named after the honey bear: small, quick, and strictly speaking not a bear.*

A small columnar dataframe engine written entirely in [UltraLang](https://github.com/leostera/ultralang):
a pocket-sized Polars. It is a lazy, multithreaded, streaming query engine for CSV, Parquet, Arrow and
GeoJSON files that knows about geometry, usable as a command and as a library. No dependencies: codecs,
file formats and geometry are all in here, in a static binary of about 480 KB that starts in under a millisecond.

The command is `kj`. This is version 0.2: well tested, but not ready for production. The [roadmap](ROADMAP.md) says where
it is going, and [docs/stability.md](docs/stability.md) what is missing.

```console
$ kj 'trips.csv | filter fare > 50 | group city agg n = count(), avg = mean(fare) | sort avg desc | head 3'
city              n        avg
str             int     dec(6)
───────────  ──────  ─────────
NYC          321807  75.038942
Seattle      321426  75.012684
Los Angeles  322303  75.006462
[3 rows x 3 columns]
```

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

## Build

Linux x86-64. kinkajou needs a few things that Ultra does not offer, such as reading a file at a
position, so it comes with four [small compiler patches](toolchain/README.md). `make` first bootstraps a
pinned and patched compiler into `.toolchain/` (it needs `curl` and `git`, checks the seed's SHA-256
and that the bootstrap reaches a fixed point).

```console
$ make               # toolchain + ./kj
$ make -j test       # modules, unit tests, protocol models, output files, 300 fuzz cases
$ make -j formats    # files and geometry against Arrow, Polars, DuckDB and GEOS (needs uv)
$ make -j fuzz       # 20,000 fuzz cases
```

## The language

A query is a source and a pipeline of verbs.

| verb | |
|---|---|
| `filter EXPR` | keep rows where it is true (not null) |
| `with NAME = EXPR, ...` | add or replace columns; later ones see earlier ones |
| `select COL, NAME = EXPR, ...` | keep only these |
| `drop COL, ...` / `rename NEW = OLD, ...` | |
| `group KEY, ... agg NAME = AGG, ...` | keys may be computed: `group m = month(date) agg ...` |
| `agg NAME = AGG, ...` | aggregate everything into one row |
| `distinct [COL, ...]` | |
| `sort COL [desc], ...` | stable; nulls last either way |
| `head N` / `tail N` | |
| `join [left\|semi\|anti] SRC on L [== R], ...` | `SRC` can be `(file \| verb ...)` |
| `join ... SRC on within(L, R)` | spatial join; also `contains`, `intersects` and `near(L, R, metres)` |

- **Sources**: a path (quoted if it has spaces), `-` for stdin, `@name` for a frame registered through the library.
- **Operators**: `+ - * / %`, `== != < <= > >=`, `and or not`, `is null`, `is not null`, `in (a, b)`.
- **Functions**: `abs round floor ceil sqrt int dec float str len lower upper trim contains starts_with
  ends_with slice coalesce if date timestamp utc year month day hour`, and [those for geometry](#geometry).
- **Aggregates**: `count sum mean min max first last n_unique median`, and arithmetic over them:
  `sum(tip) / sum(fare)`.

Output is a table, `--csv`, `--json` (JSON lines), `--arrow` (a stream, for pipes) or `-o FILE`, where the
name decides the format. `--explain` prints the optimized plan. See `kj --help` for the rest.

The file of `-o` appears when it is complete, or not at all. Until then an old one stays as it was, also when kj is
killed or the disk is full, and whoever reads it sees the old version or the new one. That takes room for both in the
same folder, and time to flush the new one to disk: 0.3 to 0.5 seconds for 100 MB on an SSD. Links are followed; the
permissions and the group stay, and the owner if the system allows it. Hard links and access lists do not. Pipes and
devices, such as `/dev/stdout`, are written to directly.

```console
$ kj --explain 'trips.csv | join zones.csv on city | with t = fare + tip | filter rate > 1 and fare > 50 | group zone agg s = sum(t)'
scan trips.csv  [3 of 7 columns: city str, fare dec(2), tip dec(2)]
filter fare > 50
join inner on city
    scan zones.csv  [3 of 3 columns: city str, zone str, rate dec(1)]
    filter rate > 1
with t = fare + tip
group zone agg s = sum(t)
```

## Files

What a file is follows from its content, not its name, also on standard input, behind links, and for pipes with a name
such as `<(...)`. Pipes are read whole before the query starts.

| | read | write |
|---|---|---|
| CSV | any separator | `-o x.csv` |
| Parquet | all encodings; Snappy, gzip, LZ4 and Zstandard; pages v1 and v2 | `-o x.parquet`: Snappy, dictionaries, bounds per row group |
| Arrow | files (Feather 2) and streams; LZ4 and Zstandard; dictionaries, views | `-o x.arrow`, `-o x.arrows` or `--arrow` |
| GeoJSON | a collection, or a feature per line | `-o x.geojson`, `-o x.geojsonl` |
| JSON lines | | `-o x.json` |

- Of Parquet and Arrow only the columns that a query uses are read. In Parquet, row groups whose bounds rule
  out a match with a filter right after the source are skipped, for geometry as well; `--time` says how many were read.
- Fields of structs become columns `a.b`. Lists, maps and unions are left out, and a note says so.
- Types that kinkajou does not have are read as the nearest one: durations as seconds, times of day and UUIDs as
  text, enums and dictionaries as their values. Decimals keep 9 digits after the point. A column of integers that need more than 63 bits becomes text.
- GeoJSON is read whole, by one thread. Nested properties become JSON text.
- Of JSON only GeoJSON can be read yet. JSON lines, an array of objects, and any JSON after a byte order mark, GeoJSON
  too, are an error.
- Written Parquet and Arrow store decimals as decimals, times in milli-, micro- or nanoseconds, and geometry as WKB
  marked the way GeoParquet 1.1 and GeoArrow ask for.

## Types

| type | from | notes |
|---|---|---|
| `int`, `dec(n)` | numbers in CSV | exact, up to 9 decimals |
| `float` | Parquet, Arrow, `float(x)` | IEEE double; mixed with exact numbers the result is a float |
| `str`, `bool` | | text is UTF-8 |
| `date` | Parquet, Arrow, `date(x)` | `date - date` is days, `date + 30` a date |
| `time` | Parquet, Arrow, `timestamp(x[, digits])` | no time zone |
| `utc` | Parquet, Arrow, `utc(x[, digits])` | an instant; `utc("2024-05-01T10:00:00+02:00")` is 08:00 |
| `geom` | GeoParquet, GeoArrow, GeoJSON, `geom(text)`, `point(x, y)` | two-dimensional |

A text constant next to a date, time or geometry is read as one: `filter day >= "2024-06-01"`.

## Geometry

Points, lines, polygons, their multi-versions and collections. `geom()` reads WKT, WKB and hexadecimal WKB.

| | |
|---|---|
| `x y xmin ymin xmax ymax geom_type n_points centroid` | |
| `within contains intersects` | exact, see below; `contains(a, b)` is `within(b, a)` |
| `area length distance` | in the units of the coordinates |
| `area_m2 length_m distance_m near(a, b, metres)` | on the globe, from longitude and latitude |
| `geohash(point, n)` | null for other shapes; use `centroid` |

```console
$ kj 'stops.parquet | join (stops.csv | select other = stop, p = point(lon, lat)) on near(at, p, 7000)
      | filter stop < other | select stop, other, m = round(distance_m(at, p))'
stop      other        m  
str       str        int  
────────  ────────  ────  
Belém     Rossio    6922  
Belém     Cacilhas  5982  
Oriente   Rossio    6960  
Cacilhas  Rossio    2977  
[4 rows x 3 columns]
```

- **Yes and no are exact.** Predicates come down to which side of a line a point is on, which is decided
  without rounding error. Two areas that share a border never both contain, or both miss, a point on it by accident: it
  `intersects` both and is `within` neither.
- **Metres are on a sphere** of radius 6,371,008.8 m, which is up to about 0.5% off the real Earth. Edges are
  taken as straight on the map. Coordinates
  beyond 180 and 90 degrees, or in a system known to be another one, are an error; small numbers in an unknown
  system cannot be told from degrees.
- **Coordinate systems** are carried along from file to file and compared: joining EPSG:3857 with longitudes is an
  error. kinkajou does not convert between them. GeoParquet stores them as PROJJSON, so a system known only by its
  code, as from GeoJSON, is lost there, with a note; Arrow keeps it.
- Z and M are dropped with a note. Collections are compared member by member, so an area covered only by two
  members together does not count as within the collection.
- `length` of an area is 0, as in PostGIS.

## As a library

```
use kinkajou

fn main () effects(read, write, alloc, io, state, trap)
  kj = kj_new(0)                       // 0 = one thread per CPU
  df = kj_query(kj, fmt "trips.csv | group city agg n = count()")
  if df == 0; println "{kj.err:s}"; exit(1); end
  for row in 0..df.n
    println "{kj_text(kj, df, row, 0):s} {kj_int(df, row, 1)}"
  end
  kj_free(df)
```

A frame is yours until `kj_free`. Everything else that a query used is given back when it ends, so a session can run
queries for as long as the program lives. Texts from `kj_text` and the like are made with your program's allocator, and
Ultra's own never frees; in a long loop, clear one `bytes` and let `kj_put` fill it.

`kj_limit(kj, 2 << 30)` lets the session hold at most 2 GB: what the running query needs, together with the frames that you
keep. A query that needs more fails like any other, with "out of memory" in `kj.err`, and the next one can run. So does
one that the system refuses memory. On the command line it is `--memory 2G`. What counts is the memory that was reserved,
usually 10 to 60 % more than ends up being used, and for small queries on Parquet up to twice as much or a little over.

`kj_register(kj, name, df)` makes a result available to later queries as `@name`, also after `kj_free`, until the name
is given to another frame, or to 0 for none. `kj_save(kj, df, path)` writes it in the format the name asks for.
[examples/top_cities.ultra](examples/top_cities.ultra) is a complete program.

## Semantics worth knowing

- **Numbers are exact unless you ask for floats.** `1.10` is a `dec(2)`, stored as the integer 110, and
  `0.1 + 0.2` is `0.3`. A column has one scale, up to 9 decimals; longer ones are rounded and a note
  says so. `/`, `mean` and `median` give at least 6 decimals. Columns that are floats in the file stay floats.
- **Floats** print as the shortest text that reads back the same. NaN equals itself and sorts after everything else.
  Sums carry their rounding error along, so they are as good as twice the precision.
- **Nothing overflows silently.** Values reach ±4.6·10¹⁸ at the column's scale; beyond that the query
  fails and names the expression. Overflow in a branch that `if`, `coalesce`, `and` or `or` does not
  take is not an error. Integers of 19 digits or more stay text, so ids are never mangled.
- **Types come from the data, all of it.** They are guessed from the first 256 KB and checked on
  every row read; if row 40 million disagrees, the type is widened and the scan restarts. The one
  exception is `head` straight after a scan, which stops early and only knows the rows it read.
- `00501` is text, not 501. Empty fields are null; quoted empty fields are empty text. Rows with
  missing fields get nulls and extra fields are ignored. Dates in CSV are text until `date()` makes them dates;
  `year(x)` and the like take both.
- `null == null` is null, as in SQL. Division by zero is null. Rounding is half away from zero; `%`
  takes the divisor's sign.
- **Results do not depend on the thread count.** Groups come out in order of first appearance and
  every sort is stable. The one exception is the last digit of a sum of floats, which may in rare cases differ.

## How it works

```
query text ─ parse ─ bind types ─ push filters down ─ prune columns ─ stages
                                                                        │
  file ─► parse or decode ─► filter ─► compute ─► probe joins ─► sink ──┤ one per worker
                      1,024-row batches in registers                    │
                                             merge in parallel ─► frame ┘
```

The code is cut into layers, each a directory of [lib/kinkajou](lib/kinkajou) that only uses itself and the ones above it in
this table. `lib.ultra` on top of them is the public API, and the command line in [cli](cli) is one of its users.

| layer | | modules |
|---|---|---|
| `base` | what a cell is, and what can be done with one | `cell` types and limits, `view` text, `num` decimals with 128-bit multiply and divide, `flt` floats, their text and trigonometry, `when` the calendar, `json`, `mem`, `heap` memory that is given back at once, `draft` files that appear when they are complete |
| `codec` | decompression | `snappy` (both ways), `lz4`, `inflate`, `zstd` |
| `geo` | geometries | `wkb` WKB, WKT and GeoJSON, `shape` decoded edges and exact orientation, `relate` predicates, `measure` |
| `core` | what the layers below share | `ctx` the session and its error, `pool` threads, `run` the memory of a query, `frame` tables in memory, `source` a file being read |
| `query` | from text to a typed plan | `parse`, `ast`, `types` and `bind`, `optimize`, `explain` |
| `engine` | running a plan | `run` cuts it into stages and restarts them when a type was wrong; `program` compiles a stage to code over registers, `stage` runs it, `kernels` do the work; `collect`, `group` and `topk` are the sinks, `join` and `geo_join` the probes, `sort` a parallel merge sort |
| `format` | files | `open` finds the reader: `csv`, `parquet`, `arrow` or `geojson`; `columnar` is what Parquet and Arrow share, `convert` turns their types into kinkajou's; `write` finds the writer, `encode` is what the binary ones share |

- **CSV**: workers take turns reading 256 KB blocks, cut at record boundaries by quote parity, and parse them in
  parallel. Memory does not grow with the file.
- **Columnar files** are read a few row groups at a time: fetch, decode pages in parallel, run the query over the result.
- **Grouping** uses hash tables per worker, closed early when they do not reduce the data, then a merge partitioned by hash.
- **Sorting** merges runs sorted per worker with merge-path splitting. `sort | head K` is a streaming top-K.
- **Joins** build the right side once, as a hash table or an R-tree; the left side streams through it.
- **Memory** of a query comes from one heap per worker, and the heaps are dropped when it ends. A small result is copied
  out of them first; a large one keeps them. When there is none left, the worker drops what it is doing, from however
  deep inside it is, the others stop at their next task, and the query ends with an error.

### Adding to it

The layers meet in a few places where one side calls the other through a function reference, without knowing it:

| to add | write | and hook it up in |
|---|---|---|
| a format to read | an `open` that fills in the columns of a `Src` and its `scan` ([source](lib/kinkajou/core/source.ultra)); a columnar format calls `cols_new` instead, and gives a `ColFile` its `fetch` and `part` ([columnar](lib/kinkajou/format/columnar.ultra)) | `sniff` and `src_open` in [open](lib/kinkajou/format/open.ultra) |
| a format to write | a function from a frame to an `Out`; with a `WriteJob` its columns are encoded in parallel ([encode](lib/kinkajou/format/encode.ultra)) | `Of` in [write](lib/kinkajou/format/write.ultra) |
| an end for a stage | the three functions of `stage_sink`: `open`, `take`, `finish` ([program](lib/kinkajou/engine/program.ultra)) | `exec_plan` in [run](lib/kinkajou/engine/run.ultra) |
| a kind of join | a function that finds the pairs, passed to `join_emit` ([join](lib/kinkajou/engine/join.ultra)) | `node_add` in [run](lib/kinkajou/engine/run.ultra) |
| a function | a kernel in [kernels](lib/kinkajou/engine/kernels.ultra) or [geo_kernels](lib/kinkajou/engine/geo_kernels.ultra) | its name in [parse](lib/kinkajou/query/parse.ultra), `Op` and its text in [ast](lib/kinkajou/query/ast.ultra), its type in [types](lib/kinkajou/query/types.ultra), the call in [stage](lib/kinkajou/engine/stage.ultra), and [program](lib/kinkajou/engine/program.ultra) if its results live in the memory of a batch |

State that a worker keeps for one of these hangs off an untyped slot of `Worker`, which only the module that made it
looks into. `tools/modules.py` checks the layers, that every module imports exactly what it uses and compiles on its
own, and that nothing is left unused; `--fix` writes the imports. `make test` includes it. Every function declares its
effects; when one gains an effect, `tools/effects.py` adds it to everyone who calls it.

Every cell is an `i64`: a number, the bits of a double, a day, or for text and geometry a 48-bit address and
a 16-bit length, pointing into the read buffer until something has to keep them.

## Testing

- `tests/fuzz.py` generates random CSVs and pipelines and compares kinkajou byte for byte with a naive
  reference interpreter in Python, with block sizes down to one byte and 1 to 12 threads. A third of the cases have a
  limit on memory. In the last full run 16,741 cases gave a result, without a mismatch, and 2,931 ran out of memory.
- `tests/format_fuzz.py` writes random tables with PyArrow, Polars and DuckDB in random encodings, codecs and page
  layouts and compares what kinkajou reads; then the other way round, with kinkajou writing and the others reading.
  Filters on Parquet, where row groups are skipped, are compared with the same filters on Arrow, where none are.
- `tests/geo_fuzz.py` compares predicates, measures and spatial joins with GEOS on shapes that like to touch,
  overlap and degenerate. Where the two disagree, exact rational arithmetic decides. It found
  `within` and `contains` wrong twice: for a line that changes parts of a multipolygon where they touch, and for borders less
  than a rounding error apart. Both are fixed, and no case is known where kinkajou is wrong.
- About 15,000 files with random damage gave an error or a result, never a crash. That is a test of robustness, not a
  security audit: do not feed kinkajou hostile files where that matters.
- `tests/*.ultra` are unit and end-to-end tests. `memory_test` raises the limit on memory in small steps until a query
  runs: below that it has to fail with the right message, and either way nothing may be left behind.
- `tests/save_test.py` stops kinkajou at chosen bytes of the output in every format, and kills it at random moments. The
  old file has to be there, or the complete new one.
- `models` has the protocol by which the thread pool hands out jobs, and the one by which it stops when a worker runs out of
  memory. `ultra check` goes through every interleaving. It checks the design, not the compiled code.

GitHub runs `make test` for [every change](.github/workflows/test.yml), and `make fuzz` and `make formats`
[every night](.github/workflows/nightly.yml) with new random cases. A failure prints its seed. `make formats` takes one as
`SEED=N`, and without it tries the same cases every time.

## Benchmarks

CSV, 5 million rows, 232 MB:

| query | kinkajou | DuckDB | Polars |
|---|---:|---:|---:|
| count | 64 ms, 12 MB | 416 ms, 329 MB | 24 ms, 287 MB |
| sum + mean | 148 ms, 15 MB | 462 ms, 338 MB | 141 ms, 334 MB |
| filter, 8 groups | 213 ms, 16 MB | 574 ms, 340 MB | 215 ms, 428 MB |
| 1M groups, top 10 | 794 ms, 593 MB | 664 ms, 574 MB | 289 ms, 462 MB |
| distinct users per city | 617 ms, 789 MB | 696 ms, 538 MB | 260 ms, 495 MB |
| median per city | 429 ms, 218 MB | 562 ms, 369 MB | 339 ms, 547 MB |
| join, group | 245 ms, 18 MB | 536 ms, 342 MB | 188 ms, 408 MB |
| top 10 | 190 ms, 19 MB | 716 ms, 302 MB | 284 ms, 493 MB |
| full sort | 653 ms, 360 MB | 696 ms, 554 MB | 539 ms, 673 MB |

The same rows as Parquet, written by DuckDB, 73 MB:

| query | kinkajou | DuckDB | Polars |
|---|---:|---:|---:|
| count | 8 ms, 1 MB | 36 ms, 71 MB | 6 ms, 70 MB |
| sum + mean | 40 ms, 25 MB | 47 ms, 104 MB | 32 ms, 174 MB |
| filter, 8 groups | 92 ms, 42 MB | 66 ms, 134 MB | 52 ms, 181 MB |
| 1M groups, top 10 | 726 ms, 618 MB | 246 ms, 418 MB | 196 ms, 323 MB |
| distinct users per city | 574 ms, 794 MB | 205 ms, 347 MB | 152 ms, 356 MB |
| median per city | 303 ms, 219 MB | 84 ms, 149 MB | 272 ms, 581 MB |
| join, group | 136 ms, 24 MB | 71 ms, 117 MB | 99 ms, 359 MB |
| top 10 | 101 ms, 84 MB | 73 ms, 160 MB | 80 ms, 306 MB |
| full sort | 615 ms, 380 MB | 223 ms, 304 MB | 474 ms, 465 MB |

Two million points in Parquet, joined to 2,500 polygons of 64 corners in GeoJSON, counted per polygon:

| kinkajou | kinkajou, 1 thread | GeoPandas 1.2.1 |
|---:|---:|---:|
| 411 ms, 66 MB | 1,966 ms, 58 MB | 2,895 ms |

i7-9750H (6 cores, 12 threads), files in the page cache, DuckDB 2.0.1, Polars 2.2.0, best of 5 fresh processes.
All engines return the same rows. The Python engines' times leave out interpreter start-up and imports, but
their memory includes them.

- On CSV, queries that stream (scans, filters, joins to a small table, top-K) are roughly level with Polars,
  apart from a bare `count`, ahead of DuckDB, and need under 20 MB, however large the file.
- On Parquet kinkajou is the slowest of the three in most queries: level with DuckDB to 2 times slower when streaming,
  about 3 times when grouping or sorting. Eight bytes for every cell is simple, but it is a lot of memory to move.
- High-cardinality grouping is the weak spot everywhere, and hungrier than both.
- This is one machine and one data set.

The header of [bench/run.py](bench/run.py) says how to reproduce this.

## Limits

- One file per source: no globs, no partitioned datasets, no object storage. No Brotli, no encrypted Parquet.
- No lists or maps, no conversion between coordinate systems, no buffers, unions or intersections of shapes, and of
  GeoArrow's own layouts only points.
- Everything after a `sort`, `group` or the right side of a `join` lives in memory, and nothing spills to
  disk. When memory runs out, the query fails.
- No regular expressions, window functions, pivots or standard deviation.
- `len`, `slice`, `lower` and `upper` work on bytes and ASCII letters.
- Built and tested on Linux x86-64 only.

## Experiments

[experiments/rules](experiments/rules/README.md) is a prototype of where kinkajou may be going: business rules that are
checked on every input they allow, and programs that can prove which rules they contain.

## About UltraLang

Ultra is young and moves fast, which is why the compiler commit is pinned. It already ships `ultracsv` and
`ultrasql` among its examples; kinkajou shares no code with them. When to move to a newer version is discussed in
[toolchain/README.md](toolchain/README.md#moving-on).

What writing kinkajou taught us about the language, good and bad, is in [docs/ultra-notes.md](docs/ultra-notes.md).

## License

Copyright 2026 Tacio Medeiros. Licensed under the [Apache License 2.0](LICENSE).

The compiler is not part of this repository: `toolchain/build.sh` downloads it. The patches next to that script change
UltraLang, which is Copyright 2026 Leo Ostera and has its own license, MIT.
