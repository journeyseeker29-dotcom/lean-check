#!/bin/bash
# run.sh: stepfind on files of given commits of the project, one after the other in one clone (one job, one download of
# Mathlib's built files). Env: ITEMS (blank-separated <40-hex commit>:<path>[:<Mod,Mod>]), BUDGET (seconds for one file),
# (the word near0 in place of the modules: no nearby project modules; named modules: only those),
# RUNNER_TEMP, GITHUB_WORKSPACE, GITHUB_REPOSITORY_OWNER. Out: $RUNNER_TEMP/out/<n>.txt (what stepfind printed), <n>.log (every
# step), <n>.err, <n>.time and summary.tsv. An item that fails is a row with its reason; it never stops the next one.
set -u
T=${RUNNER_TEMP:?}/TauCeti; out=${RUNNER_TEMP:?}/out; SF=${GITHUB_WORKSPACE:?}/stepfind/StepFind.lean
up=https://github.com/TauCetiProject/TauCeti; fork=https://github.com/${GITHUB_REPOSITORY_OWNER:?}/TauCeti
mkdir -p "$out"; cd "$T" || { echo "stepfind-run: the clone is not there"; exit 1; }
printf 'n\tcommit\tfile\talso\tsetup_s\trun_s\tmaxrss_mb\trc\tnote\n' > "$out/summary.tsv"
row() { printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$@" >> "$out/summary.tsv"; }
pins() { git rev-parse "HEAD:lake-manifest.json" "HEAD:lean-toolchain" 2>/dev/null | tr '\n' ' '; }
k=0; last=""; lastok=""
for item in ${ITEMS:?}; do
  k=$((k+1)); IFS=: read -r sha path also <<< "$item"
  echo "::group::item $k: ${sha:0:10} $path ${also:+(also $also)}"
  if [ "$sha" != "$last" ]; then
    last=$sha; lastok=""
    pkill -KILL -x lean 2>/dev/null; pkill -KILL -x lake 2>/dev/null
    if ! { timeout 180 git fetch -q "$up" "$sha" || timeout 180 git fetch -q "$fork" "$sha"; }; then
      echo "stepfind-run: item $k: the commit could not be fetched"
    elif ! { git checkout -q -f --detach "$sha" && git clean -q -f -d -x -e /.lake; }; then
      echo "stepfind-run: item $k: the commit could not be checked out"
    else
      if [ "$(pins)" != "$(cat "$RUNNER_TEMP/pins.txt" 2>/dev/null)" ]; then
        echo "stepfind-run: other pins than the tree before: Mathlib's built files are fetched for this commit"
        echo unknown > "$RUNNER_TEMP/pins.txt"
        if timeout 900 lake exe cache get > "$RUNNER_TEMP/mathlib-cache-$k.log" 2>&1; then pins > "$RUNNER_TEMP/pins.txt"
        else tail -n 5 "$RUNNER_TEMP/mathlib-cache-$k.log" | cut -c1-400; fi
      fi
      if [ "$(pins)" = "$(cat "$RUNNER_TEMP/pins.txt" 2>/dev/null)" ]; then
        for pause in 5 60 0; do
          if timeout 300 lake cache get --service tauceti-public --repo TauCetiProject/TauCeti --mappings-only --max-revs=100 > "$RUNNER_TEMP/map-$k.log" 2>&1; then lastok=1; break; fi
          sleep "$pause"
        done
        [ -n "$lastok" ] || { tail -n 5 "$RUNNER_TEMP/map-$k.log" | cut -c1-400; echo "stepfind-run: item $k: the published cache map could not be fetched"; }
      fi
    fi
  fi
  if [ -z "$lastok" ]; then row "$k" "${sha:0:10}" "$path" "$also" 0 0 0 - "commit not set up"; echo "::endgroup::"; continue; fi
  if [ ! -f "$path" ]; then echo "stepfind-run: item $k: no such file"; row "$k" "${sha:0:10}" "$path" "$also" 0 0 0 - "no such file"; echo "::endgroup::"; continue; fi
  t0=$(date +%s)
  timeout -k 20 1200 lake setup-file "$path" > /dev/null 2> "$out/$k.setup.err"; src=$?
  t1=$(date +%s)
  if [ "$src" != 0 ]; then
    tail -n 8 "$out/$k.setup.err" | cut -c1-400
    row "$k" "${sha:0:10}" "$path" "$also" $((t1-t0)) 0 0 "$src" "imports not built"; echo "::endgroup::"; continue
  fi
  args=(--budget "${BUDGET:-60}" --log "$out/$k.log"); if [ "$also" = near0 ]; then args+=(--near 0); elif [ -n "$also" ]; then args+=(--also "$also" --near 0); fi
  /usr/bin/time -v -o "$out/$k.time" nice -n 10 timeout -k 20 900 lake env lean --run "$SF" "$path" "${args[@]}" > "$out/$k.txt" 2> "$out/$k.err"; rc=$?
  t2=$(date +%s)
  rss=$(awk '/Maximum resident set size/{print int($NF/1024)}' "$out/$k.time" 2>/dev/null)
  cut -c1-700 "$out/$k.txt"
  [ "$rc" = 0 ] || tail -n 12 "$out/$k.err" | cut -c1-500
  echo "stepfind-run: item $k: exit $rc, imports $((t1-t0)) s, stepfind $((t2-t1)) s, peak ${rss:-?} MB"
  row "$k" "${sha:0:10}" "$path" "$also" $((t1-t0)) $((t2-t1)) "${rss:-0}" "$rc" ""
  echo "::endgroup::"
done
echo "stepfind-run: summary"; cat "$out/summary.tsv"
exit 0
