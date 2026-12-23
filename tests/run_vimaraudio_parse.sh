#!/bin/sh
# Build and run tests/test_vimaraudio_parse.c on this machine (not on the monitor). Needs gcc only.
set -eu
cd "$(dirname "$0")/.."
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
gcc -O1 -Wall -o "$out/vimaraudio_parse" tests/test_vimaraudio_parse.c
"$out/vimaraudio_parse"
