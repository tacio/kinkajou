#!/usr/bin/env bash
# Take the source out of a kj, compile it, and compare the bytes.
#
#   tools/rebuild.sh path/to/kj
#
# It needs the compiler that built the kj: run this from a checkout of the same version, after `make`.
set -euo pipefail
kj=$(realpath "$1")
ultra=$(realpath "$(dirname "$0")/../.toolchain/ultra")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
"$ultra" pull "$kj" -o kj.ultra >/dev/null
# With a relative path, because the binary remembers it.
"$ultra" build kj.ultra -o kj >/dev/null
cmp "$kj" kj || { echo "$1 is not what its own source compiles to" >&2; exit 1; }
echo "rebuilt from its own source, same bytes: $(sha256sum < kj | cut -d' ' -f1)"
