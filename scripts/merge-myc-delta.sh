#!/bin/sh
# Git merge driver for append-only MYCD3 journals.
# Usage: merge-myc-delta.sh BASE OURS THEIRS
# The result is written to OURS, as git expects.
set -eu

if [ "$#" -ne 3 ]; then
    echo "usage: $0 BASE OURS THEIRS" >&2
    exit 2
fi

base=$1
ours=$2
theirs=$3
magic=MYCD3

check_magic() {
    if [ -s "$1" ] && [ "$(head -c 6 "$1")" != "$magic" ]; then
        echo "not a MYCD3 journal: $1" >&2
        exit 1
    fi
}

check_magic "$ours"
check_magic "$theirs"

tmp="${ours}.merge.$$"
trap 'rm -f "$tmp"' EXIT HUP INT TERM
if [ ! -s "$ours" ]; then
    cp "$theirs" "$tmp"
elif [ ! -s "$theirs" ]; then
    cp "$ours" "$tmp"
else
    { cat "$ours"; tail -c +7 "$theirs"; } > "$tmp"
fi
mv "$tmp" "$ours"
trap - EXIT HUP INT TERM
