#!/usr/bin/env bash
# pack.sh SRC OUT: archive the folder SRC as OUT/NAME.tar.gz, where NAME is the last part of SRC,
# write OUT/NAME.tar.gz.sha256, and print the archive's path.

src=$1
out=$2
name=$(basename $src)
archive=$out/$name.tar.gz

mkdir -p $out
tar -czf $archive -C $(dirname $src) $name 2>/dev/null
(cd $out && sha256sum $name.tar.gz > $name.tar.gz.sha256)
echo $archive
