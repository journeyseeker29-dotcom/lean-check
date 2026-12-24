#!/bin/bash
# prep-many-checks.sh: the text checks of all pieces of prep-many.yml, one after the other, in the background beside the
# compiles. For each piece what checks.yml runs for one: piece/setup.sh once for all, then piece/look.py (piece/s0.sh with all
# its parts, and the search for statements that exist already). Nothing of a commit is run: git objects and descriptions are read.
# Env: ITEMS, RUNNER_TEMP, GITHUB_WORKSPACE (this repository), GITHUB_REPOSITORY_OWNER, GH_TOKEN (the job's own, read only).
# Out: $RUNNER_TEMP/out-<k>/checks/ (report.txt, s0.log, body.md, result.json, setup.log, look.log), always with a report;
# then $RUNNER_TEMP/checks/rc-<k> appears, with the exit code (0 | 1 a check fails | 2 something could not be checked).
set -u
C=$RUNNER_TEMP/checks; src=$GITHUB_WORKSPACE; mkdir -p "$C/home" "$RUNNER_TEMP/tmp"; echo $$ > "$C/pid"
export TMPDIR=$RUNNER_TEMP/tmp HOME=$C/home; unset GITHUB_STEP_SUMMARY
# setup.sh takes the objects of $RUNNER_TEMP/TauCeti/.git away: here it finds a copy (hard links) under $C/old, the compiles keep theirs.
ok=1; RUNNER_TEMP=$C/old timeout -k 10 900 bash "$src/piece/setup.sh" "$C/clones" > "$C/setup.log" 2>&1 || ok=""
echo "checks: setup $([ -n "$ok" ] && echo done || echo FAILED) after $SECONDS s"
k=0
for x in $ITEMS; do
  k=$((k+1)); IFS=: read -r pr head <<< "$x"; o=$RUNNER_TEMP/out-$k/checks; mkdir -p "$o"; cp "$C/setup.log" "$o/setup.log"; rc=2; t=$SECONDS
  if [ -n "$ok" ]; then
    ( set -a; . "$C/clones/env"; set +a
      PR=$pr HEAD=$head SELF="" OUT=$o exec nice -n 10 timeout -k 10 600 python3 -I -X utf8 "$src/piece/look.py" ) > "$o/look.log" 2>&1
    rc=$?
  fi
  if [ ! -s "$o/report.txt" ]; then                    # a report in any case
    { echo "checks: ERROR - could not check: no report (exit $rc; no verdict). The last lines:"
      tail -n 12 "$o/look.log" 2> /dev/null || tail -n 12 "$o/setup.log"; echo "checks: exit 2, something could not be checked"; } | cut -c1-600 > "$o/report.txt"
    jq -n --arg head "$head" '{exit: 2, static: 2, head: $head}' > "$o/result.json"
  fi
  case "$rc" in 0|1|2) ;; *) rc=2 ;; esac
  echo "checks: piece $k, fork PR $pr: exit $rc, $((SECONDS - t)) s"
  echo "$rc" > "$C/rc-$k.tmp"; mv "$C/rc-$k.tmp" "$C/rc-$k"
done
