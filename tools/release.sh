#!/usr/bin/env bash
# Pack ./kj into dist/, with checksums. Use `make release`, which builds and checks it first.
#
# The archive depends on nothing but the commit: names are sorted, the owner is 0, and the time is the
# date of the release in CHANGELOG.md. Only another gzip could change its bytes, never those of kj.
set -euo pipefail
export LC_ALL=C TZ=UTC
cd "$(dirname "$0")/.."

version=$(./kj --version | cut -d' ' -f2)
date=$(sed -n "s/^## ${version//./\\.} - \([0-9]\{4\}-[0-9][0-9]-[0-9][0-9]\)$/\1/p" CHANGELOG.md)
[ -n "$date" ] || { echo "CHANGELOG.md has no line '## $version - YYYY-MM-DD'" >&2; exit 1; }

name=kinkajou-$version-linux-x86_64
rm -rf dist
mkdir -p "dist/$name"
install -m 755 kj "dist/$name/kj"
install -m 644 LICENSE toolchain/LICENSE-ultralang "dist/$name/"
cd dist
tar --sort=name --format=ustar --owner=0 --group=0 --numeric-owner --mode=u=rwX,go=rX --mtime="$date 00:00:00" \
  -cf - "$name" | gzip -9n > "$name.tar.gz"
sha256sum "$name.tar.gz" "$name/kj" > SHA256SUMS
cat SHA256SUMS
