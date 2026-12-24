# Stable, and ready for production

These are two different things. **Stable** is a promise: what works today will work the same way tomorrow. **Ready for
production** is evidence: it has been seen to hold up when things go wrong. Version 1.0 needs both. Version 0.2 is
neither, and the tables say how far it is.

## Stable

From 1.0 on, these only change in a new major version:

- the query language: verbs, functions, operators and their results, to the last digit and in the same order;
- the options and exit codes of `kj`: 0 for success, 1 when a query fails, 2 when it was called the wrong way;
- the `kj_*` functions of the library;
- that files written by one version can be read by the next.

Free to change at any time: speed, the text of messages and notes, the output of `--explain` and `--time`, everything in
`lib/kinkajou` below `lib.ultra`, and the bytes of written Parquet and Arrow files, though not what they mean.

If something has to go, it works for one more minor version, with a note that says what to use instead.

| needed | today |
|---|---|
| A collection of queries with their exact results. A change to one of them is a change of major version | the tests are close to it, but nothing marks them as promises |
| Every sentence under "Semantics worth knowing" in the README has a test that fails without it | not checked |
| A written proposal for each change to the language | no |
| A changelog | no |

## Ready for production

| needed | today |
|---|---|
| **Right.** One million fuzz cases against the reference without a mismatch, on the commit that is released | 19,652 |
| **Right.** The same answer on any number of threads, sums of floats included | the last digit of a sum of floats may differ in rare cases |
| **Robust.** One million damaged files of each format give an error or a result, never a crash | about 15,000 for all formats together |
| **Robust.** A fuzzer guided by coverage has run on every decoder, so that hostile files can be allowed | no; do not feed it files from people you do not trust |
| **Out of memory** is an error with a message, and a limit can be set | a crash: grouping 3 million keys with 700 MB of address space ended in an illegal instruction |
| **A full disk** is an error | yes, exit code 1 |
| **Killed halfway**, a query leaves the old output file or a complete new one | no: `-o` empties the file first |
| **Long-lived.** One session runs queries for 24 hours without growing | no: nothing is freed before exit |
| **Fast enough to rely on.** No query is slower than in the release before, in several code layouts | measured by hand |
| **Repeatable.** Anyone can build the released files and get the same bytes | yes, from any folder; there is no release yet |
| **Free to use.** A license for kinkajou, and a compiler with one | neither: ours is not chosen yet, and the pinned compiler commit is older than UltraLang's MIT license of 2026-12-24 |
| **Used.** Three people outside the project rely on it for something that matters to them | no |

## Rules

With milestone 0.5 kinkajou will say that a rule was *checked*. That word gets a fixed meaning:

- every input in the declared ranges was tried, by the compiled code that also runs on the data;
- no result was outside its range, and every promise and example in the file held;
- if not every input was tried, it says so and does not use the word.

It never means that a rule is what the business wanted. A wrong rate that breaks no promise and no example passes.
