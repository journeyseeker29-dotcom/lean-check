#!/usr/bin/env bash
# TEST BRANCH ONLY. Public TauCeti main at the commit of the kept copy of the project's build files, alone on one machine,
# with Lake set up as the official worker sets it up (own store, LAKE_ARTIFACT_CACHE=1, LAKE_RESTORE_ARTIFACTS=1):
#   b1  the whole-library build of an unchanged tree (everything is unpacked)          -> what every lane pays once
#   b2  the same command again, nothing to do                                         -> what every further start pays
#   b3  one low module gets a new public theorem; the build is stopped after 6 minutes -> outputs Lake built itself
#   b4  a fresh copy of the state after b2 (as a new machine would have it) + the same edit + only the files that b3 added
#       to the store                                                                   -> are b3's modules compiled again?
# No AI, no secret, no login. One request for the revision map goes to the project's file server, none for build files
# if the copy is whole.
set -u
export LC_ALL=C
D="$HOME/.local/share/tauceti"; C="$D/lake-copy"; W="$D/w"; L="$D/bb-logs"; T="$GITHUB_WORKSPACE/klaus-test/bigbuild_tool.py"
say() { echo "bigbuild: $*"; }
room() { say "disk: $(df -m --output=used,avail "$D" | tail -1 | awk '{print $1" MB used, "$2" MB free"}') in the data folder ($1)"; }
mkdir -p "$L"
[ "$(stat -f -c %T "$D")" = btrfs ] || { say "FAIL the data folder is not btrfs"; exit 1; }
bash "$GITHUB_WORKSPACE/worker/lake-copy.sh" check "$C" || { say "FAIL no copy of the build files"; exit 1; }
rev=$(head -c 40 "$C/REVISION")
sudo btrfs subvolume create "$W" > /dev/null && sudo chown "$(id -u):$(id -g)" "$W" || { say "FAIL no subvolume"; exit 1; }
store="$W/store"
s=$SECONDS
git init -q "$W/TauCeti" && cd "$W/TauCeti" && git remote add origin https://github.com/TauCetiProject/TauCeti &&
  timeout 600 git fetch -q --depth 1 origin "$rev" && git checkout -q FETCH_HEAD || { say "FAIL no checkout of $rev"; exit 1; }
say "checkout of TauCeti $(git rev-parse --short=12 HEAD) after $((SECONDS - s)) s, $(git ls-files 'TauCeti/*.lean' | wc -l) modules"
s=$SECONDS
timeout 1500 lake exe cache get > "$L/mathlib.log" 2>&1 || { say "FAIL Mathlib's files"; tail -5 "$L/mathlib.log" | cut -c1-300; exit 1; }
say "toolchain and Mathlib's files after $((SECONDS - s)) s"
printf '[[cache.service]]\nname = "tauceti-public"\nkind = "s3"\nartifactEndpoint = "https://cache.taucetiproject.org/artifacts"\nrevisionEndpoint = "https://cache.taucetiproject.org/revisions"\n' > "$W/lake.toml"
export LAKE_CONFIG="$W/lake.toml" LAKE_CACHE_DIR="$store" LAKE_ARTIFACT_CACHE=1 LAKE_RESTORE_ARTIFACTS=1
bash "$GITHUB_WORKSPACE/worker/lake-copy.sh" seed "$C" "$store" || { say "FAIL the store could not start with the copy"; exit 1; }
s=$SECONDS
timeout --kill-after=30 1200 lake cache get --service tauceti-public --repo TauCetiProject/TauCeti --max-revs=100 --max-transfers=16 > "$L/get.log" 2>&1; rc=$?
say "lake cache get: exit $rc after $((SECONDS - s)) s, $(grep -c 'downloaded artifact' "$L/get.log") build files downloaded, $(grep -cE 'status code: 403|error 403' "$L/get.log") refusals"
[ $rc = 0 ] || { tail -8 "$L/get.log" | cut -c1-300; say "FAIL lake cache get"; exit 1; }
say "store after the fetch: $(ls "$store" | tr '\n' ' ')"
room "before the builds"

cpu() { awk '/^cpu /{print $2+$3+$4}' /proc/stat; }   # user + nice + system, in 1/100 s, all cores
build() {  # <name> <limit in s> [arguments of lake build]
  local n=$1 lim=$2 s=$SECONDS rc c; shift 2
  c=$(cpu)
  timeout -s INT -k 30 "$lim" lake build "$@" 2>&1 | python3 -I "$T" stamp > "$L/$n.log"
  rc=${PIPESTATUS[0]}
  say "$n: lake build $* ended with $rc after $((SECONDS - s)) s, $(( ($(cpu) - c) / 100 )) CPU-s of the whole machine ($(nproc) cores); $(wc -l < "$L/$n.log") lines"
  python3 -I "$T" summary "$L/$n.log" "$L/$n.built"
  return "$rc"
}

build b1 2700 --iofail || { say "FAIL the whole-library build of the unchanged tree did not pass"; tail -5 "$L/b1.log" | cut -c1-300; exit 1; }
room "after b1"
build b2 1500 --iofail || say "NOTE b2 did not end with 0"
s=$SECONDS
sudo btrfs subvolume snapshot "$W" "$D/snapA" > /dev/null || { say "FAIL no snapshot"; exit 1; }
say "state after b2 kept as a snapshot ($((SECONDS - s)) s)"

cd "$W/TauCeti"
p=$(python3 -I "$T" pick "$W/TauCeti") || { say "FAIL no module to edit"; exit 1; }
f=${p%% *}; say "edit: $p (file, module, modules to compile again)"
printf '\n/-- A probe of a build test; never merged. -/\npublic theorem bigbuildProbe20261229 : True := trivial\n' >> "$f"
cp "$f" "$D/edited.lean"
touch "$D/mark3"; sleep 1
build b3 360; say "b3 was stopped on purpose (124 = the time limit)"
grep -a -m3 -E "bigbuildProbe|${f%.lean}" "$L/b3.log" | cut -c1-300 | sed 's/^/bigbuild:   | /'

# what b3 added to the store: the outputs Lake built itself
cd "$store"
find . -type f -newer "$D/mark3" ! -name '*.tmp' ! -name '*.lock' ! -name '*.part' > "$D/warm.list"
say "store: $(wc -l < "$D/warm.list") files are new since the edit, $(tr '\n' '\0' < "$D/warm.list" | du -cm --apparent-size --files0-from=- 2> /dev/null | tail -1 | cut -f1) MB"
awk -F/ '{n=split($NF,a,"."); print $2, (n>1 ? a[n] : "-")}' "$D/warm.list" | sort | uniq -c | sort -rn | sed -n '1,14p' | sed 's/^/bigbuild:   | /'
one=$(grep -m1 '^\./outputs/' "$D/warm.list" || true)
[ -z "$one" ] || { say "one new entry of outputs/ ($one):"; head -c 700 "$one" | tr '\n' ' ' | sed 's/^/bigbuild:   | /'; echo; }
s=$SECONDS
tar -cf - -T "$D/warm.list" 2> /dev/null | zstd -3 -T0 -q > "$D/warm.tar.zst"
say "packed: $(du -m "$D/warm.tar.zst" | cut -f1) MB (zstd -3) in $((SECONDS - s)) s"
say "build folder: $(find "$W/TauCeti/.lake/build" -type f -newer "$D/mark3" | wc -l) files are new since the edit; links of one: $(find "$W/TauCeti/.lake/build" -type f -name '*.olean' -newer "$D/mark3" -printf '%n\n' -quit)"

# a new machine: the state after b2, the same edit, and only the packed files
cd "$D"; s=$SECONDS
sudo mv "$W" "$D/w3" && sudo btrfs subvolume snapshot "$D/snapA" "$W" > /dev/null || { say "FAIL no fresh state"; exit 1; }
cp "$D/edited.lean" "$W/TauCeti/$f"
before=$(find "$store" -type f | wc -l)
zstd -dc "$D/warm.tar.zst" | tar -C "$store" -x --skip-old-files
say "fresh state with the edit and the packed files after $((SECONDS - s)) s: the store had $before files, now $(find "$store" -type f | wc -l)"
cd "$W/TauCeti"
build b4 360; say "b4 was stopped on purpose too, unless it ended with 0"
python3 -I "$T" common "$L/b3.built" "$L/b4.built"
room "at the end"
say "done after $SECONDS s"
