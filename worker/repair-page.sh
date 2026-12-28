#!/usr/bin/env bash
# repair-page.sh: places one prepared page and one short note for ONE repair, or nothing at all.
#
#   make  <pull request> <worker id> [<program> [<seconds>]]   before a repair round
#   check <worker id>                                          after it: was the note still in place? then remove note and page
#
# make runs worker/repair-page.py (60 seconds at most, empty environment) and writes the page to
# $RUNNER_TEMP/repair-page/<pull request>.md. Only if that page exists, is not empty, is for this pull request and for
# the head commit that the server names at this moment, the note (worker/repair-page-note.txt, with the path, the
# number and the commit filled in) is put where the agent of that worker reads its standing instructions:
# ~/.local/share/tauceti/state/<worker id>/home/.claude/CLAUDE.md, a plain file, which the official worker leaves as it
# finds it. In every other case there is no page and no note, one line says why, and the repair runs as always.
# Nothing is written into a checkout or a repository. This script always ends with 0: it can never fail a repair.
set -u
act=${1:-}; lib=/usr/local/lib; d="${RUNNER_TEMP:-/nonexistent}/repair-page"
api=https://git.taucetiproject.org/api/v1/repos/TauCetiProject/TauCeti
url=https://git.taucetiproject.org/TauCetiProject/TauCeti
say() { echo "tc-worker: $*"; }
cfg() { printf '%s' "$HOME/.local/share/tauceti/state/$1/home/.claude"; }
ours() { [ -f "$1/CLAUDE.md" ] && [ ! -L "$1/CLAUDE.md" ] && [ -f "$d/$2.note" ] && cmp -s "$1/CLAUDE.md" "$d/$2.note"; }
# The note of a worker is ours exactly when its copy "$d/<worker id>.note" exists: make writes both, and before it there was no
# CLAUDE.md in that folder (make refuses otherwise). So both go together, also when the round changed the note meanwhile.
clear() {
  local c p; c=$(cfg "$1"); if [ -f "$d/$1.note" ]; then rm -f "$c/CLAUDE.md"; fi
  p=$(head -c 8 "$d/$1.pr" 2>/dev/null | tr -cd '0-9'); if [ -n "$p" ]; then rm -f "$d/$p.md" "$d/$p.out"; fi
  rm -f "$d/$1.note" "$d/$1.pr"
}
case "$act" in
  make)
    pr=${2:-}; own=${3:-}; prog=${4:-$lib/tc-repair-page.py}; limit=${5:-60}
    printf '%s' "$pr" | grep -Eq '^[0-9]{1,7}$' && printf '%s' "$own" | grep -Eq '^worker[0-9]{1,3}$' && printf '%s' "$limit" | grep -Eq '^[0-9]{1,2}$' ||
      { say "no repair page (malformed call): this repair runs as always"; exit 0; }
    no() { rm -f "$d/$pr.md" "$d/$pr.md.part" "$d/$pr.out"; say "no repair page for fix$pr ($1): this repair runs as always"; exit 0; }
    mkdir -p "$d" 2>/dev/null || { say "no repair page for fix$pr (no folder for it): this repair runs as always"; exit 0; }
    clear "$own"; rm -f "$d/$pr.md"
    c=$(cfg "$own")
    [ ! -e "$c/CLAUDE.md" ] && [ ! -L "$c/CLAUDE.md" ] || no "that worker's folder already holds standing instructions"
    [ -r "$lib/tc-repair-page-note.txt" ] || [ -n "${TC_PAGE_NOTE:-}" ] || no "the note is missing"
    note=${TC_PAGE_NOTE:-$lib/tc-repair-page-note.txt}
    repo="$HOME/.local/share/tauceti/host-repositories/TauCeti-$(printf '%s' "$url" | sha256sum | cut -c1-12).git"
    env -i HOME="$HOME" PATH="$PATH" timeout --kill-after=5 "$limit" "${TC_PAGE_PYTHON:-python3}" -I "$prog" --pr "$pr" --repo "$repo" --out "$d/$pr.md" > "$d/$pr.out" 2>/dev/null; rc=$?
    line=$(tail -n 1 "$d/$pr.out" 2>/dev/null | tr -cd 'A-Za-z0-9 .,:=()_-' | cut -c1-200)
    case $rc in
      0) ;;
      124|137) no "the program did not finish within $limit seconds" ;;
      *) no "${line:-the program failed with $rc}" ;;
    esac
    [ -s "$d/$pr.md" ] || no "the page is empty"
    [ "$(wc -c < "$d/$pr.md")" -le 70000 ] || no "the page is too long"
    head=$(head -n 1 "$d/$pr.md" | sed -nE "s/^# Repair page: pull request $pr, head ([0-9a-f]{40})\$/\1/p")
    [ -n "$head" ] || no "the page is not for this pull request"
    now=$(curl -sf -m 15 "$api/pulls/$pr" 2>/dev/null | jq -r '.head.sha // empty' 2>/dev/null)
    [ -n "$now" ] || no "the head commit could not be confirmed"
    [ "$now" = "$head" ] || no "the page is for another head commit than the one to repair"
    case "$d" in *[\|\&\\]*) no "unusable folder name" ;; esac
    mkdir -p "$c" 2>/dev/null && sed -e "s|__PR__|$pr|g" -e "s|__PAGE__|$d/$pr.md|g" -e "s|__HEAD__|$head|g" "$note" > "$d/$own.note" && [ -s "$d/$own.note" ] &&
      cp "$d/$own.note" "$c/CLAUDE.md" && ours "$c" "$own" && printf '%s' "$pr" > "$d/$own.pr" || { rm -f "$c/CLAUDE.md" "$d/$own.note"; no "the note could not be placed"; }
    say "repair page for fix$pr: ${line#repair-page: ok }; note placed for $own"
    ;;
  check)
    own=${2:-}; printf '%s' "$own" | grep -Eq '^worker[0-9]{1,3}$' || exit 0
    if [ -f "$d/$own.note" ]; then
      if ours "$(cfg "$own")" "$own"; then say "repair page: the note for $own was in place until the end of the round"
      else say "repair page: the note for $own was changed or removed during the round (what is left of it is removed now)"; fi
    fi
    clear "$own"
    ;;
esac
exit 0
