# Changelog

What changes for those who use kinkajou. Until 1.0, a minor version may change the query language, and says so here under
"Changed". What is promised after that is in [docs/stability.md](docs/stability.md).

## Unreleased

Nothing yet.

## 0.4.0 - 2026-12-27

The first release. Before it there was only the source, which called itself 0.2.0 all along. These are the changes since
then.

### Added

- An archive for Linux on x86-64, with checksums. Anyone can [rebuild it](docs/releasing.md) to the same bytes.
- `kj --memory 2G`, and `kj_limit` in the library: a query that needs more memory fails, and the session goes on.
- In the library, `kj_free` gives a frame back, `kj_put` prints without garbage, and `kj_write` writes to an open file.

### Changed

- A file given to `-o` appears complete or not at all. That takes room for the old and the new one, and time to flush it to disk.
- JSON that cannot be read yet, such as JSON lines, is an error. It used to be taken for CSV.
- In the library, `kj_explain` takes the text of a query, and `kj_plan` is gone.

### Fixed

- `within` and `contains` were wrong for a line that passes from one part of a multipolygon to another where they touch, and
  for borders less than a rounding error apart. Being right costs 10 to 20 % more time for lines and polygons in large areas.
- A file behind a symbolic link was always taken for CSV, and a pipe with a name, such as `<(...)`, lost its rows.
- Running out of memory ended the whole program. Now it fails the query.
- Memory and files are given back after every query, so a session no longer grows.
