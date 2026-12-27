# The query language

Everything that `kj` understands, and what it means. New here? The [front page](../README.md) is shorter.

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
- `sum` and `count` of no values are 0; the other aggregates are null then, except `n_unique`, which is 0.
- `null == null` is null, as in SQL. Division by zero is null. Rounding is half away from zero; `%`
  takes the divisor's sign.
- **Results do not depend on the thread count.** Groups come out in order of first appearance and
  every sort is stable. The one exception is the last digit of a sum of floats, which may in rare cases differ.

## Limits

- One file per source: no globs, no partitioned datasets, no object storage. No Brotli, no encrypted Parquet.
- No lists or maps, no conversion between coordinate systems, no buffers, unions or intersections of shapes, and of
  GeoArrow's own layouts only points.
- Everything after a `sort`, `group` or the right side of a `join` lives in memory, and nothing spills to
  disk. When memory runs out, the query fails.
- No regular expressions, window functions, pivots or standard deviation.
- `len`, `slice`, `lower` and `upper` work on bytes and ASCII letters.
- Built and tested on Linux x86-64 only.
