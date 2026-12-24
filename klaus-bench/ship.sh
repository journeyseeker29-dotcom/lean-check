#!/usr/bin/env bash
# ship.sh - bench stand-in for the closing step: one full build and one review, always GO in the made-up GitHub.
echo "$2" > "$BENCH_GH_STATE/build-1"
echo "build run 1: pass"
echo "review run 2: pass"
echo "GO"
