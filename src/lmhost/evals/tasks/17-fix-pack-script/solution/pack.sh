#!/usr/bin/env bash
# pack.sh SRC OUT: archive the folder SRC as OUT/NAME.tar.gz, where NAME is the last part of SRC,
# write OUT/NAME.tar.gz.sha256, and print the archive's path.
set -euo pipefail

src=$1
out=$2
name=$(basename "$src")
archive=$out/$name.tar.gz

if [ ! -d "$src" ]; then
    echo "pack.sh: no such folder: $src" >&2
    exit 1
fi
mkdir -p "$out"
if ! tar -czf "$archive" -C "$(dirname "$src")" "$name"; then
    rm -f "$archive"
    exit 1
fi
(cd "$out" && sha256sum "$name.tar.gz" > "$name.tar.gz.sha256")
echo "$archive"
