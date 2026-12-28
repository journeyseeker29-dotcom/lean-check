#!/usr/bin/env bash
# keepfix.sh: kept repairs (see the header of .github/workflows/tc-worker.yml).
#
#   begin <area fix<N>> <worker id> <forge>   before a repair round
#   tick                                      every 10 minutes: one copy of the work of every repair lane of this machine
#   end   <worker id>                         after the round: a last copy unless the round has pushed; the note is removed
#
# begin reads the head commit of the pull request and writes down what this lane repairs. Then it looks for stored work of
# an earlier repair of the same pull request (saved/fix-<forge>-<N>.tar.gz, branch live of the private report repository).
# Only if that archive is sound, was written against exactly that head commit, is younger than 24 hours and comes from
# another run (worker/keepfix.py take), its files are unpacked to $RUNNER_TEMP/repair-kept/<N>, outside every checkout,
# and one short note (worker/keepfix-note.txt, with the path, the number and the commit filled in) is put where the agent of
# that worker reads its standing instructions, in the way of the repair-page trial (worker/repair-page.sh on its branch):
# ~/.local/share/tauceti/state/<worker id>/home/.claude/CLAUDE.md, a plain file, which the official worker leaves as it
# finds it. If the note of that trial lies there, ours goes below it, into the file and into the trial's own copy of it,
# so that the trial's check after the round finds its note as placed and removes both. In every other case nothing is
# unpacked and nothing is placed, and the repair runs as always. Only status lines are printed, never a file name.
# Nothing is written into a checkout or a repository of the project. This script always ends with 0: it can never fail a repair.
set -u
act=${1:-}; lib=/usr/local/lib; d="${RUNNER_TEMP:-/nonexistent}/repair-kept"
rep=repos/journeyseeker29-dotcom/tc-run-reports/contents/saved
api=https://git.taucetiproject.org/api/v1/repos/TauCetiProject/TauCeti
say() { echo "tc-worker: $*"; }
py() { env -i HOME="$HOME" PATH="$PATH" timeout --kill-after=5 "$1" nice -n 19 python3 -I "$lib/tc-keepfix.py" "${@:2}"; }
cfg() { printf '%s' "$HOME/.local/share/tauceti/state/$1/home/.claude"; }
isid() { printf '%s' "$1" | grep -Eq '^worker[0-9]{1,3}$'; }
headnow() {  # <pull request> <forge>: the head commit of the pull request at this moment, or nothing
  if [ "$2" = project ]; then curl -sf -m 15 "$api/pulls/$1" 2>/dev/null | jq -r '.head.sha // empty' 2>/dev/null
  else timeout 20 gh api "repos/TauCetiProject/TauCeti/pulls/$1" --jq '.head.sha // empty' 2>/dev/null; fi | grep -Ex '[0-9a-f]{40}' | head -n 1
}
lane() {  # <worker id>: sets pr, forge, head from what begin wrote down; fails if there is nothing sound
  pr=; forge=; head=; [ -f "$d/$1.lane" ] && read -r pr forge head _ < "$d/$1.lane" || true
  printf '%s %s %s' "$pr" "$forge" "$head" | grep -Eq '^[0-9]{1,7} (github|project) [0-9a-f]{40}$'
}
clear() {  # <worker id>: the note, the unpacked files and what begin wrote down
  local pr forge head
  # a note of ours alone; one that also carries the note of the repair-page trial is removed by that trial's own check
  if [ "$(cat "$d/$1.placed" 2>/dev/null)" = own ]; then rm -f "$(cfg "$1")/CLAUDE.md"; fi
  if lane "$1"; then rm -rf "$d/$pr"; fi
  rm -rf "$d/$1.lane" "$d/$1.placed" "$d/$1.note" "$d/$1.both" "$d/$1.in"
}
save() {  # <worker id>: one copy of that lane's work, now, if it has changed since the stored copy
  local own=$1 pr forge head t u sha e i rc
  lane "$own" || return 0
  # after GitHub has refused a copy (too many writes), none is tried for 30 minutes: the status files and the list of waiting repairs need the room
  [ "$(date +%s)" -ge "$(cat "$d/off" 2>/dev/null || echo 0)" ] || return 0
  t="$d/$own.out"; u="$rep/fix-$forge-$pr.tar.gz"
  [ "$(cat "$t/for" 2>/dev/null)" = "$pr $forge $head" ] || { rm -rf "$t"; mkdir -p "$t" && echo "$pr $forge $head" > "$t/for" || return 0; }
  py 150 pack "$own" "$t" "${GITHUB_RUN_ID:-0}" "$pr" "$forge" "$head" >/dev/null 2>&1; rc=$?
  [ $rc != 4 ] || say "the files of fix$pr are too many or too large (2 MB packed) and are not stored"
  [ $rc = 0 ] || return 0
  sha=$(cat "$t/sha" 2>/dev/null); [ -n "$sha" ] || sha=$(timeout 30 gh api "$u?ref=live" --jq .sha 2>/dev/null) || sha=
  for i in 1 2 3; do
    jq -n --rawfile c "$t/new.b64" --arg s "$sha" '{branch: "live", message: "saved repair", content: $c} + (if $s == "" then {} else {sha: $s} end)' > "$t/body.json" 2>/dev/null
    if e=$(timeout 60 gh api -X PUT "$u" --input "$t/body.json" --jq .content.sha 2>&1); then
      echo "$e" > "$t/sha"; mv "$t/new.sum" "$t/sum"; say "work of fix$pr stored ($(cat "$t/new.txt"))"; return 0
    fi
    case "$e" in *"HTTP 403"*|*"HTTP 429"*)
      echo $(( $(date +%s) + 1800 )) > "$d/off"; say "GitHub takes no copy of kept work at the moment; this machine tries none for 30 minutes"; return 0 ;; esac
    sleep $((i * 7 + RANDOM % 6)); sha=$(timeout 30 gh api "$u?ref=live" --jq .sha 2>/dev/null) || sha=
  done
  say "the work of fix$pr could not be stored; the next copy tries again"
}
locked() { ( flock -w 120 9 || exit 0; save "$1" ) 9>>"$d/lock"; }      # of two copies at the same time the second waits for the first
case "$act" in
  begin)
    area=${2:-}; own=${3:-}; forge=github; [ "${4:-}" != project ] || forge=project
    printf '%s' "$area" | grep -Eq '^fix[0-9]{1,7}$' && isid "$own" && mkdir -p "$d" 2>/dev/null || exit 0
    pr=${area#fix}; clear "$own"
    head=$(headnow "$pr" "$forge")
    [ -n "$head" ] || { say "the work of $area is not kept in this round (the head commit of the pull request could not be read)"; exit 0; }
    printf '%s %s %s %s\n' "$pr" "$forge" "$head" "$(date +%s)" > "$d/$own.lane" || exit 0
    # stored work of an earlier repair: no archive, or one that is not for this head, is passed over without a word
    no() { rm -rf "$d/$pr" "$d/$own.in" "$d/$own.note" "$d/$own.both" "$d/$own.placed"; [ -z "${1:-}" ] || say "stored work of an earlier repair of $area is not handed over ($1): this repair runs as always"; exit 0; }
    t="$d/$own.in"; rm -rf "$t" "$d/$pr"; mkdir -p "$t" || exit 0
    timeout 60 gh api -H "Accept: application/vnd.github.raw" "$rep/fix-$forge-$pr.tar.gz?ref=live" > "$t/a.tar.gz" 2>/dev/null && [ -s "$t/a.tar.gz" ] || no
    got=$(py 60 take "$t/a.tar.gz" "$d/$pr" "$pr" "$forge" "$head" "${GITHUB_RUN_ID:-0}" 2>/dev/null) || no
    printf '%s' "$got" | grep -Eq '^[0-9]{1,4} [0-9]{1,6} [0-9]{1,5}$' || no
    set -- $got; c=$(cfg "$own"); pn="$RUNNER_TEMP/repair-page/$own.note"
    case "$d" in *[\|\&\\]*) no "unusable folder name" ;; esac
    sed -e "s|__PR__|$pr|g" -e "s|__FILES__|$d/$pr|g" -e "s|__HEAD__|$head|g" -e "s|__COUNT__|$1|g" -e "s|__AGE__|$3|g" "$lib/tc-keepfix-note.txt" > "$d/$own.note" 2>/dev/null && [ -s "$d/$own.note" ] || no "the note is missing"
    if [ -f "$pn" ] && [ -f "$c/CLAUDE.md" ] && [ ! -L "$c/CLAUDE.md" ] && cmp -s "$c/CLAUDE.md" "$pn"; then
      { cat "$pn"; echo; cat "$d/$own.note"; } > "$d/$own.both" && echo page > "$d/$own.placed" && cp "$d/$own.both" "$c/CLAUDE.md" && cp "$d/$own.both" "$pn" && cmp -s "$c/CLAUDE.md" "$pn" ||
        no "the note could not be placed"
    elif [ ! -e "$c/CLAUDE.md" ] && [ ! -L "$c/CLAUDE.md" ]; then
      mkdir -p "$c" 2>/dev/null && echo own > "$d/$own.placed" && cp "$d/$own.note" "$c/CLAUDE.md" && cmp -s "$c/CLAUDE.md" "$d/$own.note" || { rm -f "$c/CLAUDE.md"; no "the note could not be placed"; }
    else no "that worker's folder already holds standing instructions"; fi
    rm -rf "$t"
    say "stored work of an earlier repair of $area handed to $own: $1 files, $2 kB, copied $3 minutes ago, unchecked"
    ;;
  tick)
    for f in "$d"/*.lane; do
      [ -f "$f" ] || continue
      own=${f##*/}; own=${own%.lane}; isid "$own" || continue
      locked "$own"
    done
    ;;
  end)
    own=${2:-}; isid "$own" || exit 0
    # the round is over: a note of ours goes at once, before the last copy, so that nothing that happens to the copy can leave it behind
    if [ "$(cat "$d/$own.placed" 2>/dev/null)" = own ]; then rm -f "$(cfg "$own")/CLAUDE.md" "$d/$own.placed"; fi
    if lane "$own"; then
      # a round that has pushed has moved the head of the pull request: its work is there and needs no last copy
      now=$(headnow "$pr" "$forge")
      [ -n "$now" ] && [ "$now" != "$head" ] || locked "$own"
    fi
    clear "$own"
    ;;
esac
exit 0
