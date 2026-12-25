#!/bin/bash
# [SELF=<PR>] dupcheck.sh <full sha> [main sha]  - run in the tauceti clone (read-only use).
# Refuses a branch that repeats or stacks on an open project PR, the way the project's no-stack bot does.
# Against EVERY open PR: (0) main..sha contains its head commit = BLOCK; a commit by a foreign author = warning.
# Against OUR open PRs: (1) identical head, (2) their head is an ancestor, (3) their patch reverse-applies to
# our tree but not to main, (4) file overlap: trial merge; conflict = dependent (wait), clean = warning only.
# SELF=<PR>: the branch updates that open PR. Its live head may stand anywhere on the first-parent chain of <full sha>,
# <full sha> itself included (the push is a fast-forward); a head that is not on the chain = BLOCK. Other PRs: as above.
# Exit 0 = clean, 1 = BLOCK, 3 = warnings only, 2 = no verdict (something could not be checked).
# Environment: DUPCHECK_REPO (clone), DUPCHECK_UPSTREAM / DUPCHECK_FORK (remote names),
#   DUPCHECK_NO_FETCH=1 = no git fetch at all, not even a lazy one: main is [main sha] or <upstream>/main as the
#   caller fetched it, a missing object is exit 2. (The PR lists still come from the GitHub API.)
# The list of all open PR heads is cached for 10 minutes in ${TMPDIR:-/tmp}. The files each PR changes are kept per
#   (main, head) beside it, in dupcheck-files.<uid>/. Nothing else is written.
OWNER=${GITHUB_REPOSITORY_OWNER:?the account whose pull requests are ours}
OURS_RE="^$OWNER <|<([0-9]+\\+)?$OWNER@users\\.noreply\\.github\\.com>\$"
CACHE_MAX=600

die() { echo "dupcheck: $* (no verdict)"; exit 2; }
# retry <command..>: up to 4 tries (a TLS timeout is no reason to give up); output only of the good try. A used-up request limit of GitHub
# is waited out (at most 65 minutes) and is no try.
retry() {
  local i=1 out err t=$SECONDS; err=$(mktemp) || return 1
  while [ $i -le 4 ]; do
    if out=$("$@" 2> "$err"); then rm -f "$err"; printf '%s\n' "$out"; return 0; fi
    if grep -qiE 'rate limit|HTTP 429' "$err" && [ $((SECONDS - t)) -lt 3900 ]; then sleep 120; continue; fi
    cat "$err" >&2; sleep $((i * 3)); i=$((i + 1))
  done
  rm -f "$err"; return 1
}
# files_of <main> <head>: the files the PR changes; kept per (main, head), since both are fixed commits
files_of() {
  local d="${TMPDIR:-/tmp}/dupcheck-files.$(id -u)/$1" f; f="$d/$2"
  if [ -O "$f" ]; then cat "$f"; return; fi
  local t; mkdir -p "$d" && t=$(mktemp "$f.XXXXXX") || return 1
  git diff --name-only "$1...$2" > "$t" || { rm -f "$t"; return 1; }
  mv -f "$t" "$f"; cat "$f"
}
have() { GIT_NO_LAZY_FETCH=1 git cat-file -e "$1^{commit}" 2>/dev/null; }

# All open PRs as "number head author" lines, last line "end <count>"; written to $1 only when complete.
fetch_all() {
  local out=$1 c="" page more total=0 got i
  : > "$TMP/all"
  for ((i = 0; i < 200; i++)); do
    page=$(retry gh api graphql ${c:+-f c="$c"} -f query='query($c:String){repository(owner:"TauCetiProject",name:"TauCeti"){
      pullRequests(states:OPEN,first:100,after:$c){totalCount pageInfo{hasNextPage endCursor}
      nodes{number headRefOid author{login}}}}}' --jq '.data.repository.pullRequests
      | "\(.totalCount) \(.pageInfo.hasNextPage) \(.pageInfo.endCursor)",
        (.nodes[] | "\(.number) \(.headRefOid) \(.author.login // "ghost")")') || die "page $((i+1)) of the open PR list failed"
    read -r total more c <<< "$page"
    tail -n +2 <<< "$page" >> "$TMP/all"
    [ "$more" = false ] && break
    [ "$more" = true ] && [ -n "$c" ] || die "page $((i+1)) of the open PR list is unreadable"
  done
  [ "$more" = false ] || die "the open PR list does not end"
  sort -u -k1,1n "$TMP/all" > "$TMP/all.s"
  got=$(grep -cE '^[0-9]+ [0-9a-f]{40} [^ ]+$' "$TMP/all.s")
  [ "$got" = "$(wc -l < "$TMP/all.s")" ] || die "the open PR list has unreadable lines"
  [[ "$total" =~ ^[0-9]+$ ]] && [ "$got" -gt 0 ] && [ $((got - total)) -le 20 ] && [ $((total - got)) -le 20 ] \
    || die "open PR list incomplete: $got of $total"
  echo "end $got" >> "$TMP/all.s"
  cp "$TMP/all.s" "$out.$$" && mv -f "$out.$$" "$out" || die "cannot write $out"
}

# check_pr <number> <head> <branch>: our branch against one open PR of ours; uses the variables of main
check_pr() {
  local n=$1 h=$2 br=$3
  if [ -n "${SELF:-}" ] && [ "$n" = "$SELF" ]; then
    if grep -qxF "$h" "$tmp/chain"; then echo "note: #$n is SELF (its head is on the first-parent chain), skipped"; return; fi
    echo "BLOCK: SELF=#$n given, but its head $h is not on the first-parent chain of $sha (no fast-forward)"; block=1; return
  fi
  if [ "$h" = "$sha" ]; then echo "BLOCK: head is identical to open PR #$n ($br)"; block=1; return; fi
  # an ancestor of our branch that is not on main is one of the commits main..sha
  if grep -qxF "$h" "$tmp/commits"; then echo "BLOCK: open PR #$n head is an ancestor (stacked)"; block=1; return; fi
  local theirs
  if [ ! -O "${TMPDIR:-/tmp}/dupcheck-files.$(id -u)/$mainsha/$h" ] && ! have "$h"; then
    [ "$nofetch" = 1 ] && die "head $h of #$n is not in the clone"
    git fetch -q "$up" "pull/$n/head" 2>/dev/null && have "$h" || die "cannot fetch #$n"
  fi
  theirs=$(files_of "$mainsha" "$h") || die "cannot diff #$n against main"
  local common; common=$(comm -12 <(echo "$ours" | sort) <(echo "$theirs" | sort))
  [ -z "$common" ] && return
  # (3) reverse-apply of their patch on our tree (temp index, no checkout)
  local mb; mb=$(git merge-base "$mainsha" "$h") || die "no merge base of main and #$n"
  git diff "$mb" "$h" > "$tmp/p.$n" || die "cannot read the patch of #$n"
  GIT_INDEX_FILE="$tmp/idx.$n" git read-tree "$sha" || die "cannot read the tree of $sha"
  if GIT_INDEX_FILE="$tmp/idx.$n" LC_ALL=C git apply --cached --reverse --check "$tmp/p.$n" 2>"$tmp/apply.$n"; then
    echo "BLOCK: patch of open PR #$n ($br) is contained in this branch (stacked/duplicate)"; block=1; return
  fi
  # a file that could not be read is no evidence that the patch does not apply
  grep -qiE 'unable to read|cannot read|failed to read|lazy fetch|promisor|cannot checkout|bad object' "$tmp/apply.$n" \
    && die "a file needed to compare with #$n is not in the clone"
  git merge-tree --write-tree "$sha" "$h" >/dev/null 2>&1
  case $? in
    0) echo "WARN: shares file(s) with open PR #$n, merges cleanly: $(echo $common | cut -c1-120)"; warn=1;;
    1) echo "BLOCK: conflicts with open PR #$n in $(echo $common | cut -c1-120) -> wait for it"; block=1;;
    *) die "trial merge with #$n failed";;
  esac
}

main() {
  cd "${DUPCHECK_REPO:-.}" || exit 2
  local up=${DUPCHECK_UPSTREAM:-origin} fork=${DUPCHECK_FORK:-fork} nofetch=${DUPCHECK_NO_FETCH:-0}
  local sha=$1 mainsha
  [ -z "$sha" ] && { echo "usage: dupcheck.sh <full sha> [main sha]"; exit 2; }
  if [ "$nofetch" = 1 ]; then
    export GIT_NO_LAZY_FETCH=1
    have "$sha" || die "$sha is not in the clone"
    mainsha=${2:-$(git rev-parse -q --verify "refs/remotes/$up/main")}
    [ -n "$mainsha" ] && have "$mainsha" || die "main (${mainsha:-$up/main}) is not in the clone"
  else
    have "$sha" || git fetch -q "$fork" "$sha" || die "cannot fetch $sha"
    # a caller that has just fetched main names it: no second fetch, and no race for FETCH_HEAD between parallel runs
    if [[ "${2:-}" =~ ^[0-9a-f]{40}$ ]] && have "$2"; then mainsha=$2
    else for try in 1 2 3; do mainsha=$(git ls-remote "$up" refs/heads/main | cut -f1); [[ $mainsha =~ ^[0-9a-f]{40}$ ]] && git fetch -q --no-write-fetch-head "$up" "$mainsha" && break; mainsha=; sleep 3; done   # no FETCH_HEAD: parallel runs overwrite it
        [ -n "$mainsha" ] || die "cannot fetch main"; fi
  fi
  local block=0 warn=0 tmp; TMP=$(mktemp -d) || die "no temp directory"; tmp=$TMP
  trap 'rm -rf "$TMP"' EXIT
  local ours; ours=$(git diff --name-only "$mainsha...$sha") || die "cannot diff $sha against main"
  [ -z "$ours" ] && { echo "BLOCK: no diff against main (work is already on main?)"; exit 1; }
  retry gh pr list -R TauCetiProject/TauCeti --author "$OWNER" --state open -L 100 \
    --json number,headRefOid,headRefName --jq '.[] | "\(.number) \(.headRefOid) \(.headRefName)"' > "$tmp/prs" \
    && [ -s "$tmp/prs" ] || die "could not list our open PRs"
  # Bors squashes: a landed PR stands as "(#N)" at the end of a subject on main, and the project closes it only later;
  # until then it is still OPEN. Such a PR is not a rival; its work is part of main.
  cp "$tmp/prs" "$tmp/prs.all"
  git log -3000 --format=%s "$mainsha" | grep -oE '\(#[0-9]+\)$' | tr -dc '0-9\n' > "$tmp/landed" || die "cannot read the subjects on main"
  awk 'FILENAME==ARGV[1]{l[$1];next} !($1 in l)' "$tmp/landed" "$tmp/prs.all" > "$tmp/prs"
  awk 'FILENAME==ARGV[1]{l[$1];next} ($1 in l){printf "note: #%s has landed on main, skipped\n", $1}' "$tmp/landed" "$tmp/prs.all"

  # (0) any open PR's head inside main..sha. Our own PRs are left to the loop below, which has their live heads.
  local cache age n h br who; cache="${TMPDIR:-/tmp}/dupcheck-open-prs.$(id -u)"
  age=$(( $(date +%s) - $(stat -c %Y "$cache" 2>/dev/null || echo 0) ))
  if [ ! -O "$cache" ] || [ $age -lt 0 ] || [ $age -gt $CACHE_MAX ] \
     || [ "$(tail -n 1 "$cache")" != "end $(($(wc -l < "$cache") - 1))" ]; then fetch_all "$cache"; age=0; fi
  cp "$cache" "$tmp/open" || die "cannot read $cache"
  git rev-list "$mainsha..$sha" > "$tmp/commits" && [ -s "$tmp/commits" ] || die "cannot list the commits of $sha"
  awk 'FILENAME==ARGV[1]{c[$1];next} FILENAME==ARGV[2]{own[$1];next} ($2 in c)&&!($1 in own)' \
    "$tmp/commits" "$tmp/prs.all" "$tmp/open" > "$tmp/hits" || die "cannot compare the commits with the open PRs"
  git rev-list --first-parent "$sha" > "$tmp/chain" && [ -s "$tmp/chain" ] || die "cannot list the first parents of $sha"
  while read -r n h who; do
    if [ "$n" = "${SELF:-}" ] && grep -qxF "$h" "$tmp/chain"; then
      echo "note: #$n is SELF (its head is on the first-parent chain), skipped"; continue; fi
    echo "BLOCK: contains head of open PR #$n [$h; list ${age}s old]"; block=1
  done < "$tmp/hits"
  git log --no-merges --format='%h %an <%ae>' "$mainsha..$sha" > "$tmp/authors" || die "cannot read the commit authors"
  while read -r h who; do
    [[ "$who" =~ $OURS_RE ]] || { echo "WARN: commit $h is by somebody else"; warn=1; }
  done < "$tmp/authors"

  # every PR in its own subshell, 8 at a time; each leaves its lines and "<block> <warn>", a missing verdict is exit 2
  local k=0 f e
  while read -r n h br; do
    ( block=0 warn=0; check_pr "$n" "$h" "$br" > "$tmp/out.$n"; echo "$block $warn" > "$tmp/rc.$n" ) < /dev/null &
    k=$((k + 1)); [ $((k % 8)) = 0 ] && wait
  done < "$tmp/prs"
  wait
  while read -r n h br; do
    cat "$tmp/out.$n"
    read -r f e 2>/dev/null < "$tmp/rc.$n" && [[ "$f$e" =~ ^[01][01]$ ]] || die "no verdict on #$n"
    [ "$f" = 0 ] || block=1; [ "$e" = 0 ] || warn=1
  done < "$tmp/prs"
  [ $block = 1 ] && exit 1
  [ $warn = 1 ] && { echo "dupcheck: warnings only"; exit 3; }
  echo "dupcheck: clean ($(wc -l <<< "$ours") file(s), no open PR of ours touched, no head of $(($(wc -l < "$tmp/open") - 1)) open PRs contained)"; exit 0
}
main "$@"
