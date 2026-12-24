#!/bin/bash
# setup.sh <folder>: what the checks read, fetched into <folder>: repo (Tau Ceti, git objects only, nothing checked out), mathlib (the
# commit that main pins), roadmap; and Lean's own source under ~/.elan/toolchains. Public data, no login; nothing in it is built or run.
# Of an earlier clone ($RUNNER_TEMP/TauCeti/.git, from the cache) only the objects are used, never its config or hooks.
# <folder>/env has the settings for the checks, one NAME=value per line.
set -euo pipefail
D=$1; HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd); OLD=${RUNNER_TEMP:?}/TauCeti/.git; R=$D/repo; UP=https://github.com/TauCetiProject/TauCeti
export GIT_TERMINAL_PROMPT=0 GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
g() { git -C "$R" "$@"; }
main_at() { { cat "$OLD/refs/remotes/origin/main"; sed -n 's# refs/remotes/origin/main$##p' "$OLD/packed-refs"; } 2> /dev/null | grep -xE '[0-9a-f]{40}' | head -n 1; }
missing() { GIT_NO_LAZY_FETCH=1 g ls-tree -r "$1" | awk '$2 == "blob" {print $3}' | sort -u | GIT_NO_LAZY_FETCH=1 git -C "$R" cat-file --batch-check='%(objectname) %(objecttype)' | awk '$2 == "missing" {print $1}'; }
shallow() { git init -q "$1"; git -C "$1" fetch -q --depth 1 "$2" "$3"; git -C "$1" checkout -q --detach FETCH_HEAD; }

mkdir -p "$D"; git init -q "$R"; main=$(main_at || true)
if [ -n "$main" ] && [ -d "$OLD/objects/pack" ]; then
  rm -rf "$R/.git/objects"; mv "$OLD/objects" "$R/.git/objects"; rm -rf "$R/.git/objects/info"; mkdir "$R/.git/objects/info"
fi
g remote add origin "$UP"; g remote add fork "https://github.com/${GITHUB_REPOSITORY_OWNER:?}/TauCeti"
g config core.repositoryformatversion 1; g config extensions.partialClone origin
g config remote.origin.promisor true; g config remote.origin.partialclonefilter blob:none; g config gc.auto 0
if [ -n "$main" ] && GIT_NO_LAZY_FETCH=1 g cat-file -e "$main^{commit}" 2> /dev/null; then g update-ref refs/remotes/origin/main "$main"; else echo "setup: no earlier clone, all of main is fetched"; fi
g fetch -q --no-tags --no-write-fetch-head --filter=blob:none origin +refs/heads/main:refs/remotes/origin/main
M=refs/remotes/origin/main; echo "setup: main $(g rev-parse --short=10 $M), $SECONDS s"

lib=$(g show $M:lake-manifest.json | jq -r '.packages[] | select(.name == "mathlib") | .rev'); [[ $lib =~ ^[0-9a-f]{40}$ ]]
tag=$(g show $M:lean-toolchain); tag=${tag#*:}; [[ $tag =~ ^[A-Za-z0-9.-]+$ ]]; case $tag in nightly*) lean=lean4-nightly;; *) lean=lean4;; esac
shallow "$D/mathlib" https://github.com/leanprover-community/mathlib4 "$lib" & a=$!
shallow "$D/roadmap" https://github.com/TauCetiProject/TauCetiRoadmap refs/heads/main & b=$!
( L=$D/lean; git init -q "$L"; git -C "$L" remote add origin "https://github.com/leanprover/$lean"
  git -C "$L" config remote.origin.promisor true; git -C "$L" config remote.origin.partialclonefilter blob:none
  git -C "$L" fetch -q --depth 1 --filter=blob:none origin "refs/tags/$tag"; git -C "$L" sparse-checkout set --no-cone '/src/**/*.lean'
  git -C "$L" checkout -q --detach FETCH_HEAD; rm -rf "$L/.git"
  mkdir -p "$HOME/.elan/toolchains/source/src"; ln -sfn "$L/src" "$HOME/.elan/toolchains/source/src/lean" ) & c=$!
missing $M > "$D/missing"; n=$(wc -l < "$D/missing")
[ "$n" = 0 ] || g -c fetch.negotiationAlgorithm=noop fetch -q --no-tags --no-write-fetch-head --filter=blob:none origin --stdin < "$D/missing"
wait $a; wait $b; wait $c
echo '{}' > "$D/tags.json"; mkdir -p "$HERE/../prereview-bodies"                       # the lists of working names stay private: empty here
printf '%s\n' "DUPCHECK_REPO=$R" "BODYNAMES_MATHLIB=$D/mathlib" "BODYNAMES_ROADMAP=$D/roadmap/TauCetiRoadmap" "BODYNAMES_TAGS=$D/tags.json" > "$D/env"
echo "setup: Mathlib ${lib:0:10}, Lean $tag, roadmap, $n missing files of main: $SECONDS s"
