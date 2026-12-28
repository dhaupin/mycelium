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
check_magic "$base"

tmp="${ours}.merge.$$"
trap 'rm -f "$tmp"' EXIT HUP INT TERM

size_of() {
    wc -c < "$1" | tr -d ' '
}

prefix_matches() {
    # True when the second file is a byte prefix of the first file.
    len=$(size_of "$2")
    [ "$(size_of "$1")" -ge "$len" ] || return 1
    head -c "$len" "$1" | cmp -s - "$2"
}

if [ ! -s "$ours" ]; then
    cp "$theirs" "$tmp"
elif [ ! -s "$theirs" ]; then
    cp "$ours" "$tmp"
elif [ -s "$base" ] && prefix_matches "$ours" "$base" && prefix_matches "$theirs" "$base"; then
    # Both sides extend the same base journal. Keep ours and append only the
    # records theirs added after the base, so shared base records are not
    # replayed twice (replaying them could undo a delete or reorder records).
    base_len=$(size_of "$base")
    { cat "$ours"; tail -c +"$((base_len + 1))" "$theirs"; } > "$tmp"
elif [ -s "$base" ]; then
    # A side rewrote the shared history instead of appending to it. Leave
    # OURS untouched and fail so git reports a conflict for a human to resolve.
    echo "cannot merge diverged MYCD3 journals: base is not a prefix of both sides" >&2
    exit 1
else
    { cat "$ours"; tail -c +7 "$theirs"; } > "$tmp"
fi
mv "$tmp" "$ours"
trap - EXIT HUP INT TERM
