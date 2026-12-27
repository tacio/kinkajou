# Releases

A release is an archive with `kj` and the licenses, and a file `SHA256SUMS` with the hashes of the archive and of the `kj` in it.

## Rebuild a release

You need not believe that the binary was made from this source. Build the same version yourself, in any folder:

```console
$ git clone --branch v0.4.0 https://github.com/tacio/kinkajou && cd kinkajou
$ make release
$ cat dist/SHA256SUMS
```

Both hashes should be those of the release. If only the archive differs, your `gzip` packs differently; what counts is the line
that ends in `/kj`. If that one differs, please [tell us](https://github.com/tacio/kinkajou/issues).

A `kj` also carries its source, without the comments. This takes it out, compiles it and compares, for any kj that this version of the
compiler built:

```console
$ tools/rebuild.sh path/to/kj
$ .toolchain/ultra pull path/to/kj -o kj.ultra      # to read it
```

**What this proves, and what not.** It proves that the binary is what this source and this compiler give. The compiler is built from
source too, but by a seed: the binary of UltraLang v0.89, whose hash is in [build.sh](../toolchain/build.sh). A seed with a
back door could pass it on, and rebuilding would not show it. Trust ends there.

## Make a release

1. Set the version in `cli/main.ultra`. In [CHANGELOG.md](../CHANGELOG.md), move what is under "Unreleased" to `## X.Y.Z - YYYY-MM-DD`.
   The archive takes its time from that date. Update the version on the front page and in [stability.md](stability.md).
2. Run `make -j test`, `make -j fuzz` and `make -j formats`, then `make release`.
3. Commit, push, and wait until the tests pass on GitHub.
4. Tag that commit and push the tag:
   `git tag -a vX.Y.Z -m "kinkajou X.Y.Z" && git push origin vX.Y.Z`
5. GitHub [builds it again](../.github/workflows/release.yml), tests it, and leaves a **draft** with the archive, the checksums and the text of
   the changelog. Compare its `SHA256SUMS` with your own `dist/SHA256SUMS`: they come from two machines.
6. Publish the draft by hand. A published version is never replaced; a mistake gets a new number.
