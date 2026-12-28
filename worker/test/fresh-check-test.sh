#!/usr/bin/env bash
# fresh-check-test.sh <diag>: tests of the check before filing on a GitHub runner (branch fresh-check-fix only).
# Public or made-up data only. The login is used as the variable of this step and nowhere else: it is never printed,
# written to a file or put on a command line; no `set -x`, no dump of the environment.
#   diag   the old script inside the same nesting as a real round (outer AI session -> its Bash tool -> fresh-check.sh):
#          why does the second session give no answer? Two outer sessions, cheapest model, one-line task each.
set -u
mode=${1:-}; here=$(cd "$(dirname "$0")" && pwd); T="$RUNNER_TEMP/fct"; W="$RUNNER_TEMP/worker"
rm -rf "$T" "$W"; mkdir -p "$T/out" "$W"
mask() { tr -d '\000' | tr '\r\t' '  ' | sed -E 's/sk-ant-[A-Za-z0-9_-]+/***/g; s/[A-Za-z0-9_+=-]{28,}/***/g; s/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[a-z]{2,}/***/g' | cut -c1-"${1:-600}"; }
say() { echo "fresh-check-test: $*"; }
yn() { if [ -n "${!1:-}" ]; then echo yes; else echo no; fi; }
toy() {  # <folder>: a small made-up checkout with one changed Lean file
  mkdir -p "$1" && cd "$1" || return 1
  git init -q . && git config user.name test && git config user.email test@example.invalid
  printf 'theorem two_eq : 1 + 1 = 2 := rfl\n' > Toy.lean; git add Toy.lean; git commit -q -m base
  printf 'theorem two_eq : 1 + 1 = 2 := rfl\n\n/-- Made-up test lemma. -/\ntheorem add_zero_toy (n : Nat) : n + 0 = n := Nat.add_zero n\n' > Toy.lean
  cd - >/dev/null || return 1
}
outer_json() {  # <file of a json answer>: numbers and the masked text of an outer session
  python3 -I - "$1" <<'PY' | mask 700
import json, sys
try:
    d = json.load(open(sys.argv[1], encoding="utf-8", errors="replace"))
    if isinstance(d, list):
        d = [e for e in d if isinstance(e, dict) and e.get("type") == "result"][-1]
    print("is_error=%s turns=%s cost-estimate=%s models=%s result=%s" % (d.get("is_error"), d.get("num_turns"), d.get("total_cost_usd"), ",".join((d.get("modelUsage") or {}).keys()), str(d.get("result"))[:300]))
except Exception as e:
    print("no result (%s): %s" % (type(e).__name__, open(sys.argv[1], encoding="utf-8", errors="replace").read(300)))
PY
}
outer_stream() {  # <file of stream-json events>: what the Bash tool gave back (masked) and the numbers of the session
  python3 -I - "$1" <<'PY'
import json, re, sys
def mask(s):
    s = re.sub(r"sk-ant-[A-Za-z0-9_-]+", "***", s)
    s = re.sub(r"[A-Za-z0-9_+=-]{28,}", "***", s)
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", s)
n = 0
for line in open(sys.argv[1], encoding="utf-8", errors="replace"):
    try:
        e = json.loads(line)
    except ValueError:
        continue
    if not isinstance(e, dict):
        continue
    if e.get("type") == "assistant":
        for c in (e.get("message") or {}).get("content") or []:
            if isinstance(c, dict) and c.get("type") == "tool_use":
                print("  tool call %s: %s" % (c.get("name"), mask(json.dumps(c.get("input"))[:400])))
    if e.get("type") == "user":
        for c in (e.get("message") or {}).get("content") or []:
            if isinstance(c, dict) and c.get("type") == "tool_result":
                t = c.get("content")
                if isinstance(t, list):
                    t = "\n".join(x.get("text", "") for x in t if isinstance(x, dict))
                n += 1
                print("  what the Bash tool gave back (%d):" % n)
                for l in mask(str(t))[:6000].splitlines():
                    print("    | " + l)
    if e.get("type") == "result":
        print("  outer session: is_error=%s turns=%s cost-estimate=%s models=%s" % (e.get("is_error"), e.get("num_turns"), e.get("total_cost_usd"), ",".join((e.get("modelUsage") or {}).keys())))
PY
}
worker_like() {  # <folder> <minutes> <task>: an outer session started the way the official worker starts its author
  # (host_agent_argv and isolate_home of TauCetiWorker): own HOME and config folder, its Bash start file, its limits
  local iso="$T/iso-home" envf="$T/agent-bash-env.sh"; mkdir -p "$iso/.claude"
  printf 'exec </dev/null\nif [ -n "${TAUCETI_INHERITED_CLAUDE_ENV_FILE-}" ] && [ -r "$TAUCETI_INHERITED_CLAUDE_ENV_FILE" ]; then . "$TAUCETI_INHERITED_CLAUDE_ENV_FILE"; fi\n' > "$envf"
  ( cd "$1" && HOME="$iso" CLAUDE_CONFIG_DIR="$iso/.claude" TAUCETI_INHERIT_CLAUDE_CONFIG=0 CLAUDE_CODE_PROMPT_CACHE_TTL=1h \
      BASH_DEFAULT_TIMEOUT_MS=3600000 BASH_MAX_TIMEOUT_MS=3600000 CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1 \
      timeout --signal=TERM --kill-after=30 $(( $2 * 60 )) \
      claude -p "$3" --output-format stream-json --verbose --model haiku --dangerously-skip-permissions \
        --settings "{\"env\":{\"CLAUDE_ENV_FILE\":\"$envf\"}}" < /dev/null )
}
status_lines() { local f n=0; for f in "$W"/check/*.status; do [ -f "$f" ] && { n=$((n + 1)); echo "  status file: $(head -c 400 "$f" | head -1 | mask 400)"; }; done; echo "  status files: $n"; }

say "mode $mode; step shell: CLAUDE_CODE_OAUTH_TOKEN set: $(yn CLAUDE_CODE_OAUTH_TOKEN); credentials file in ~/.claude: $([ -s "$HOME/.claude/.credentials.json" ] && echo yes || echo no)"
command -v claude >/dev/null || { say "no claude command"; exit 1; }
say "claude $(claude --version 2>&1 | head -1 | mask 80)"

case "$mode" in
diag)
  say "options of this claude: $(claude --help 2>&1 | grep -oE '^ +(-[a-zA-Z], )?--[a-z-]+' | grep -oE -- '--[a-z-]+' | tr '\n' ' ')"
  # what the program itself says about login variables in the shells it starts (its own public text, no login involved)
  pkg=$(dirname "$(readlink -f "$(command -v claude)")")
  for f in $(timeout 90 grep -rlaE 'SUBPROCESS_ENV_SCRUB' "$pkg" "$pkg/.." 2>/dev/null | sort -u | head -3); do
    say "program text about variables of subprocesses, in $(basename "$f"):"
    timeout 90 grep -a -oE '.{0,260}SUBPROCESS_ENV_SCRUB.{0,420}' "$f" | head -4 | tr -d '\000' | sed -E 's/sk-ant-[A-Za-z0-9_-]+/***/g; s/^/    | /' | cut -c1-700
  done
  toy "$T/toyA"; toy "$T/toyB"
  # A: a plain outer session; its Bash tool runs the inner test
  say "A: plain outer session (cheapest model), its Bash tool runs diag-inner.sh"
  ( cd "$T/toyA" && timeout --signal=TERM --kill-after=30 600 claude -p "Run this exact command once with the Bash tool, wait for it, then answer with the single word DONE: bash $here/diag-inner.sh A $T/out/A.txt" \
      --model haiku --output-format json --dangerously-skip-permissions < /dev/null > "$T/A.json" 2> "$T/A.err" ); rc=$?
  say "A: outer session exit $rc; $(outer_json "$T/A.json")"; [ ! -s "$T/A.err" ] || say "A: outer error output, masked: $(mask 400 < "$T/A.err" | tr '\n' ' ')"
  [ -s "$T/out/A.txt" ] && sed 's/^/    /' "$T/out/A.txt" || say "A: the inner test wrote nothing"
  # the full name of the cheapest model, for the old script's check.conf
  m=$(python3 -I -c 'import json,sys
try:
    d=json.load(open(sys.argv[1])); print([k for k in (d.get("modelUsage") or {}) if "haiku" in k][0].split("[")[0])
except Exception: pass' "$T/A.json" 2>/dev/null)
  printf '%s' "$m" | grep -Eq '^claude-[a-z0-9-]{3,40}$' || m=claude-haiku-4-5
  say "cheapest model by its full name: $m"
  # B: an outer session started like the worker's author; its Bash tool runs the OLD fresh-check.sh unchanged, then the inner test
  cp "$here/fresh-check-old.sh" "$W/fresh-check.sh"; cp "$here/../fresh-check-prompt.txt" "$W/"; chmod 755 "$W/fresh-check.sh"
  printf 'MODEL=%s\nEFFORT=low\nLIMIT=120\n' "$m" > "$W/check.conf"
  say "B: outer session started like the worker's author; its Bash tool runs the old fresh-check.sh, then diag-inner.sh"
  DIAG_MODEL=$m worker_like "$T/toyB" 10 "Run this exact command once with the Bash tool, wait for it, then answer with the single word DONE: bash $W/fresh-check.sh; bash $here/diag-inner.sh B $T/out/B.txt" > "$T/B.jsonl" 2> "$T/B.err"; rc=$?
  say "B: outer session exit $rc"; outer_stream "$T/B.jsonl"; [ ! -s "$T/B.err" ] || say "B: outer error output, masked: $(mask 400 < "$T/B.err" | tr '\n' ' ')"
  [ -s "$T/out/B.txt" ] && sed 's/^/    /' "$T/out/B.txt" || say "B: the inner test wrote nothing"
  status_lines
  ;;
*) say "unknown mode"; exit 2 ;;
esac
say "end of $mode"
