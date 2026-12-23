#!/bin/sh
# Build and run tests/test_bridge_retain.c on this machine (not on the monitor).
# Needs gcc and the BearSSL headers and library (Debian/Ubuntu: apt install libbearssl-dev).
# Use BEARSSL_INC=<dir with bearssl.h> and BEARSSL_LIB=<libbearssl.a or -L... -lbearssl> for a source build.
set -eu
cd "$(dirname "$0")/.."
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
# shellcheck disable=SC2086
gcc -O1 -Wall -Wno-unused-result ${BEARSSL_INC:+-I"$BEARSSL_INC"} -o "$out/bridge_retain" \
    tests/test_bridge_retain.c ${BEARSSL_LIB:--lbearssl}
"$out/bridge_retain"
