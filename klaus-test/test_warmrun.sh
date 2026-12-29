#!/usr/bin/env bash
# TEST BRANCH ONLY. Kept build outputs from one machine to the next, with the programs exactly as the workflow installs
# them (worker/warm.sh, worker/warm.py; the workflow's own steps store the pack). The same test is started twice:
#   first run   nothing is kept yet. A lane's store is set up as in tc-worker (the copy), one module of public TauCeti
#               main gets a new public theorem, the first 40 modules that this touches are built, "warm.sh end" packs.
#   second run  (another machine, another run) "warm.sh begin" finds the pack of the first run and puts it into the
#               fresh store; the same edit; the first 60 such modules are built. PASS = none of the first 40 is
#               compiled again and the build ends with 0.
# For the test only: a pack is made from 20 compiled modules on (production: 200), the pack may come from a run of
# try.yml (production: tc-worker.yml only), and the pull request of the label is an old merged one (number 3).
# No AI, no secret; the job's own token reads the list of artifacts.
set -u
export LC_ALL=C
D="$HOME/.local/share/tauceti"; C="$D/lake-copy"; own=worker81; store="$D/state/$own/home/.cache/lake"; W="$D/w"; L="$D/bb-logs"
T="$GITHUB_WORKSPACE/klaus-test/bigbuild_tool.py"; wm=/usr/local/lib/tc-warm.sh; PR=3
MOD=TauCeti.Algebra.AlgebraicGroup.Centralizer.Basic
say() { echo "warmtest: $*"; }
mkdir -p "$L" "$W" "$RUNNER_TEMP/repair-kept"
[ -e "$wm.ok" ] || { say "FAIL the programs are not installed"; exit 1; }
sudo sed -i 's/^MIN = 200 /MIN = 20 /' /usr/local/lib/tc-warm.py && grep -q '^MIN = 20 ' /usr/local/lib/tc-warm.py || { say "FAIL the test's lower limit could not be set"; exit 1; }
bash "$GITHUB_WORKSPACE/worker/lake-copy.sh" check "$C" || { say "FAIL no copy of the build files"; exit 1; }
rev=$(head -c 40 "$C/REVISION")
git init -q "$W/TauCeti" && cd "$W/TauCeti" && git remote add origin https://github.com/TauCetiProject/TauCeti &&
  timeout 600 git fetch -q --depth 1 origin "$rev" && git checkout -q FETCH_HEAD || { say "FAIL no checkout of $rev"; exit 1; }
say "checkout of TauCeti $(git rev-parse --short=12 HEAD)"
s=$SECONDS
timeout 1500 lake exe cache get > "$L/mathlib.log" 2>&1 || { say "FAIL Mathlib's files"; tail -5 "$L/mathlib.log" | cut -c1-300; exit 1; }
say "toolchain and Mathlib's files after $((SECONDS - s)) s"
printf '[[cache.service]]\nname = "tauceti-public"\nkind = "s3"\nartifactEndpoint = "https://cache.taucetiproject.org/artifacts"\nrevisionEndpoint = "https://cache.taucetiproject.org/revisions"\n' > "$W/lake.toml"
export LAKE_CONFIG="$W/lake.toml" LAKE_CACHE_DIR="$store" LAKE_ARTIFACT_CACHE=1 LAKE_RESTORE_ARTIFACTS=1
mkdir -p "$(dirname "$store")"
bash "$GITHUB_WORKSPACE/worker/lake-copy.sh" seed "$C" "$store" || { say "FAIL the store could not start with the copy"; exit 1; }
s=$SECONDS
timeout --kill-after=30 1200 lake cache get --service tauceti-public --repo TauCetiProject/TauCeti --max-revs=100 --max-transfers=16 > "$L/get.log" 2>&1; rc=$?
say "lake cache get: exit $rc after $((SECONDS - s)) s, $(grep -c 'downloaded artifact' "$L/get.log") build files downloaded, $(grep -cE 'status code: 403|error 403' "$L/get.log") refusals"
[ $rc = 0 ] || { tail -8 "$L/get.log" | cut -c1-300; say "FAIL lake cache get"; exit 1; }

# what "keepfix.sh begin" writes down for a lane: pull request, forge, head commit, time
head=$(timeout 30 gh api "repos/TauCetiProject/TauCeti/pulls/$PR" --jq '.head.sha // empty' | grep -Ex '[0-9a-f]{40}' | head -n 1)
[ -n "$head" ] || { say "FAIL the head commit of the label's pull request could not be read"; exit 1; }
printf '%s github %s %s\n' "$PR" "$head" "$(date +%s)" > "$RUNNER_TEMP/repair-kept/$own.lane"
# as in production first: a pack that a run of try.yml stored must be refused, and the store stays as it is
bash "$wm" begin "$own" | tee "$L/begin0.txt"
if grep -q 'are in the store of' "$L/begin0.txt"; then say "FAIL a pack of a run of another workflow was taken"; exit 1; fi
say "production setting: $(grep -c 'not one of this workflow' "$L/begin0.txt") pack(s) of a run of another workflow refused"
s=$SECONDS
TC_WARM_WORKFLOW=.github/workflows/try.yml bash "$wm" begin "$own" | tee "$L/begin.txt"
say "warm.sh begin took $((SECONDS - s)) s"
n=40; took=no; if grep -q 'are in the store of' "$L/begin.txt"; then n=60; took=yes; fi
say "pack of an earlier run taken: $took; this run builds the first $n modules"

f=$(printf '%s' "$MOD" | tr . /).lean
[ -f "$f" ] || { say "FAIL the module to edit is not there"; exit 1; }
printf '\n/-- A probe of a build test; never merged. -/\npublic theorem bigbuildProbe20261229 : True := trivial\n' >> "$f"
python3 -I "$T" targets "$W/TauCeti" "$MOD" 60 > "$L/t60" && [ "$(wc -l < "$L/t60")" = 60 ] || { say "FAIL no list of modules"; exit 1; }
head -n 40 "$L/t60" | sort > "$L/t40"
cpu() { awk '/^cpu /{print $2+$3+$4}' /proc/stat; }
s=$SECONDS; c=$(cpu)
timeout -s INT -k 30 1500 lake build $(head -n "$n" "$L/t60") 2>&1 | python3 -I "$T" stamp > "$L/wb.log"; rc=${PIPESTATUS[0]}
say "lake build of $n modules ended with $rc after $((SECONDS - s)) s, $(( ($(cpu) - c) / 100 )) CPU-s of the whole machine"
python3 -I "$T" summary "$L/wb.log" "$L/wb.built" | sed 's/^bigbuild:/warmtest:/'
say "compiled in this run: $(grep -c . "$L/wb.built") modules; of the first 40: $(sort "$L/wb.built" | comm -12 - "$L/t40" | wc -l)"
sort "$L/wb.built" | tr '\n' ' ' | fold -w 900 | sed 's/^/warmtest:   | /'; echo

s=$SECONDS
bash "$wm" end "$own" | tee "$L/end.txt"
say "warm.sh end took $((SECONDS - s)) s"
ok=1
[ "$rc" = 0 ] || { say "FAIL the build did not end with 0"; grep -a -m5 -E 'error|✖' "$L/wb.log" | cut -c1-300; ok=0; }
grep -q 'packed for a later repair' "$L/end.txt" || { say "FAIL no pack was made"; ok=0; }
if [ $took = yes ]; then
  [ "$(sort "$L/wb.built" | comm -12 - "$L/t40" | wc -l)" = 0 ] || { say "FAIL modules of the first run were compiled again"; ok=0; }
  [ "$(grep -c . "$L/wb.built")" -ge 1 ] || { say "FAIL nothing new was compiled, so the test shows nothing"; ok=0; }
fi
[ $ok = 1 ] && say "PASS ($( [ $took = yes ] && echo 'second run: the kept modules were used, only new ones were compiled' || echo 'first run: built and packed' ))" || exit 1
