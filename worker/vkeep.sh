#!/usr/bin/env bash
# vkeep.sh: build outputs kept from one part of a full verification to the next (see the header of
# .github/workflows/tc-verify.yml, "resume").
#
#   fetch   with the input resume_from, before any code of the pull request runs (the only action that uses the job's
#           login): asks GitHub about the run that was named and fetches its artifact tc-verify-kept. Only a run of
#           this repository (never of a fork), of this workflow file, started by workflow_dispatch, ended, and named
#           for exactly this pull request and head commit as a full check ("tc-verify | <PR> @ <head>") is taken.
#   take    after the build folder is set up and before the verifier starts: the pack that fetch has brought is checked
#           as a whole and put into the build folder .lake/build of the checkout (worker/vkeep.py take), or nothing is.
#   pack    after the verifier, when it has not passed: the modules that Lake itself compiled in the build folder of
#           this machine, with their traces, are packed (worker/vkeep.py pack; 20 modules or more) within the time that
#           the job limit leaves, and the workflow stores the pack as the artifact tc-verify-kept of its run.
#
# Lake takes a kept module as built only where the input hash in its trace is the hash of the module's inputs now; the
# official verifier runs unchanged and in full, in the same environment, and its verdict stays the only one. No file of
# the build folder is replaced. Only status lines are printed, never a file name. A pack that is not used is said in
# one warning, and the run builds everything itself.
# This script always ends with 0: it can never fail or pass a verification.
set -u
act=${1:-}; lib=/usr/local/lib; d="${RUNNER_TEMP:-/nonexistent}/kept-in"; o="${RUNNER_TEMP:-/nonexistent}/kept-out"
T="${RUNNER_TEMP:-/nonexistent}/TauCeti"; B="$T/.lake/build"; name=tc-verify-kept; file=kept.tar.zst
repo="repos/${GITHUB_REPOSITORY:-none/none}"; run=${GITHUB_RUN_ID:-0}
PR=${PR:-}; HEAD=${HEAD:-}; PR_REPO=${PR_REPO:-}; FROM=${FROM:-}
say() { echo "tc-verify: $*"; }
py() { env -i HOME="$HOME" PATH="$PATH" timeout --kill-after=5 "$1" nice -n 19 python3 -I "$lib/tc-vkeep.py" "${@:2}"; }
free() { df --output=avail -m "$1" 2>/dev/null | tail -1 | tr -d ' '; }
numbers() { printf '%s' "$1" | grep -Eq '^[0-9]{1,7} [0-9]{1,8} [0-9]{1,6} [0-9]{1,5} [0-9]{1,7}( [0-9]{1,7})?$'; }
asked() {  # the pull request, its repository and the head commit of this run are what the input check has let through
  printf '%s %s %s' "$PR" "$PR_REPO" "$HEAD" | grep -Eq '^[0-9]{1,7} [A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9_.-]+ [0-9a-f]{40}$' &&
    printf '%s' "$run" | grep -Eq '^[1-9][0-9]{0,19}$'
}
store() {  # Lake's cache folder for this checkout (it holds the mappings of the published modules), as Lake itself names it; else the folder of the toolchain
  local s
  s=$(cd "$T" 2>/dev/null && timeout 120 lake env printenv LAKE_CACHE_DIR 2>/dev/null | tail -n 1)
  case "$s" in /*) ;; *) s=$(cd "$T" 2>/dev/null && timeout 60 lean --print-prefix 2>/dev/null | tail -n 1); case "$s" in /*) s="$s/lake/cache" ;; *) s= ;; esac ;; esac
  printf '%s' "$s"
}
unused() { rm -rf "$d"; echo "::warning::tc-verify: the build outputs kept by run ${FROM:-?} are NOT used ($1): this run builds everything itself"; exit 0; }
case "$act" in
  fetch)
    rm -rf "$d"; mkdir -p "$d" 2>/dev/null || unused "no folder for them"
    asked && printf '%s' "$FROM" | grep -Eq '^[1-9][0-9]{0,19}$' || unused "odd input"
    [ "$FROM" != "$run" ] || unused "that is this run"
    wf=${GITHUB_WORKFLOW_REF:-}; wf=${wf#*/*/}; wf=${wf%%@*}            # the file of this workflow, without repository and branch
    case "$wf" in .github/workflows/*.yml) ;; *) unused "this workflow's own file is not known" ;; esac
    kind='fork PR '; [ "$PR_REPO" != TauCetiProject/TauCeti ] || kind='#'
    want="tc-verify | $kind$PR @ $HEAD"                                 # the name of a full check of this pull request and head
    got=$(timeout 60 gh api "$repo/actions/runs/$FROM" 2>/dev/null | jq -r '
        [.path, .event, .repository.full_name, (.repository.id == .head_repository.id | tostring), .status, .display_title] | map(tostring) | join("\u001f")' 2>/dev/null) || got=
    IFS=$'\037' read -r path event full same status title <<< "$got" || true
    [ -n "$got" ] && [ -n "${title:-}" ] || unused "GitHub does not show that run"
    [ "$full" = "${GITHUB_REPOSITORY:-}" ] && [ "$same" = true ] || unused "its run is not one of this repository"
    [ "$path" = "$wf" ] || unused "its run is not one of this workflow"
    [ "$event" = workflow_dispatch ] || unused "its run was not started by workflow_dispatch"
    [ "$status" = completed ] || unused "its run has not ended"
    [ "$title" = "$want" ] || unused "its run was not a full check of this pull request at this head commit"
    a=$(timeout 60 gh api "$repo/actions/runs/$FROM/artifacts?name=$name&per_page=20" 2>/dev/null | jq -r --arg run "$FROM" --arg name "$name" '
        [.artifacts[]? | select(.name == $name and .expired == false and .size_in_bytes > 0 and .size_in_bytes < 4200000000 and (.workflow_run.id | tostring) == $run)]
        | sort_by(.created_at) | last | select(. != null) | "\(.id) \(.size_in_bytes)"' 2>/dev/null) || a=
    printf '%s' "$a" | grep -Eq '^[0-9]{1,20} [0-9]{1,10}$' || unused "that run kept no build outputs, or they have expired"
    set -- $a; id=$1; size=$2
    [ "$(free "$d")" -ge $(( size / 1048576 * 5 + 20000 )) ] 2>/dev/null || unused "too little room"
    timeout 900 gh api "$repo/actions/artifacts/$id/zip" > "$d/a.zip" 2>/dev/null && [ -s "$d/a.zip" ] || unused "they could not be fetched"
    timeout 600 unzip -p "$d/a.zip" "$file" > "$d/pack" 2>/dev/null && [ -s "$d/pack" ] || unused "the artifact holds no pack"
    rm -f "$d/a.zip"
    printf '%s %s\n' "$FROM" "$size" > "$d/from" || unused "no folder for them"
    say "build outputs kept by run $FROM are fetched ($((size / 1048576)) MB; a full check of the same pull request and head commit, of this workflow and repository). They are checked and put into the build folder before the verifier starts"
    ;;
  take)
    [ -e "$d" ] || exit 0                               # fetch has said why
    asked && [ -s "$d/pack" ] && [ -s "$d/from" ] || unused "odd state after the fetch"
    read -r from size < "$d/from" || true
    [ "$from" = "$FROM" ] || unused "odd state after the fetch"
    [ -d "$T/.git" ] && [ ! -L "$T" ] && [ ! -L "$T/.lake" ] && [ ! -L "$B" ] && mkdir -p "$B" 2>/dev/null || unused "the build folder cannot be used"
    [ "$(free "$B")" -ge $(( size / 1048576 * 4 + 5000 )) ] 2>/dev/null || unused "too little room"
    t=$SECONDS
    got=$(py 1500 take "$d/pack" "$B" "$PR" "$PR_REPO" "$HEAD" "$run" "$FROM" 2>/dev/null) || unused "not packed by that run for this pull request and head commit, too old, or not sound"
    numbers "$got" || unused "not sound"
    rm -rf "$d"; set -- $got
    say "build outputs kept by run $FROM are in the build folder: $1 compiled modules, $2 files, $3 MB, packed $4 minutes ago, $5 modules passed over, $((SECONDS - t)) s. Lake takes a module as built only where the input hash in its trace is the hash of its inputs now; the verifier runs in full"
    ;;
  pack)
    kept() { say "the build outputs of this run are not kept ($1)"; exit 0; }
    asked || kept "odd input"
    [ -d "$B/lib/lean" ] && [ ! -L "$B" ] || kept "there is no build folder"
    s=$(store); [ -n "$s" ] && [ -d "$s/outputs/TauCeti" ] || kept "Lake's cache with the mappings of the published modules is not known, so the modules compiled here cannot be told from them"
    left=$(pgrep -c -x 'lake|lean' 2>/dev/null) || left=0
    [ "$left" = 0 ] || say "NOTE $left lake or lean processes are still running; only modules that have their trace are packed"
    # the time that the job limit leaves, less 9 minutes for the upload; an unknown start of the job leaves 4 minutes
    limit=${JOB_LIMIT_S:-}; printf '%s' "$limit" | grep -Eq '^[1-9][0-9]{3,4}$' || limit=5400
    now=$(date +%s); t0=${JOB_T0:-}
    printf '%s' "$t0" | grep -Eq '^[1-9][0-9]{9,10}$' && [ "$t0" -le "$now" ] && [ $((now - t0)) -lt "$limit" ] || t0=$((now - limit + 780))
    secs=$(( t0 + limit - 540 - now )); [ "$secs" -le 900 ] || secs=900
    [ "$secs" -ge 30 ] || kept "the job limit is too near: $((t0 + limit - now)) s are left"
    mkdir -p "$o" 2>/dev/null && [ "$(free "$o")" -ge 6000 ] 2>/dev/null || kept "too little room"
    f="$o/$file"; rm -f "$f" "$f.part"; t=$SECONDS
    got=$(py $((secs + 120)) pack "$B" "$s" "$f" "$PR" "$PR_REPO" "$HEAD" "$run" "$secs" 2>/dev/null); rc=$?
    rm -f "$f.part"
    if [ $rc = 3 ]; then
      printf '%s' "$got" | grep -Eq '^[0-9]{1,7} [0-9]{1,7}$' || got="? ?"
      set -- $got; kept "Lake compiled fewer than 20 modules on this machine: $1 of the $2 modules in the build folder"
    fi
    if [ $rc = 0 ] && [ -s "$f" ] && [ ! -L "$f" ] && numbers "$got"; then
      set -- $got
      say "build outputs of this run are packed for a later part: $1 compiled modules of the ${6:-?} in the build folder, $2 files, $3 MB, $4 MB packed, $5 modules left out, $((SECONDS - t)) s of $secs s"
      say "a later part of this check takes them with the input resume_from=$run (same pull request, same head commit; kept for two days)"
      [ -z "${GITHUB_OUTPUT:-}" ] || echo "path=$f" >> "$GITHUB_OUTPUT"
    else
      rm -f "$f"; kept "they could not be packed in $secs s"
    fi
    ;;
esac
exit 0
