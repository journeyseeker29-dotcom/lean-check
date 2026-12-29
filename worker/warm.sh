#!/usr/bin/env bash
# warm.sh: kept build outputs (see the header of .github/workflows/tc-worker.yml).
#
#   begin <worker id>    in a repair round, after "keepfix.sh begin" has written down what the lane repairs
#   end   <worker id>    after the round and after "keepfix.sh end"
#   names                in the step after the worker step: the packs of this machine for the two upload steps
#
# A repair that changes a low file of the library has the official verifier compile thousands of modules; a lane that
# runs out of time has lost all of them, and the next machine compiles them again. end packs what Lake itself compiled
# in that lane's own store (worker/warm.py pack; 200 modules or more), unless the round has pushed, and the workflow stores the pack for one
# day as the artifact warm-<forge>-<N> of its run. begin looks for the newest such artifact of an earlier run of this
# workflow in this repository (started by hand or by our tools, never from a pull request) and puts it into the lane's
# store (worker/warm.py take), but only if it was packed against exactly the head commit the pull request has now, is
# younger than 24 hours and holds nothing but compiled modules and their mappings. Lake uses such a module only where
# its inputs are the same to the byte; the official verifier runs unchanged and its verdict stays the only one.
# Nothing is written into a checkout, nothing is told to the agent, no file of a store is replaced. Only status lines
# are printed, never a file name. This script always ends with 0: it can never fail a repair.
set -u
act=${1:-}; lib=/usr/local/lib; d="${RUNNER_TEMP:-/nonexistent}/repair-kept"; w="${RUNNER_TEMP:-/nonexistent}/warm"; o="$w/out"
repo="repos/${GITHUB_REPOSITORY:-none/none}"; run=${GITHUB_RUN_ID:-0}
wf=${TC_WARM_WORKFLOW:-.github/workflows/tc-worker.yml}      # the workflow whose runs may hand over a pack (a test names its own)
api=https://git.taucetiproject.org/api/v1/repos/TauCetiProject/TauCeti
say() { echo "tc-worker: $*"; }
py() { env -i HOME="$HOME" PATH="$PATH" timeout --kill-after=5 "$1" nice -n 19 python3 -I "$lib/tc-warm.py" "${@:2}"; }
isid() { printf '%s' "$1" | grep -Eq '^worker[0-9]{1,3}$'; }
store() { printf '%s' "$HOME/.local/share/tauceti/state/$1/home/.cache/lake"; }
free() { df --output=avail -m "$1" 2>/dev/null | tail -1 | tr -d ' '; }
headnow() {  # <pull request> <forge>: the head commit of the pull request at this moment, or nothing
  if [ "$2" = project ]; then curl -sf -m 15 "$api/pulls/$1" 2>/dev/null | jq -r '.head.sha // empty' 2>/dev/null
  else timeout 20 gh api "repos/TauCetiProject/TauCeti/pulls/$1" --jq '.head.sha // empty' 2>/dev/null; fi | grep -Ex '[0-9a-f]{40}' | head -n 1
}
lane() {  # <file>: sets pr, forge, head from it; fails if there is nothing sound
  pr=; forge=; head=; [ -f "$1" ] && read -r pr forge head _ < "$1" || true
  printf '%s %s %s' "$pr" "$forge" "$head" | grep -Eq '^[0-9]{1,7} (github|project) [0-9a-f]{40}$'
}
case "$act" in
  begin)
    own=${2:-}; isid "$own" && mkdir -p "$w" 2>/dev/null || exit 0
    rm -f "$w/$own.for"
    lane "$d/$own.lane" || exit 0                    # kept repairs do not know what this lane repairs: nothing is kept either
    printf '%s %s %s\n' "$pr" "$forge" "$head" > "$w/$own.for" || exit 0
    [ "$(cat "$w/$own.took" 2>/dev/null)" != "$pr $forge $head" ] || exit 0       # a second round of the same repair
    s=$(store "$own"); t="$w/$own.in"; rm -rf "$t"
    no() { rm -rf "$t"; [ -z "${1:-}" ] || say "kept build outputs of an earlier repair of fix$pr are not used ($1): this repair builds as always"; exit 0; }
    # the newest pack for this pull request that an earlier run of this repository has stored; none: not a word
    a=$(timeout 40 gh api "$repo/actions/artifacts?name=warm-$forge-$pr&per_page=20" 2>/dev/null | jq -r --arg run "$run" '
        [.artifacts[]? | select(.expired == false and .size_in_bytes > 0 and .size_in_bytes < 2300000000 and (.workflow_run.id | tostring) != $run
                              and .workflow_run.repository_id == .workflow_run.head_repository_id)]
        | sort_by(.created_at) | last | select(. != null) | "\(.id) \(.workflow_run.id) \(.size_in_bytes)"' 2>/dev/null) || exit 0
    printf '%s' "$a" | grep -Eq '^[0-9]{1,20} [0-9]{1,20} [0-9]{1,10}$' || exit 0
    set -- $a; id=$1; from=$2; size=$3
    # that run was one of this workflow, started in this repository by hand or by our tools
    [ "$(timeout 40 gh api "$repo/actions/runs/$from" --jq '"\(.path) \(.event) \(.repository.id == .head_repository.id)"' 2>/dev/null)" = "$wf workflow_dispatch true" ] || no "its run is not one of this workflow"
    [ -d "$s/artifacts" ] && [ ! -L "$s" ] && [ ! -L "$s/artifacts" ] || no "this lane's store has not been set up from the copy"
    [ "$(free "$s")" -ge 45000 ] 2>/dev/null || no "too little room"
    mkdir -p "$t" && timeout 300 gh api "$repo/actions/artifacts/$id/zip" > "$t/a.zip" 2>/dev/null && [ -s "$t/a.zip" ] || no "it could not be fetched"
    timeout 120 unzip -p "$t/a.zip" "warm-$forge-$pr.tar.zst" > "$t/pack" 2>/dev/null && [ -s "$t/pack" ] || no "it holds no pack"
    rm -f "$t/a.zip"
    got=$(py 600 take "$t/pack" "$s" "$pr" "$forge" "$head" "$run" 2>/dev/null) || no "not for this head commit, too old, or not sound"
    printf '%s' "$got" | grep -Eq '^[0-9]{1,7} [0-9]{1,8} [0-9]{1,6} [0-9]{1,5} [0-9]{1,7}$' || no "not sound"
    rm -rf "$t"; printf '%s %s %s\n' "$pr" "$forge" "$head" > "$w/$own.took"
    set -- $got
    say "kept build outputs of an earlier repair of fix$pr are in the store of $own: $1 compiled modules, $2 files, $3 MB, packed $4 minutes ago, $((size / 1048576)) MB fetched"
    ;;
  end)
    own=${2:-}; isid "$own" || exit 0
    lane "$w/$own.for" || { rm -f "$w/$own.for"; exit 0; }
    rm -f "$w/$own.for"
    s=$(store "$own"); [ -d "$s/outputs/TauCeti" ] && mkdir -p "$o" 2>/dev/null || exit 0
    f="$o/warm-$forge-$pr.tar.zst"
    # two packs a machine (the two upload steps), and room for one
    [ -e "$f" ] || [ "$(ls "$o" 2>/dev/null | grep -c '\.tar\.zst$')" -lt 2 ] || { say "the build outputs of fix$pr are not kept (this machine keeps two packs)"; exit 0; }
    [ "$(free "$o")" -ge 6000 ] 2>/dev/null || { say "the build outputs of fix$pr are not kept (too little room)"; exit 0; }
    rm -f "$f"; got=$(py 420 pack "$s" "$f" "$pr" "$forge" "$head" "$run" 2>/dev/null); rc=$?
    rm -f "$f.part"
    [ $rc != 3 ] || exit 0                           # few compiled modules: an ordinary repair, nothing to keep, nobody is asked anything
    # a round that has pushed has moved the head of the pull request: its work is there and nothing needs to be kept
    # (asked only here, for the few lanes with a pack, so that an ordinary repair adds no request to the project's server)
    if [ $rc = 0 ]; then now=$(headnow "$pr" "$forge"); [ -z "$now" ] || [ "$now" = "$head" ] || { rm -f "$f"; exit 0; }; fi
    if [ $rc = 0 ] && [ -s "$f" ] && printf '%s' "$got" | grep -Eq '^[0-9]{1,7} [0-9]{1,8} [0-9]{1,6} [0-9]{1,5} [0-9]{1,7}$'; then
      set -- $got; say "build outputs of fix$pr packed for a later repair: $1 compiled modules, $2 files, $3 MB, $4 MB packed, $5 modules left out"
    else
      rm -f "$f"; say "the build outputs of fix$pr could not be packed; a later repair builds as always"
    fi
    ;;
  names)
    i=0
    for f in "$o"/warm-*.tar.zst; do
      [ -f "$f" ] && [ ! -L "$f" ] || continue
      b=${f##*/}; b=${b%.tar.zst}; printf '%s' "$b" | grep -Eq '^warm-(github|project)-[0-9]{1,7}$' || continue
      i=$((i + 1)); [ $i -le 2 ] || break
      [ -z "${GITHUB_OUTPUT:-}" ] || { echo "n$i=$b"; echo "p$i=$f"; } >> "$GITHUB_OUTPUT"
      say "pack $i of this machine: $b, $(( $(stat -c %s "$f") / 1048576 )) MB"
    done
    ;;
esac
exit 0
