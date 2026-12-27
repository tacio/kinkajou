# Security

**Today, do not feed kinkajou files from people you do not trust.** About 15,000 files with random damage gave an error or a
result and never a crash, but nobody has audited the decoders, and no fuzzer guided by coverage has run on them. What it would
take to lift this is in [docs/stability.md](docs/stability.md).

A query is as powerful as the person who runs kj: it can read and overwrite any file that they can. So do not build a query from
the input of strangers either. kj never opens a network connection.

## Reporting a hole

Please report it privately, under **Security > Report a vulnerability** on
[GitHub](https://github.com/tacio/kinkajou/security/advisories/new), with a file or a query that shows it. If that button is missing,
open an issue that says only that you have found something, and we will find another way.

This is a project of one person in their spare time, so there is no promise about how fast an answer comes.

| | |
|---|---|
| A hole | kj reads or writes memory or files that it should not, or runs something, because of what is in a data file |
| An ordinary [bug](https://github.com/tacio/kinkajou/issues/new/choose) | a crash with a harmless cause, a wrong result, a query that takes forever |

Only the latest release gets fixes.
