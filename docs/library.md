# As a library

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
[examples/top_cities.ultra](../examples/top_cities.ultra) is a complete program.
