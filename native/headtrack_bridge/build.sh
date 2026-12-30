#!/bin/sh
# Builds the Linux head tracking bridge (a Windows program, run under Wine) with mingw-w64
# and puts it beside the bundled DLL. Run after changing bridge.c.
set -e
cd -- "$(dirname -- "$0")"
CC=${CC:-x86_64-w64-mingw32-gcc}
OUT=../../assets/headtrack/nova-headtrack-bridge.exe
$CC -O2 -Wall -Wextra -s -Wl,--no-insert-timestamp -o "$OUT" bridge.c -lwinmm
ls -l "$OUT"
