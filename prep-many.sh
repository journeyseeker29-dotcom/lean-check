#!/bin/bash
# prep-many.sh <k>: piece <k> of prep-many.yml - the fast compile of one pull request inside our fork, in the clone that the
# pieces before it used. It does what tc-verify.yml's mode=fast does for one head: the live head is compared, the head is
# fetched and checked out, the merge into main is tried, and ONLY the modules that the head changes against its merge base
# are built (no importers, no lint, no verifier). Never a full check; never licenses self-tested.
# Env: ITEMS ("<pull request>:<40-hex head>" separated by blanks), RUNNER_TEMP, GITHUB_REPOSITORY_OWNER, LIMIT_S (seconds for
# one piece, everything included). Out: $RUNNER_TEMP/out-<k>/compile-<k>.txt (what was built, the compiler errors, the status line)
# and result.json {pr, head, compile: "compiles" | "errors" | "no verdict", checks: exit code of the text checks (0 | 1 | 2) or
# null when they did not run, status, why, seconds, note}; the text checks' own files are in out-<k>/checks/ (prep-many-checks.sh).
# The exit code is always 0: the answer is result.json, and a piece that fails or hangs must not stop the next one.
set -u
k=${1:?piece number}; T=$RUNNER_TEMP/TauCeti; out=$RUNNER_TEMP/out-$k; LIMIT=${LIMIT_S:-720}
fork=https://github.com/${GITHUB_REPOSITORY_OWNER:?}/TauCeti; NOTE="fast, not a full check; never licenses self-tested"
read -r -a items <<< "${ITEMS:?}"
if [ "$k" -gt "${#items[@]}" ]; then echo "prep-many: no piece $k"; exit 0; fi
IFS=: read -r PR HEAD <<< "${items[k-1]}"
mkdir -p "$out"; txt=$out/compile-$k.txt; log=$RUNNER_TEMP/fast-$k.log; : > "$log"; : > "$txt"
t0=$(date +%s); st=incomplete; why="the step ended early without a verdict"; bp=""
say() { printf '%s\n' "$*" | tee -a "$txt"; }
left() { echo $(( LIMIT - ($(date +%s) - t0) )); }
strays() {                                  # nothing of this piece may run on into the next one
  [ -z "$bp" ] || kill -KILL -- "-$bp" 2>/dev/null
  pkill -KILL -x lean 2>/dev/null; pkill -KILL -x lake 2>/dev/null; true
}
result() {                                  # result <exit code of the text checks, or null>
  jq -n --arg pr "$PR" --arg head "$HEAD" --arg compile "$c" --arg status "$st" --arg why "$why" --arg note "$NOTE" \
     --argjson seconds "$(( $(date +%s) - t0 ))" --argjson checks "$1" \
     '{pr: ($pr | tonumber), head: $head, compile: $compile, checks: $checks, status: $status, why: $why, seconds: $seconds, note: $note}' \
     > "$out/result.json.tmp" && mv "$out/result.json.tmp" "$out/result.json"
}
finish() {                                  # every way out of this script
  trap - EXIT; trap '' TERM INT; set +e
  strays
  if [ "$st" != fast-ok ] && [ -s "$log" ]; then
    say "prep-many: compiler errors begin"
    # an error line with its continuation lines, up to the next message of any kind
    LC_ALL=C awk '/^error: TauCeti\//{p=1; n++; print; next} /^(error|warning|info|trace): |^[^ -~]+ \[|^Some required /{p=0} p
                  END{exit !n}' "$log" > "$log.err" ||
      LC_ALL=C grep -a -v -E $'^(\xe2\x9c\x94 |trace: )' "$log" | tail -n 40 > "$log.err"
    LC_ALL=C cut -c1-600 "$log.err" | sed 's/^::/ ::/' | tee -a "$txt"
    say "prep-many: compiler errors end"
  fi
  say "prep-many: status $st | $why; $NOTE"
  case "$st" in fast-ok) c=compiles ;; fast-failed) c=errors ;; *) c="no verdict" ;; esac
  result null; echo "prep-many: piece $k, fork PR $PR at ${HEAD:0:10}: $c, $(( $(date +%s) - t0 )) s"
  # The text checks of this piece run beside (prep-many-checks.sh): their answer is waited for, the compile's is written already.
  C=$RUNNER_TEMP/checks
  if [ -s "$C/pid" ]; then
    w0=$(date +%s)
    while [ ! -e "$C/rc-$k" ] && kill -0 "$(cat "$C/pid")" 2>/dev/null && [ $(( $(date +%s) - w0 )) -lt "${CHECK_WAIT_S:-660}" ]; do sleep 2; done
    if [ -e "$C/rc-$k" ]; then crc=$(cat "$C/rc-$k"); case "$crc" in 0|1|2) ;; *) crc=2 ;; esac
    else crc=2; mkdir -p "$out/checks"; echo "checks: ERROR - no result of the text checks $(( $(date +%s) - w0 )) s after the compile (no verdict)" >> "$out/checks/report.txt"; fi
    LC_ALL=C cut -c1-600 "$out/checks/report.txt" | sed 's/^::/ ::/'
    result "$crc"; echo "prep-many: piece $k, fork PR $PR: text checks exit $crc, waited $(( $(date +%s) - w0 )) s for them"
  fi
  exit 0
}
trap finish EXIT
trap 'st=incomplete; why="stopped by a signal (run cancelled, or a time limit)"; exit 143' TERM INT
# within <seconds> <command..>: the command in a process group of its own, ended with all its children when the time is over.
# It waits in a way that a signal to this script can interrupt.
within() {
  local s=$1 rc=0; shift
  [ "$s" -ge 5 ] || return 124
  timeout -k 20 "$s" "$@" & bp=$!
  wait "$bp" || rc=$?
  bp=""; return "$rc"
}

echo "prep-many: piece $k = fork PR $PR at $HEAD; at most $LIMIT s"
strays
live=$(timeout 60 git ls-remote "$fork" "refs/pull/$PR/head" | cut -f1)
[ "$live" = "$HEAD" ] || { why="REFUSED: the live head of fork PR $PR is ${live:-unknown}, not the head given"; exit 1; }
cd "$T" || { why="the clone is not there"; exit 1; }

# The tree, restored completely: the exact head, no file that is not of it, and nothing that a piece before has built.
within 120 git fetch -q "$fork" "pull/$PR/head" || { why="the head could not be fetched"; exit 1; }
[ "$(git rev-parse FETCH_HEAD)" = "$HEAD" ] || { why="the fetched head differs"; exit 1; }
within 300 git checkout -q -f --detach "$HEAD" || { why="the head could not be checked out"; exit 1; }
git clean -q -f -d -x -e /.lake && rm -rf .lake/build || { why="the tree could not be cleaned"; exit 1; }
[ -z "$(git status --porcelain | sed -n 1p)" ] || { why="the checkout differs from the head"; exit 1; }
say "prep-many: base (origin/main) $(git rev-parse --short=10 origin/main), merge-base $(git merge-base origin/main HEAD | cut -c1-10)"
# A head that no longer merges into main cannot be judged against it.
mrc=0; git merge-tree --write-tree origin/main HEAD > "$RUNNER_TEMP/merge-tree-$k.txt" 2>&1 || mrc=$?
if [ "$mrc" = 1 ]; then
  say "prep-many: $(grep -a -c '^CONFLICT' "$RUNNER_TEMP/merge-tree-$k.txt" || true) conflict(s); the first ones:"
  grep -a '^CONFLICT' "$RUNNER_TEMP/merge-tree-$k.txt" | cut -c1-200 | sed -n '1,10p' | tee -a "$txt" || true
  why="merge conflict with main: fork PR $PR at ${HEAD:0:10} does not merge into origin/main $(git rev-parse --short=10 origin/main)"; exit 1
elif [ "$mrc" != 0 ]; then
  say "prep-many: NOTE the merge check could not run (git merge-tree exit $mrc)"
fi

# What the head changes. Before any command of Lake runs in this tree: a change of a pin or of the lakefile is not for here.
git -c core.quotePath=false diff --no-renames --name-status "$(git merge-base origin/main HEAD)" HEAD > "$RUNNER_TEMP/changed-$k.txt" ||
  { why="the changed files could not be listed"; exit 1; }
if cut -f2 "$RUNNER_TEMP/changed-$k.txt" | grep -qxE 'lake-manifest\.json|lean-toolchain|lakefile\.(toml|lean)'; then
  why="the change touches a pin or the lakefile: only the full check can judge it"; exit 1
fi
gone=$(grep -cE $'^D\t.*\\.lean$' "$RUNNER_TEMP/changed-$k.txt" || true)
grep -vE $'^D\t' "$RUNNER_TEMP/changed-$k.txt" | cut -f2 | grep -E '\.lean$' > "$RUNNER_TEMP/lean-$k.txt" || true
if grep -vqE "^TauCeti(/[A-Za-z_][A-Za-z0-9_']*)+\.lean\$" "$RUNNER_TEMP/lean-$k.txt"; then
  why="a changed Lean file is no module of TauCeti/: only the full check can judge it"; exit 1
fi
mapfile -t mods < <(sed -e 's/\.lean$//' -e 's,/,.,g' -e 's/^/+/' "$RUNNER_TEMP/lean-$k.txt")
if [ "${#mods[@]}" = 0 ]; then why="no changed module to build"; exit 1; fi

# Mathlib's oleans are here for the pins of the tree that had them fetched last (main, at first). A head on an older main
# has other pins: they are fetched for it, as a job of its own would.
pins() { git rev-parse "HEAD:lake-manifest.json" "HEAD:lean-toolchain" 2>/dev/null | tr '\n' ' '; }
if [ "$(pins)" != "$(cat "$RUNNER_TEMP/pins.txt" 2>/dev/null)" ]; then
  say "prep-many: other pins than the tree before: Mathlib's oleans are fetched for this head"
  echo unknown > "$RUNNER_TEMP/pins.txt"
  within "$(left)" lake exe cache get > "$RUNNER_TEMP/mathlib-cache-$k.log" 2>&1 ||
    { tail -n 5 "$RUNNER_TEMP/mathlib-cache-$k.log" | cut -c1-600; why="Mathlib's oleans could not be fetched for the pins of this head"; exit 1; }
  pins > "$RUNNER_TEMP/pins.txt"
fi

say "$(printf 'prep-many: fast build of %s\n' "${mods[@]:0:50}")"
ok=""
for pause in 5 60 0; do
  if within "$(left)" lake cache get --service tauceti-public --repo TauCetiProject/TauCeti --mappings-only --max-revs=100 > "$log.map" 2>&1; then ok=1; break; fi
  sleep "$pause"
done
if [ -z "$ok" ]; then tail -n 5 "$log.map" | cut -c1-600; why="the published cache map could not be fetched"; exit 1; fi
d=$(left); brc=0; b0=$(date +%s)
if [ "$d" -lt 30 ]; then why="the time limit of $LIMIT s for one piece was used up before the build"; exit 1; fi
within "$d" lake build --iofail "${mods[@]}" > "$log" 2>&1 || brc=$?
say "prep-many: lake build exit $brc after $(( $(date +%s) - b0 )) s; fetched $(grep -a -c '\] Fetched ' "$log" || true), built $(grep -a -c '\] Built ' "$log" || true)"
what="${#mods[@]} changed module(s), importers not built"
if [ "$gone" != 0 ]; then what="$what, $gone deleted file(s) not judged"; fi
if [ "$brc" = 0 ]; then st=fast-ok; why="$what"
elif [ "$brc" = 124 ] || [ "$brc" = 137 ]; then why="the time limit ended the build after $d s ($LIMIT s for one piece)"; exit 1
elif grep -a -qE '^(error: TauCeti/|- TauCeti\.)' "$log"; then st=fast-failed; why="$(grep -a -c '^error: TauCeti/' "$log" || true) error(s) in $what"; exit 1
else why="lake build ended with exit $brc without an error in a TauCeti module"; exit 1
fi
