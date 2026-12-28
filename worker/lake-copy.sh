#!/usr/bin/env bash
# One copy of the project's build files (the TauCeti Lake cache) for all worker machines.
#
# Why: each official worker begins with `lake cache get --service tauceti-public --repo TauCetiProject/TauCeti`, one request to
# the project's file server for every build file its own store lacks: tens of thousands for an empty store, twice on a machine
# with two workers. A store that already holds the files of a recent main commit is asked only for what is new since then.
#
# What a copy is: the archives (artifacts/<hash>.ltar) and the revision map (revisions/TauCeti/<commit>.jsonl) that one
# official `lake cache get` on TauCeti main has just downloaded and checked on a machine of this repository, with a list of
# their sha256 sums. Nothing else goes in: no file an agent could have written, no file of another package, no login.
# What it is not: a way around the file server's protection. Requests that are still needed go out exactly as before.
#
# Every command fails open for the caller: a command that ends with another code than 0 has left the store as Lake itself
# would have it, and the worker then downloads as it always did.
#
#   check <copy>                      is the restored copy complete and unchanged (file set and sha256 sums)?
#   seed <copy> <store>               a worker's own, still empty store starts with the copy's files
#   adopt <copy> <store>              the same by moving the files (the maker: one writing less on a plain disk)
#   share <data folder>               on a machine with several workers, while no agent has begun on it: each store takes
#                                     the archives another worker's own fetch has finished. 1 = an agent has begun, no more
#   fetch <store> <work folder>       the official fetch on TauCeti main into <store>; prints what it still downloaded.
#                                     3 = the project has published nothing for main's last hundred commits yet
#   pack <store> <work folder> <copy> a new copy from a store that `fetch` has just completed
#   delta <work folder> <n> [<n>..]   how many archives a copy that is n landings of main old lacks (maps only)
#   stat <data folder>                one line per worker: what its own fetches downloaded, and refusals
set -u
export LC_ALL=C
SERVICE=tauceti-public
REPO=TauCetiProject/TauCeti
ENDPOINT=https://cache.taucetiproject.org
SOURCE=https://github.com/TauCetiProject/TauCeti

say() { echo "lake-copy: $*"; }

archives() {  # <folder>: the finished archives in it. A download in flight has another name (.tmp, .part.tmp).
  [ -d "$1" ] || return 0
  find "$1" -maxdepth 1 -type f -name '*.ltar' -printf '%f\n' | grep -E '^[0-9a-f]{16}\.ltar$' | sort
}

named() {  # <revision map>: the archives it names
  grep -oE '"[0-9a-f]{16}\.ltar"' "$1" | tr -d '"' | sort -u
}

check() {  # <copy>
  local c=$1 t rev n
  [ -f "$c/MANIFEST" ] && [ -f "$c/REVISION" ] || { say "no copy"; return 1; }
  t=$(mktemp -d) || return 1
  rev=$(head -c 40 "$c/REVISION")
  if ! [[ $rev =~ ^[0-9a-f]{40}$ ]]; then say "the copy names no commit"; rm -rf "$t"; return 1; fi
  # plain files and folders only, and only the names a copy has
  if [ -n "$(find "$c" ! -type f ! -type d -print -quit)" ] ||
     [ -n "$(find "$c" -mindepth 1 -maxdepth 1 ! -name MANIFEST ! -name REVISION ! -name INFO ! -name artifacts ! -name revisions -print -quit)" ]; then
    say "the copy holds something that is not part of a copy"; rm -rf "$t"; return 1
  fi
  (cd "$c" && find artifacts revisions -type f 2>/dev/null | sort) > "$t/have"
  sed -E 's/^[0-9a-f]{64} [ *]//' "$c/MANIFEST" | sort > "$t/want"
  n=$(grep -c '^artifacts/' "$t/have")
  if ! cmp -s "$t/have" "$t/want" || [ "$n" -lt 1 ] || [ ! -f "$c/revisions/TauCeti/$rev.jsonl" ] ||
     grep -Evq '^(artifacts/[0-9a-f]{16}\.ltar|revisions/TauCeti/[0-9a-f]{40}\.jsonl)$' "$t/have"; then
    say "the copy's files are not the files of its list"; rm -rf "$t"; return 1
  fi
  rm -rf "$t"
  if ! (cd "$c" && timeout 180 sha256sum --quiet --strict -c MANIFEST >/dev/null 2>&1); then
    say "the copy's files do not have the sums of its list"; return 1
  fi
  say "copy of commit ${rev:0:12} is complete and unchanged: $n archives, $(du -sm "$c" | cut -f1) MB, made $(cut -d' ' -f1 "$c/INFO" 2>/dev/null)"
}

seed() {  # <copy> <store> [move]
  local c=$1 l=$2 how=${3:-} t rev need free s=$SECONDS
  [ -f "$c/REVISION" ] && [ -d "$c/artifacts" ] || return 1
  rev=$(head -c 40 "$c/REVISION")
  # only a store that has no archives yet: nothing a worker or Lake has put there is ever touched
  if [ -e "$l/artifacts" ]; then say "$l has files already and stays as it is"; return 0; fi
  mkdir -p "$l" || return 1
  rm -rf "$l"/.copy-* 2>/dev/null
  t="$l/.copy-$$"; mkdir "$t" || return 1
  if [ "$how" = move ]; then
    mv "$c/artifacts" "$t/artifacts" && cp "$c/revisions/TauCeti/$rev.jsonl" "$t/map" || { rm -rf "$t"; return 1; }
  else
    # without copy-on-write the files are written a second time: only with room to spare
    case "$(stat -f -c %T "$l" 2>/dev/null)" in
      btrfs|xfs) ;;
      *) need=$(du -sk "$c/artifacts" | cut -f1); free=$(df --output=avail -k "$l" | tail -1 | tr -d ' ')
         [ "$free" -gt $((need + 40000000)) ] || { say "no room for a second writing of the copy on this disk"; rm -rf "$t"; return 1; } ;;
    esac
    # the worker's own files, with the time of this minute, as if Lake had just downloaded them
    timeout --kill-after=10 300 cp -r --reflink=auto "$c/artifacts" "$t/artifacts" && cp "$c/revisions/TauCeti/$rev.jsonl" "$t/map" ||
      { rm -rf "$t"; say "the copy could not be put into $l; the worker downloads as before"; return 1; }
  fi
  # all or nothing: the folder gets its name only when every file is in it
  if mv -T "$t/artifacts" "$l/artifacts"; then
    mkdir -p "$l/revisions/TauCeti" && mv -n "$t/map" "$l/revisions/TauCeti/$rev.jsonl"
    rm -rf "$t"
    say "$l starts with the copy of commit ${rev:0:12}: $(archives "$l/artifacts" | wc -l) archives ($((SECONDS - s)) s)"
    return 0
  fi
  rm -rf "$t"; say "the copy could not be put into $l; the worker downloads as before"; return 1
}

began() {  # <data folder>: has an agent begun on this machine? From then on a store may hold files that Lake did not download.
  [ -n "$(find "$1/logs" -name 'agent-*.log' -print -quit 2>/dev/null)" ]
}

share() {  # <data folder>
  local d=$1 a b f n=0 all=() st
  ! began "$d" || return 1
  for a in "$d"/state/*/home/.cache/lake; do [ ! -d "$a/artifacts" ] || all+=("$a"); done
  [ ${#all[@]} -gt 1 ] || return 0
  for b in "${all[@]}"; do
    st="$b/.share-$$"; rm -rf "$st"; mkdir "$st" || continue
    for a in "${all[@]}"; do
      [ "$a" != "$b" ] || continue
      # finished archives only (a download in flight has another name), each under a private name first
      comm -23 <(archives "$a/artifacts") <(archives "$b/artifacts") | (cd "$a/artifacts" && xargs -r cp --reflink=auto -t "$st" 2>/dev/null)
    done
    # They were read before this moment. If no agent has begun by now, Lake alone wrote them: they get their real
    # names, without ever replacing a file.
    if ! began "$d"; then
      for f in "$st"/*.ltar; do [ -f "$f" ] && ln "$f" "$b/artifacts/${f##*/}" 2>/dev/null && n=$((n + 1)); done
    fi
    rm -rf "$st"
  done
  [ "$n" = 0 ] || say "$n archives passed between the workers of this machine"
  return 0
}

checkout() {  # <work folder>: TauCeti main with the history Lake walks back through, and Lake's service definition
  local w=$1
  mkdir -p "$w" || return 1
  if [ ! -d "$w/TauCeti/.git" ]; then
    rm -rf "$w/TauCeti"
    timeout 900 git clone --quiet --depth 400 --single-branch --branch main "$SOURCE" "$w/TauCeti" || { say "no checkout of TauCeti main"; return 1; }
    # the toolchain and the packages Lake needs to read the workspace, now and not inside the fetch that is timed
    (cd "$w/TauCeti" && timeout 1200 lake env true > "$w/prepare.log" 2>&1) || { say "the workspace does not load yet:"; tail -n 5 "$w/prepare.log" | cut -c1-300; }
  fi
  # the service as the project defines it for Lake (TauCetiWorker docs/verification.md)
  printf '[[cache.service]]\nname = "%s"\nkind = "s3"\nartifactEndpoint = "%s/artifacts"\nrevisionEndpoint = "%s/revisions"\n' "$SERVICE" "$ENDPOINT" "$ENDPOINT" > "$w/lake.toml"
}

lake_get() {  # <work folder> <store> <log> [more arguments]: the worker's own command
  local w=$1 l=$2 log=$3; shift 3
  (cd "$w/TauCeti" && LAKE_CONFIG="$w/lake.toml" LAKE_CACHE_DIR="$l" LAKE_ARTIFACT_CACHE=1 LAKE_RESTORE_ARTIFACTS=1 \
    timeout --kill-after=30 1500 lake cache get --service "$SERVICE" --repo "$REPO" "$@" >> "$log" 2>&1)
}

revision() {  # <work folder> <store>: the commit whose map Lake used, the first on its walk back from HEAD that the store has
  local r
  for r in $(git -C "$1/TauCeti" rev-list -n 100 HEAD); do
    [ ! -f "$2/revisions/TauCeti/$r.jsonl" ] || { echo "$r"; return 0; }
  done
  return 1
}

fetch() {  # <store> <work folder>
  local l=$1 w=$2 log rc try s=$SECONDS before after rev
  checkout "$w" || return 1
  log="$w/fetch-$(date -u +%H%M%S).log"; : > "$log"
  before=$(archives "$l/artifacts" | wc -l); touch "$w/begin"
  say "checkout of main at $(git -C "$w/TauCeti" rev-parse --short=12 HEAD), toolchain and packages after $((SECONDS - s)) s; the store holds $before archives"
  s=$SECONDS
  for try in 1 2; do   # as the worker: one more attempt, which keeps what the first has downloaded
    echo "attempt $try" >> "$log"
    lake_get "$w" "$l" "$log" --max-revs=100; rc=$?
    [ $rc != 0 ] || break
    # nothing published for the last hundred commits (a landing whose files the project is still building): no second look
    if grep -Eiq 'outputs not found|no outputs' "$log" && ! grep -Eq 'status code: 403|error 403' "$log"; then
      say "the project has published no build files for main's last hundred commits yet"; tail -n 3 "$log" | cut -c1-300; return 3
    fi
  done
  after=$(archives "$l/artifacts" | wc -l)
  say "lake cache get ended with $rc after $((SECONDS - s)) s and $try attempt(s): $((after - before)) archives downloaded," \
      "$(find "$l/artifacts" -maxdepth 1 -type f -name '*.ltar' -newer "$w/begin" -printf '%s\n' 2>/dev/null | awk '{s+=$1} END {printf "%.0f", s/1048576}') MB;" \
      "the store now holds $after archives, $(du -sm "$l/artifacts" 2>/dev/null | cut -f1) MB"
  say "Lake's log: $(grep -c 'downloaded artifact' "$log") lines 'downloaded artifact', $(grep -cE 'status code: 403|error 403' "$log") refusals (403);" \
      "kinds of files in the store:$(find "$l/artifacts" -maxdepth 1 -type f -printf '%f\n' 2>/dev/null | sed -E 's/^[^.]*//' | sort | uniq -c | tr -s ' \n' ' ')"
  if [ $rc != 0 ]; then tail -n 12 "$log" | cut -c1-300; return 1; fi
  rev=$(revision "$w" "$l") || { say "no revision map in the store"; return 1; }
  say "the files are those of commit ${rev:0:12}, $(git -C "$w/TauCeti" rev-list --count "$rev..HEAD") commits behind main's head;" \
      "its map: $(wc -l < "$l/revisions/TauCeti/$rev.jsonl") lines, $(du -k "$l/revisions/TauCeti/$rev.jsonl" | cut -f1) kB, names $(named "$l/revisions/TauCeti/$rev.jsonl" | wc -l) archives"
}

pack() {  # <store> <work folder> <copy>
  local l=$1 w=$2 c=$3 rev n s=$SECONDS
  rev=$(revision "$w" "$l") || { say "no revision map in the store"; return 1; }
  rm -rf "$c"; mkdir -p "$c/artifacts" "$c/revisions/TauCeti" || return 1
  named "$l/revisions/TauCeti/$rev.jsonl" > "$w/names"
  n=$(wc -l < "$w/names")
  [ "$n" -ge 1 ] || { say "the map of ${rev:0:12} names no archive"; rm -rf "$c"; return 1; }
  # exactly the archives this commit's map names; each must be in the store
  if ! (cd "$l/artifacts" && xargs -a "$w/names" -r cp -l -t "$c/artifacts" 2>/dev/null) &&
     ! { rm -rf "$c/artifacts"; mkdir "$c/artifacts"; (cd "$l/artifacts" && xargs -a "$w/names" -r cp -p -t "$c/artifacts"); }; then
    say "an archive that the map of ${rev:0:12} names is not in the store"; rm -rf "$c"; return 1
  fi
  cp "$l/revisions/TauCeti/$rev.jsonl" "$c/revisions/TauCeti/" || { rm -rf "$c"; return 1; }
  echo "$rev" > "$c/REVISION"
  (cd "$c" && find artifacts revisions -type f | sort | xargs -r sha256sum > MANIFEST) || { rm -rf "$c"; return 1; }
  echo "$(date -u +%Y-%m-%dT%H:%MZ) $n archives $(du -sm "$c/artifacts" | cut -f1) MB run ${GITHUB_RUN_ID:-none}" > "$c/INFO"
  say "packed the copy of commit ${rev:0:12}: $n archives, $(du -sm "$c" | cut -f1) MB, sums written in $((SECONDS - s)) s"
}

delta() {  # <work folder> <n>...: maps only (one request each), into a store of its own
  # Main moves in landings: up to a hundred and more commits within seconds, then nothing for 20 minutes to hours. The
  # project publishes a map for the last commit of a landing.
  local w=$1 l="$1/maps" head n got tips; shift
  checkout "$w" || return 1
  mkdir -p "$l"
  lake_get "$w" "$l" "$w/delta.log" --mappings-only --max-revs=100 || { say "no map for main"; tail -n 4 "$w/delta.log" | cut -c1-300; return 1; }
  head=$(revision "$w" "$l") || return 1
  named "$l/revisions/TauCeti/$head.jsonl" > "$w/head.names"
  say "main's newest published commit ${head:0:12} ($(git -C "$w/TauCeti" log -1 --format=%cI "$head")) names $(wc -l < "$w/head.names") archives"
  # the last commit of each landing, newest first; the first line is the landing of $head itself
  tips=$(git -C "$w/TauCeti" log --first-parent --format='%H %ct' "$head" | awk 'NR == 1 || prev - $2 > 120 {print $1} {prev = $2}')
  say "the checkout reaches back $(git -C "$w/TauCeti" rev-list --count "$head") commits and $(printf '%s\n' "$tips" | wc -l) landings"
  for n in "$@"; do
    got=$(printf '%s\n' "$tips" | sed -n "$((n + 1))p")
    [ -n "$got" ] || { say "no landing $n back in this checkout"; continue; }
    if ! lake_get "$w" "$l" "$w/delta.log" --mappings-only --rev "$got" || [ ! -f "$l/revisions/TauCeti/$got.jsonl" ]; then
      say "landing $n back (${got:0:12}) has no published map: $(tail -n 1 "$w/delta.log" | cut -c1-200)"; continue
    fi
    named "$l/revisions/TauCeti/$got.jsonl" > "$w/old.names"
    say "a copy of landing $n back (${got:0:12}, $(git -C "$w/TauCeti" rev-list --count "$got..$head") commits and" \
        "$(( ($(git -C "$w/TauCeti" log -1 --format=%ct "$head") - $(git -C "$w/TauCeti" log -1 --format=%ct "$got")) / 60 )) minutes older)" \
        "lacks $(comm -23 "$w/head.names" "$w/old.names" | wc -l) of the $(wc -l < "$w/head.names") archives of ${head:0:12}"
  done
}

stat_() {  # <data folder>
  local d=$1 w
  for w in $(find "$d/logs" -name 'build-cache-*.log' -printf '%h\n' 2>/dev/null | sort -u); do
    say "$(basename "$w"): its own fetches downloaded $(cat "$w"/build-cache-*.log | grep -c 'downloaded artifact') build files" \
        "in $(find "$w" -maxdepth 1 -name 'build-cache-*.log' | wc -l) fetch log(s); refused requests: $(cat "$w"/build-cache-*.log | grep -cE 'status code: 403|error 403')"
  done
  return 0
}

cmd=${1:-}; [ $# -eq 0 ] || shift
case "$cmd" in
  check) [ $# = 1 ] && check "$1" ;;
  seed)  [ $# = 2 ] && seed "$1" "$2" ;;
  adopt) [ $# = 2 ] && seed "$1" "$2" move ;;
  share) [ $# = 1 ] && share "$1" ;;
  fetch) [ $# = 2 ] && fetch "$1" "$2" ;;
  pack)  [ $# = 3 ] && pack "$1" "$2" "$3" ;;
  delta) [ $# -ge 2 ] && delta "$@" ;;
  stat)  [ $# = 1 ] && stat_ "$1" ;;
  *) say "unknown command"; exit 2 ;;
esac
