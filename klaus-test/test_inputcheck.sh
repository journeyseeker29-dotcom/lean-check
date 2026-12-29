#!/usr/bin/env bash
# Test of the step "Input check" of tc-verify.yml with a stand-in for git (the live head of the pull request). No network.
# Run: bash klaus-test/test_inputcheck.sh <full path of a Python 3 interpreter> [<workflow file>]
set -u
here=$(cd "$(dirname "$0")" && pwd); PYX=${1:?the full path of a Python 3 interpreter}; wf=${2:-$here/../.github/workflows/tc-verify.yml}
W=$(mktemp -d) || exit 1
trap 'rm -rf "$W"' EXIT
B="$W/bin"; mkdir -p "$B"; ok=0; H=$(printf 'a%.0s' $(seq 40))
"$PYX" -I "$here/step.py" "$wf" "Input check" > "$W/step.sh" && [ -s "$W/step.sh" ] && bash -n "$W/step.sh" || { echo "FAIL the step could not be read"; exit 1; }
printf '#!/bin/sh\n[ "$1" = ls-remote ] && printf "%s\\trefs/pull/5/head\\n" || exit 1\n' "$H" > "$B/git"; chmod +x "$B/git"
check() { if eval "$2"; then ok=$((ok + 1)); else echo "FAIL $1"; cat "$W/out"; exit 1; fi; }
step() {  # NAME=value ...: the inputs that differ from a good full check
  : > "$W/env"
  env PATH="$B:$PATH" GITHUB_ENV="$W/env" PR=5 HEAD="$H" DEADLINE_S=4200 LANE=normal MODE=full SPM_MS=2250 PR_REPO=me/TauCeti OWNER=me FROM= "$@" bash -e "$W/step.sh" > "$W/out" 2>&1; rc=$?
}
passed() { [ "$rc" = 0 ] && grep -q "^tc-verify: #5 at $H (live head matches)" "$W/out" && ! grep -q REFUSED "$W/out"; }
refused() { [ "$rc" = 1 ] && [ "$(grep -c '^::error::tc-verify: REFUSED: ' "$W/out")" = 1 ] && grep -qF -- "$1" "$W/out"; }
step;                              check "a full check without resume_from passes" 'passed'
check "the start of the job is written down for the pack step" 'grep -Eq "^JOB_T0=[0-9]{10}$" "$W/env"'
step FROM=52425485786;             check "resume_from = a run id passes" 'passed'
step FROM=52425485786 LANE=long DEADLINE_S=18600; check "lane long still takes 18600 s" 'passed'
step LANE=long DEADLINE_S=18601;   check "lane long refuses more than 18600 s" 'refused "deadline_s must be 300-18600 in lane long"'
step DEADLINE_S=4201;              check "lane normal refuses more than 4200 s" 'refused "deadline_s must be 300-4200 in lane normal"'
for bad in abc 12a "1 2" 012 -5 '$(id)' 123456789012345678901; do
  step FROM="$bad";                check "resume_from '$bad' is refused" 'refused "resume_from must be the id of an earlier run of this workflow, or empty"'
done
step FROM=52425485786 MODE=fast;   check "resume_from with mode fast is refused" 'refused "resume_from needs mode full"'
step MODE=fast;                    check "a fast run without resume_from passes" 'passed'
step HEAD="$(printf 'b%.0s' $(seq 40))"; check "a head that is not the live one is refused as before" 'refused "live head of #5 is"'
step PR_REPO=other/TauCeti;        check "another repository is refused as before" 'refused "repo must be TauCetiProject/TauCeti or me/TauCeti"'
echo "test_inputcheck: $ok checks passed"
