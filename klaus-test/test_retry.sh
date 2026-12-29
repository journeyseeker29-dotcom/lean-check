#!/usr/bin/env bash
# Test of the step "Lake cache service and Mathlib's oleans" of tc-verify.yml with a stand-in for lake (and so for elan's
# download of the Lean toolchain) that fails a given number of times, and a stand-in for sleep. No network, no Lean.
# Run: bash klaus-test/test_retry.sh <full path of a Python 3 interpreter> [<workflow file>]
set -u
here=$(cd "$(dirname "$0")" && pwd); PYX=${1:?the full path of a Python 3 interpreter}; wf=${2:-$here/../.github/workflows/tc-verify.yml}
W=$(mktemp -d) || exit 1
trap 'rm -rf "$W"' EXIT
B="$W/bin"; ST="$W/st"; mkdir -p "$B" "$ST" "$W/rt/TauCeti"; ok=0
"$PYX" -I "$here/step.py" "$wf" "Lake cache service and Mathlib's oleans" > "$W/step.sh" && [ -s "$W/step.sh" ] && bash -n "$W/step.sh" || { echo "FAIL the step could not be read"; exit 1; }
cat > "$B/lake" <<EOF
#!/bin/sh
echo "lake \$*" >> "$ST/calls"
case "\$1" in
  --version)
    [ ! -e "\$HOME/.elan/tmp/partial_file" ] || echo x >> "$ST/continued"       # elan would continue the partial download
    n=\$(cat "$ST/fail")
    if [ "\$n" -gt 0 ]; then
      echo \$((n - 1)) > "$ST/fail"; mkdir -p "\$HOME/.elan/tmp" "\$HOME/.elan/toolchains/half"; echo part > "\$HOME/.elan/tmp/partial_file"
      echo "error: could not download file from 'https://releases.lean-lang.org/...' to '\$HOME/.elan/tmp/partial_file'" >&2
      exit "\$(cat "$ST/code")"
    fi
    echo "Lake version 5.0.0-src (Lean version 4.38.0-rc2)" ;;
  exe) echo "Decompressing 8000 file(s)"; echo "Completed successfully!" ;;
  *) exit 1 ;;
esac
EOF
printf '#!/bin/sh\necho "$1" >> "%s/sleeps"\n' "$ST" > "$B/sleep"
chmod +x "$B"/*
fail() { echo "FAIL $1"; echo "--- output of the last run:"; cat "$W/out"; exit 1; }
check() { if eval "$2"; then ok=$((ok + 1)); else fail "$1"; fi; }
step() {  # <failures before the download works> <exit code of a failed try>
  rm -rf "$ST"/* "$W/home"; mkdir -p "$W/home"; echo "$1" > "$ST/fail"; echo "$2" > "$ST/code"; : > "$ST/sleeps"
  env PATH="$B:$PATH" HOME="$W/home" RUNNER_TEMP="$W/rt" bash -e "$W/step.sh" > "$W/out" 2>&1; rc=$?
}
tries() { grep -c '^lake --version$' "$ST/calls"; }
pauses() { tr '\n' ' ' < "$ST/sleeps"; }
step 0 1
check "a download that works at once: one try, no pause, no note" '[ "$rc" = 0 ] && [ "$(tries)" = 1 ] && [ -z "$(pauses)" ] && ! grep -q NOTE "$W/out" && grep -q "^tc-verify: toolchain installed after" "$W/out"'
check "Mathlib is fetched afterwards, and Lake is told the cache service" 'grep -q "^lake exe cache get$" "$ST/calls" && grep -q "Completed successfully" "$W/out" && grep -q tauceti-public "$W/home/.lake/config.toml"'
step 2 1
check "two failed downloads: the third try works" '[ "$rc" = 0 ] && [ "$(tries)" = 3 ] && [ "$(pauses)" = "15 30 " ] && [ "$(grep -c "NOTE the Lean toolchain is not installed after try" "$W/out")" = 2 ]'
check "the partial download was removed before each new try" '[ ! -e "$ST/continued" ] && [ ! -e "$W/home/.elan/tmp/partial_file" ] && [ -d "$W/home/.elan/tmp" ]'
check "elan's own message is shown, and the build goes on" 'grep -q "could not download file" "$W/out" && grep -q "^lake exe cache get$" "$ST/calls"'
step 4 1
check "four failed downloads: the fifth try works" '[ "$rc" = 0 ] && [ "$(tries)" = 5 ] && [ "$(pauses)" = "15 30 60 120 " ]'
step 9 1
check "a download that never works: five tries, then the step fails" '[ "$rc" = 1 ] && [ "$(tries)" = 5 ] && [ "$(pauses)" = "15 30 60 120 " ]'
check "one status line and one error, nothing built" '[ "$(grep -c "^tc-verify: status " "$W/out")" = 1 ] && grep -q "^tc-verify: status incomplete | the Lean toolchain could not be installed in 5 tries$" "$W/out" && [ "$(grep -c "^::error::tc-verify: incomplete, not a pass" "$W/out")" = 1 ] && ! grep -q "^lake exe" "$ST/calls"'
step 1 124
check "a try that was stopped at its time limit: the half-unpacked toolchain is removed too" '[ "$rc" = 0 ] && [ "$(tries)" = 2 ] && [ ! -e "$W/home/.elan/toolchains/half" ] && [ ! -e "$W/home/.elan/tmp/partial_file" ]'
step 1 1
check "a plain failed download leaves the toolchains folder alone" '[ "$rc" = 0 ] && [ -e "$W/home/.elan/toolchains/half" ]'
check "every try has a time limit" 'grep -q "timeout -k 20 300 lake --version" "$W/step.sh"'
echo "test_retry: $ok checks passed"
