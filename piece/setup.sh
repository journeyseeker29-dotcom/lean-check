#!/bin/bash
# setup.sh <folder>: what the checks read, fetched into <folder>: repo (Tau Ceti, git objects only, nothing checked out), mathlib (the
# commit that main pins), roadmap; and Lean's own source under ~/.elan/toolchains. Public data, no login; nothing in it is built or run.
# Of an earlier clone ($RUNNER_TEMP/TauCeti/.git, from the cache) only the objects are used, never its config or hooks; when they are not
# there or cannot be completed, everything is fetched anew. Each fetch is tried twice.
# <folder>/env has the settings for the checks, one NAME=value per line; it is written last, so without it the setup has failed.
set -euo pipefail
D=$1; HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd); OLD=${RUNNER_TEMP:?}/TauCeti/.git; R=$D/repo; M=refs/remotes/origin/main
FORK=https://github.com/${GITHUB_REPOSITORY_OWNER:?}/TauCeti
export GIT_TERMINAL_PROMPT=0 GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
# The functions below run on the left of `||`, where bash ignores `set -e`: every command in them is chained.
g() { git -C "$R" "$@"; }
here() { GIT_NO_LAZY_FETCH=1 git -C "$R" "$@"; }                                          # an object that is missing is an error, not a download
twice() { "$@" || { echo "setup: '$1' failed, once more"; sleep 5; "$@"; }; }
main_at() { { cat "$OLD/refs/remotes/origin/main"; sed -n 's# refs/remotes/origin/main$##p' "$OLD/packed-refs"; } 2> /dev/null | grep -xE '[0-9a-f]{40}' | head -n 1; }
missing() { here ls-tree -r $M | awk '$2 == "blob" {print $3}' | sort -u | here cat-file --batch-check='%(objectname) %(objecttype)' | awk '$2 == "missing" {print $1}'; }

# clone old|new: the history of main; `old` takes over the objects of the earlier clone (once: they are moved)
clone() {
  local main=""; rm -rf "$R" && git init -q "$R" || return 1
  if [ "$1" = old ]; then
    main=$(main_at || true); [ -n "$main" ] && [ -d "$OLD/objects/pack" ] || return 1
    rm -rf "$R/.git/objects" && mv "$OLD/objects" "$R/.git/objects" && rm -rf "$R/.git/objects/info" && mkdir "$R/.git/objects/info" || return 1
  fi
  g remote add origin https://github.com/TauCetiProject/TauCeti && g remote add fork "$FORK" && g config core.repositoryformatversion 1 &&
    g config extensions.partialClone origin && g config remote.origin.promisor true && g config remote.origin.partialclonefilter blob:none && g config gc.auto 0 || return 1
  [ -z "$main" ] || { here cat-file -e "$main^{commit}" && g update-ref $M "$main"; } || return 1
  g fetch -q --no-tags --no-write-fetch-head --filter=blob:none origin "+refs/heads/main:$M" && here rev-list --count $M > /dev/null
}

# files: every file of main that is not here, in one fetch. noop: git would tell the server that it has all of main, and get nothing
files() {
  missing > "$D/missing" || return 1
  [ ! -s "$D/missing" ] || g -c fetch.negotiationAlgorithm=noop fetch -q --no-tags --no-write-fetch-head --filter=blob:none origin --stdin < "$D/missing" || return 1
  [ -z "$(missing)" ]
}

shallow() { rm -rf "$1" && git init -q "$1" && git -C "$1" fetch -q --depth 1 "$2" "$3" && git -C "$1" checkout -q --detach FETCH_HEAD; }
lean_source() {
  local L=$D/lean; rm -rf "$L"; git init -q "$L" && git -C "$L" remote add origin "https://github.com/leanprover/$1" &&
    git -C "$L" config remote.origin.promisor true && git -C "$L" config remote.origin.partialclonefilter blob:none &&
    git -C "$L" fetch -q --depth 1 --filter=blob:none origin "refs/tags/$2" && git -C "$L" sparse-checkout set --no-cone '/src/**/*.lean' &&
    git -C "$L" checkout -q --detach FETCH_HEAD && rm -rf "$L/.git" &&
    mkdir -p "$HOME/.elan/toolchains/source/src" && ln -sfn "$L/src" "$HOME/.elan/toolchains/source/src/lean"
}

# names: our work names, as the public branches of the fork show them: a description may not hold one (bodynames.py)
names() {
  git ls-remote "$FORK" 'refs/heads/prereview/*' 'refs/heads/staged/*' 'refs/heads/atomic/*' > "$D/names" && [ -s "$D/names" ] &&
    cut -f2 "$D/names" | sed -nE 's#^refs/heads/(prereview|staged)/##p' | jq -Rn '[inputs | {(.): 0}] | add // {}' > "$D/tags.json" &&
    cut -f2 "$D/names" | sed -n "s#^refs/heads/\(atomic/.*\)#update refs/remotes/fork/\1 $(g rev-parse $M)#p" | g update-ref --stdin
}

mkdir -p "$D"; rm -f "$D/env"
clone old || { echo "setup: no usable earlier clone, main is fetched anew"; twice clone new; }
echo "setup: main $(g rev-parse --short=10 $M), $SECONDS s"
lib=$(g show $M:lake-manifest.json | jq -r '.packages[] | select(.name == "mathlib") | .rev'); [[ $lib =~ ^[0-9a-f]{40}$ ]]
tag=$(g show $M:lean-toolchain); tag=${tag#*:}; [[ $tag =~ ^[A-Za-z0-9.-]+$ ]]; case $tag in nightly*) lean=lean4-nightly;; *) lean=lean4;; esac
twice shallow "$D/mathlib" https://github.com/leanprover-community/mathlib4 "$lib" & a=$!
twice shallow "$D/roadmap" https://github.com/TauCetiProject/TauCetiRoadmap refs/heads/main & b=$!
twice lean_source $lean "$tag" & c=$!
files || { echo "setup: the files of main are not complete, everything is fetched anew"; twice clone new; twice files; }
n=$(wc -l < "$D/missing"); wait $a; wait $b; wait $c
twice names; mkdir -p "$HERE/../prereview-bodies"                                        # bodynames wants the folder; here it is empty
printf '%s\n' "DUPCHECK_REPO=$R" "BODYNAMES_MATHLIB=$D/mathlib" "BODYNAMES_ROADMAP=$D/roadmap/TauCetiRoadmap" "BODYNAMES_TAGS=$D/tags.json" > "$D/env"
echo "setup: Mathlib ${lib:0:10}, Lean $tag, roadmap, $n missing files of main: $SECONDS s"
