#!/usr/bin/env bash
# Build kinkajou's UltraLang compiler into .toolchain/ from its published seed.
#
# It is release v0.89 plus the patches next to this script, which add the few
# things that kinkajou needs and Ultra lacks (see README.md there). The seed
# compiler of that release is fetched, its hash checked, and the patched
# source bootstrapped:
# seed -> stage 1 -> stage 2 -> stage 3, where 2 and 3 must be identical.
# Takes a few seconds plus the downloads. Linux x86-64 only.
set -euo pipefail

# v0.89
COMMIT=553ab6b6b8377c9fa7207c6c4964e490e5421a76
SEED_URL=https://github.com/leostera/ultralang/releases/download/v0.89/ultrac-linux-x86_64
SEED_SHA=60edb988762d5ce5f499a69a4a4f7a5f448957fdaf15080a10d3436a3d6bc2a5

[ "$(uname -sm)" = "Linux x86_64" ] || { echo "this script supports Linux x86-64 only" >&2; exit 1; }

here=$(cd "$(dirname "$0")" && pwd)
tc=$(dirname "$here")/.toolchain
version="$COMMIT $(cat "$here"/*.patch | sha256sum | cut -c1-16)"
if [ -x "$tc/ultra" ] && [ "$(cat "$tc/version" 2>/dev/null)" = "$version" ]; then
  echo "toolchain is up to date: $tc/ultra"
  exit 0
fi

mkdir -p "$tc"
work=$(mktemp -d "$tc/build.XXXXXX")
trap 'rm -rf "$work"' EXIT

# Downloads are kept, so a changed patch rebuilds without the network. The seed's
# hash and the source's commit id are checked every time.
cache=$tc/cache
mkdir -p "$cache"
seed_ok() { echo "$SEED_SHA  $cache/seed" | sha256sum -c --quiet 2>/dev/null; }
if ! seed_ok; then
  echo "fetching the seed compiler"
  curl -fsSL -o "$cache/seed" "$SEED_URL"
  seed_ok || { echo "the seed compiler does not match its published hash" >&2; exit 1; }
fi
if ! git -C "$cache/src.git" cat-file -e "$COMMIT^{tree}" 2>/dev/null; then
  echo "fetching the source"
  rm -rf "$cache/src.git"
  git init -q --bare "$cache/src.git"
  git -C "$cache/src.git" fetch -q --depth 1 https://github.com/leostera/ultralang.git "$COMMIT"
fi
cp "$cache/seed" "$work/seed"
chmod +x "$work/seed"
mkdir "$work/src"
git -C "$cache/src.git" archive "$COMMIT" | tar -x -C "$work/src"
for p in "$here"/*.patch; do (cd "$work/src" && GIT_CEILING_DIRECTORIES="$work" git apply "$p"); done

echo "bootstrapping"
cd "$work/src"
"$work/seed" build --native examples/ultrac --lib-dir lib -o "$work/s1" >/dev/null
"$work/s1" build --native examples/ultrac --lib-dir lib -o "$work/s2" >/dev/null
"$work/s2" build --native examples/ultrac --lib-dir lib -o "$work/s3" >/dev/null
cmp "$work/s2" "$work/s3" || { echo "bootstrap did not reach a fixed point" >&2; exit 1; }
"$work/s3" build --native examples/ultra --lib-dir lib -o "$work/ultra" >/dev/null

"$work/ultra" test tests/lang/kj_builtins.ultra --lib-dir lib >/dev/null
"$work/ultra" test tests/lang/fn_refs_any_effect.ultra --lib-dir lib >/dev/null
"$work/ultra" test tests/lang/kj_try.ultra --lib-dir lib >/dev/null
"$work/ultra" test tests/lang/kj_sys_call.ultra --lib-dir lib >/dev/null
mv -f "$work/ultra" "$tc/ultra"
rm -f "$tc/commit"
echo "$version" > "$tc/version"
echo "ready: $tc/ultra"
