# How it works

```
query text ─ parse ─ bind types ─ push filters down ─ prune columns ─ stages
                                                                        │
  file ─► parse or decode ─► filter ─► compute ─► probe joins ─► sink ──┤ one per worker
                      1,024-row batches in registers                    │
                                             merge in parallel ─► frame ┘
```

The code is cut into layers, each a directory of [lib/kinkajou](../lib/kinkajou) that only uses itself and the ones above it in
this table. `lib.ultra` on top of them is the public API, and the command line in [cli](../cli) is one of its users.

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

## Adding to it

The layers meet in a few places where one side calls the other through a function reference, without knowing it:

| to add | write | and hook it up in |
|---|---|---|
| a format to read | an `open` that fills in the columns of a `Src` and its `scan` ([source](../lib/kinkajou/core/source.ultra)); a columnar format calls `cols_new` instead, and gives a `ColFile` its `fetch` and `part` ([columnar](../lib/kinkajou/format/columnar.ultra)) | `sniff` and `src_open` in [open](../lib/kinkajou/format/open.ultra) |
| a format to write | a function from a frame to an `Out`; with a `WriteJob` its columns are encoded in parallel ([encode](../lib/kinkajou/format/encode.ultra)) | `Of` in [write](../lib/kinkajou/format/write.ultra) |
| an end for a stage | the three functions of `stage_sink`: `open`, `take`, `finish` ([program](../lib/kinkajou/engine/program.ultra)) | `exec_plan` in [run](../lib/kinkajou/engine/run.ultra) |
| a kind of join | a function that finds the pairs, passed to `join_emit` ([join](../lib/kinkajou/engine/join.ultra)) | `node_add` in [run](../lib/kinkajou/engine/run.ultra) |
| a function | a kernel in [kernels](../lib/kinkajou/engine/kernels.ultra) or [geo_kernels](../lib/kinkajou/engine/geo_kernels.ultra) | its name in [parse](../lib/kinkajou/query/parse.ultra), `Op` and its text in [ast](../lib/kinkajou/query/ast.ultra), its type in [types](../lib/kinkajou/query/types.ultra), the call in [stage](../lib/kinkajou/engine/stage.ultra), and [program](../lib/kinkajou/engine/program.ultra) if its results live in the memory of a batch |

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
- `make rebuild` takes the source out of `kj`, compiles it and compares the bytes, see [releasing](releasing.md).
- `tests/*.ultra` are unit and end-to-end tests. `memory_test` raises the limit on memory in small steps until a query
  runs: below that it has to fail with the right message, and either way nothing may be left behind.
- `tests/save_test.py` stops kinkajou at chosen bytes of the output in every format, and kills it at random moments. The
  old file has to be there, or the complete new one.
- `models` has the protocol by which the thread pool hands out jobs, and the one by which it stops when a worker runs out of
  memory. `ultra check` goes through every interleaving. It checks the design, not the compiled code.

GitHub runs `make test` for [every change](../.github/workflows/test.yml), and `make fuzz` and `make formats`
[every night](../.github/workflows/nightly.yml) with new random cases. A failure prints its seed. `make formats` takes one as
`SEED=N`, and without it tries the same cases every time.
