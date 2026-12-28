#!/usr/bin/env bash
# diag-inner.sh <label> <out file>: what the shell of an AI session's Bash tool has, and what the old check's own call of
# the second session answers there. Test only. It prints yes/no, names and numbers; never the value of a variable. Text
# that comes from the second session is masked before it is printed.
set -u
label=${1:-x}; out=${2:-/dev/null}
yn() { if [ -n "${!1:-}" ]; then echo yes; else echo no; fi; }
mask() { tr -d '\000' | tr '\r\t\n' '   ' | sed -E 's/sk-ant-[A-Za-z0-9_-]+/***/g; s/[A-Za-z0-9_+=-]{28,}/***/g; s/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[a-z]{2,}/***/g' | cut -c1-500; }
{
  echo "[$label] shell of the Bash tool: CLAUDE_CODE_OAUTH_TOKEN set: $(yn CLAUDE_CODE_OAUTH_TOKEN)"
  echo "[$label] ANTHROPIC_API_KEY set: $(yn ANTHROPIC_API_KEY); CLAUDECODE set: $(yn CLAUDECODE); CLAUDE_CONFIG_DIR set: $(yn CLAUDE_CONFIG_DIR)"
  echo "[$label] HOME=$HOME"
  echo "[$label] names of the CLAUDE*/ANTHROPIC* variables here: $(compgen -e | grep -E '^(CLAUDE|ANTHROPIC)' | tr '\n' ' ')"
  cred="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/.credentials.json"
  echo "[$label] a credentials file in the config folder: $([ -s "$cred" ] && echo yes || echo no)"
  # the processes above this shell: does each of them hold the variable (a count is read, nothing else)
  p=$$
  for i in 1 2 3 4 5 6; do
    p=$(ps -o ppid= -p "$p" 2>/dev/null | tr -d ' '); [ -n "$p" ] && [ "$p" -gt 1 ] || break
    has=$(tr '\0' '\n' < "/proc/$p/environ" 2>/dev/null | grep -c '^CLAUDE_CODE_OAUTH_TOKEN=.')
    echo "[$label] process $i above: $(cat "/proc/$p/comm" 2>/dev/null) holds the variable: $([ "${has:-0}" -gt 0 ] && echo yes || echo no)"
  done
  # the old script's own call, word for word, with a one-line task and the cheapest model
  w=$(mktemp -d); printf 'Reply with the single word OK.\n' > "$w/prompt.txt"; t0=$(date +%s)
  env -u CLAUDECODE -u CLAUDE_CODE_ENTRYPOINT -u CLAUDE_CODE_SSE_PORT \
    timeout --signal=TERM --kill-after=30 120 \
    claude -p --model "${DIAG_MODEL:-haiku}" --effort low --output-format json --dangerously-skip-permissions \
      --disallowedTools "Bash,Edit,Write,NotebookEdit,Agent,Task,WebFetch,WebSearch" \
    < "$w/prompt.txt" > "$w/answer.json" 2> "$w/err.txt"
  rc=$?
  echo "[$label] the old script's call of the second session: exit $rc after $(( $(date +%s) - t0 )) s"
  echo "[$label] its error output ($(wc -c < "$w/err.txt" | tr -d ' ') bytes), masked: $(mask < "$w/err.txt")"
  echo "[$label] its answer ($(wc -c < "$w/answer.json" | tr -d ' ') bytes), masked: $(python3 -I - "$w/answer.json" <<'PY' | mask
import json, sys
try:
    d = json.load(open(sys.argv[1], encoding="utf-8", errors="replace"))
    if isinstance(d, list):
        d = [e for e in d if isinstance(e, dict) and e.get("type") == "result"][-1]
    print("is_error=%s subtype=%s turns=%s result=%s" % (d.get("is_error"), d.get("subtype"), d.get("num_turns"), str(d.get("result"))[:300]))
except Exception as e:
    print("not a result (%s): %s" % (type(e).__name__, open(sys.argv[1], encoding="utf-8", errors="replace").read(300)))
PY
)"
  rm -rf "$w"
} 2>&1 | tee -a "$out"
exit 0
