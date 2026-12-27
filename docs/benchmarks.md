# Benchmarks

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

The header of [bench/run.py](../bench/run.py) says how to reproduce this.
