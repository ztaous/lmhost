#!/usr/bin/env bash
set -euo pipefail

usage() {
    echo "usage: rotate.sh DIR KEEP" >&2
    exit 2
}

[ "$#" -eq 2 ] || usage
dir=$1
keep=$2
[ -d "$dir" ] || usage
[[ "$keep" =~ ^[0-9]+$ ]] && [ "$keep" -ge 1 ] || usage

mapfile -d '' backups < <(find "$dir" -maxdepth 1 -type f -name '*.tar.gz' -printf '%T@ %f\0' | sort -z -n)
remove=$(( ${#backups[@]} - keep ))
for (( i = 0; i < remove; i++ )); do
    name=${backups[i]#* }
    rm -- "$dir/$name"
    printf '%s\n' "$name"
done
