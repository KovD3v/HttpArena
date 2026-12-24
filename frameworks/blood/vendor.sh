#!/bin/sh
# Copies Blood's own http and tls packages, at the pinned commit, into vendor/ and applies the
# declared patches. Run it on a tree without vendor/.
set -eu
REF=0d07ddcf89721ce27cff19f8a346029fc0f28937 # v0.0.22
cd "$(dirname "$0")"
OUT=${1:-$PWD}
SRC=$(mktemp -d)
git -C "$SRC" init -q
git -C "$SRC" remote add origin https://github.com/anomalyco/blood.git
git -C "$SRC" sparse-checkout set --no-cone /pkg/http/ /pkg/schedule/ /pkg/tls/ '!*_tests.blood'
git -C "$SRC" fetch -q --depth 1 --filter=blob:none origin "$REF"
git -C "$SRC" checkout -q FETCH_HEAD
[ "$(git -C "$SRC" rev-parse HEAD)" = "$REF" ]
for p in http schedule tls; do
    mkdir -p "$OUT/vendor/$p"
    cp -R "$SRC/pkg/$p/." "$OUT/vendor/$p/"
done
for f in http schedule tls tls/io; do
    sed -e 's#"pkg/#"vendor/#g' -e '/test_deps: \[.*\]/d' -e '/test_deps: \[$/,/\]/d' -e '/name: "tests", marks/d' "$SRC/pkg/$f/package.blood" > "$OUT/vendor/$f/package.blood"
done
[ "${PATCH:-1}" = 0 ] || for p in patches/*.patch; do patch -s -d "$OUT" -p1 < "$p"; done
