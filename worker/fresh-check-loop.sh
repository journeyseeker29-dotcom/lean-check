#!/usr/bin/env bash
# fresh-check-loop.sh <worker folder> <process to follow> <root of the checkouts>...   starts the second sessions
# fresh-check-loop.sh --summary <worker folder>                                        status lines for the run's summary
# fresh-check-loop.sh --test <worker folder>                                           the test of the second session alone; exit 1 when it fails
#
# Why it exists. The second session of the check before filing (worker/fresh-check.sh) needs the login of the run. That
# login is a variable of the workflow step only, and Claude Code does not hand it to the shells an AI session starts
# (proved 2026-12-28, run 52336099161: in the author's Bash tool the variable is not set, and a `claude -p` started
# there ends after a second with "Not logged in"). So the second session is started HERE, by the workflow step, in the
# background, and never from inside the author's session. The login stays where it was: the variable of this step. It
# is never printed, never written to a file and never put on a command line.
#
# How a check runs. fresh-check.sh (in the author's shell) writes a request into <worker folder>/check/req/<key>/:
# prompt.txt (the text for the second session) and dir.txt (one line: the top folder of the author's checkout), and
# waits. This loop takes the request, starts `claude -p` in that folder (it can read and search, nothing else; hard
# time limit) with the prompt on its standard input, and writes into check/ans/<key>/: status (one line, "ok <numbers>"
# or "fail <masked reason>") and out.txt (the answer). A request is DATA ONLY: nothing in it is ever run as a command
# and nothing in it chooses a model, a flag or a tool. The loop refuses a prompt that is empty, a link or larger than
# 800 kB, a folder that is not a git checkout below one of the roots it was started with, a key it has seen before,
# and more than 24 requests on one machine. At most three second sessions run at a time.
#
# Never silent. At its start the loop tests the second session ONCE with one tiny request (same model, same flags) and
# says in the log, as a warning of the run, when it does not work. Every request and every answer is one line of the
# step's log (numbers, or the masked reason of a failure). --summary prints one line per target at the end of the run.
# --test (the step "Check before filing works", before any round) runs that same test in the foreground and ends with
# exit 1 and an error of the run when it fails: a machine that was asked for the check never proves without it unnoticed.
#
# It cannot lose or block a proof: it changes nothing in a checkout, and when it is not there, or slow, or wrong,
# fresh-check.sh tells the author after its time limit to go on without the check. It ends with the step that started it.
set -u
main() {
  local mode=loop d
  if [ "${1:-}" = --summary ]; then mode=summary; shift; elif [ "${1:-}" = --test ]; then mode=test; shift; fi
  d=${1:-}; [ -n "$d" ] && [ -d "$d" ] || { echo "tc-worker: check before filing: no worker folder"; return 0; }
  d=$(cd "$d" && pwd) || return 0
  local store="$d/check"; local req="$store/req" run="$store/run" ans="$store/ans"
  own="$store/loop"; priv=; lead=    # not local: the trap at the end of the script reads them
  say() { echo "tc-worker: check before filing: $*"; }
  one() { head -c 700 "$1" 2>/dev/null | head -1 | tr -d '\000-\037\177' | sed -E 's/sk-ant-[A-Za-z0-9_-]+/***/g' | cut -c1-600; }

  if [ "$mode" = summary ]; then
    # one line for the self-test and one per target: what the author's side recorded and what the second session did
    local f key n=0 ok=0 bad=0 a b x
    [ ! -s "$own/early" ] || say "test of the second session before the rounds: $(one "$own/early")"
    if [ -s "$own/selftest" ]; then say "test of the second session at the start: $(one "$own/selftest")"
    else say "test of the second session at the start: NO RESULT (the starter of the second sessions did not run or did not get that far)"; fi
    for f in "$store"/*.status; do
      [ -f "$f" ] || continue; key=$(basename "$f" .status); n=$((n + 1)); a=$(one "$f"); b=$(one "$ans/$key/status")
      case "$a" in done\ *) ok=$((ok + 1)) ;; begun\ *) bad=$((bad + 1)); a="$a, and the author's call never ended" ;; *) bad=$((bad + 1)) ;; esac
      x=${b#ok }; x=${x#fail }; case "$a" in *"$x"*) b= ;; esac     # the second session's own line only where it says more
      say "target $key: $a${b:+ | second session: $b}"
    done
    for f in "$ans"/*/status; do
      [ -f "$f" ] || continue; key=$(basename "$(dirname "$f")"); [ ! -e "$store/$key.status" ] || continue
      say "request $key without a line of the author's side | second session: $(one "$f")"
    done
    say "$n target(s) asked for it: $ok with an answer, $bad without"
    [ "$bad" = 0 ] || echo "::warning::tc-worker: check before filing: $bad of $n check(s) of this machine gave no answer; the reasons are in the lines above"
    return 0
  fi

  [ "$mode" != test ] || set -- "$d" $$      # the test alone: nothing to follow, no checkout to read
  local follow=${2:-}; shift 2 2>/dev/null || { say "the starter of the second sessions was called without its arguments"; return 0; }
  printf '%s' "$follow" | grep -Eq '^[0-9]{1,9}$' || { say "the starter of the second sessions got no process to follow"; return 0; }
  local roots=() x
  for x in "$@"; do x=$(realpath -e -- "$x" 2>/dev/null) && [ -d "$x" ] && [ "$x" != / ] && roots+=("$x"); done
  mkdir -p "$req" "$run" "$ans" "$own" 2>/dev/null || { say "the starter of the second sessions cannot write its folder"; return 0; }
  [ "$mode" != test ] || rm -f "$own/selftest" "$own/early"
  # model, effort and time limit of the run: written by the workflow step, read once here; a request cannot change them
  local MODEL=claude-opus-5-6 EFFORT=high LIMIT=720 MAXP=800000 MAXREQ=24 m
  local CHECK_ENGINE=claude grok_key=
  if [ -r "$d/check.conf" ]; then
    m=$(sed -n 's/^MODEL=\(claude-[a-z0-9-]\{3,40\}\)$/\1/p' "$d/check.conf" | head -1); [ -z "$m" ] || MODEL=$m
    m=$(sed -n 's/^EFFORT=\(low\|medium\|high\)$/\1/p' "$d/check.conf" | head -1); [ -z "$m" ] || EFFORT=$m
    m=$(sed -n 's/^LIMIT=\([0-9]\{1,4\}\)$/\1/p' "$d/check.conf" | head -1); [ -z "$m" ] || LIMIT=$m
  fi
  # The workflow selects Grok; a configuration naming its model also selects it unless the workflow says claude.
  if [ "${ENGINE:-}" = grok ]; then CHECK_ENGINE=grok
  elif [ -z "${ENGINE:-}" ] && [ -r "$d/check.conf" ] && grep -Eq '^MODEL=grok-4\.7-high$' "$d/check.conf"; then CHECK_ENGINE=grok
  fi
  if [ "$CHECK_ENGINE" = grok ]; then
    MODEL=grok-4.7-high
    if [ -r "$d/check.conf" ]; then
      m=$(sed -n 's/^MODEL=\(grok-4\.7-high\)$/\1/p' "$d/check.conf" | head -1); [ -z "$m" ] || MODEL=$m
    fi
    grok_key=${TC_GROK_CHECK_KEY_FILE:-${RUNNER_TEMP:-}/tc-grok-auth/key}
  fi
  if [ "$CHECK_ENGINE" = grok ]; then
    command -v cursor-agent >/dev/null 2>&1 || { say "THE CHECK DOES NOT WORK on this machine: no cursor-agent command"; echo "FAILED: no cursor-agent command" > "$own/selftest"; return 0; }
  else
  command -v claude >/dev/null 2>&1 || { say "THE CHECK DOES NOT WORK on this machine: no claude command"; echo "FAILED: no claude command" > "$own/selftest"; return 0; }
  fi
  command -v python3 >/dev/null 2>&1 || { say "THE CHECK DOES NOT WORK on this machine: no python3"; echo "FAILED: no python3" > "$own/selftest"; return 0; }
  priv=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/fresh-check-loop.XXXXXX") || { say "the starter of the second sessions has no temporary folder"; echo "FAILED: no temporary folder" > "$own/selftest"; return 0; }
  chmod 700 "$priv"

  # the tools of the second session: the three that read and search and no other, where this claude has the option for it;
  # the tools that run, write or fetch are refused by name as well
  local only=(--tools "Read,Grep,Glob") tools="Read, Grep and Glob only"
  local grok_reader= grok_trust=no grok_help=
  if [ "$CHECK_ENGINE" != grok ]; then
  claude --help 2>/dev/null | grep -Eq -- '(^|[ ,])--tools([ ,<=]|$)' || { only=(); tools="all but those that run, write or fetch"; }
  fi
  # a hard limit on turns, far above what a check needs (its text aims at 8): it only stops a session that runs away
  local turns=(--max-turns 60)
  if [ "$CHECK_ENGINE" != grok ]; then
  claude --help 2>/dev/null | grep -Eq -- '(^|[ ,])--max-turns([ ,<=]|$)' || turns=()
  else
    tools="cursor-agent ask mode, read only"
    grok_reader="$(cd "$(dirname "$0")" && pwd)/grok-check.py"
    [ -s "$grok_reader" ] || grok_reader="$d/grok-check.py"
    grok_help=$(cursor-agent --help 2>/dev/null </dev/null)
    if ! printf '%s\n' "$grok_help" | grep -q -- '--mode' || ! printf '%s\n' "$grok_help" | grep -Eq '(^|[^[:alnum:]_-])ask([^[:alnum:]_-]|$)' || ! printf '%s\n' "$grok_help" | grep -q -- '--api-key-file'; then
      say "THE CHECK DOES NOT WORK on this machine: cursor-agent does not offer read-only ask mode with a key file"
      echo "FAILED: cursor-agent does not offer read-only ask mode with a key file" > "$own/selftest"
      rm -rf "$priv"; priv=; return 0
    fi
    ! printf '%s\n' "$grok_help" | grep -q -- '--trust' || grok_trust=yes
  fi
  second() {  # <folder> <seconds> <effort> <prompt file> <answer file> <error file>: one fresh session, read and search only
    ( cd "$1" && env -u CLAUDECODE -u CLAUDE_CODE_ENTRYPOINT -u CLAUDE_CODE_SSE_PORT -u CLAUDE_ENV_FILE \
        timeout --signal=TERM --kill-after=30 "$2" \
        claude -p --model "$MODEL" --effort "$3" --output-format json --dangerously-skip-permissions \
          "${only[@]}" "${turns[@]}" --disallowedTools "Bash,Edit,Write,NotebookEdit,Agent,Task,WebFetch,WebSearch" \
        < "$4" > "$5" 2> "$6" )
  }
  if [ "$CHECK_ENGINE" = grok ]; then
    second() {  # a fresh, read-only Grok session; the whole prompt goes through standard input
      (
        local rc raw
        raw=$(mktemp "$priv/grok-raw.XXXXXX") || return 1
        trap 'rm -f -- "$raw"' EXIT
        trap 'exit 143' TERM
        if ! python3 -I "$grok_reader" key "$grok_key" > /dev/null 2> "$6"; then
          rc=1
        else
          ( cd "$1" && env -u GROK_BUILD_KEY -u XAI_API_KEY -u CURSOR_API_KEY -u CLAUDE_CODE_OAUTH_TOKEN \
              timeout --signal=TERM --kill-after=30 "$2" \
              python3 -I "$grok_reader" run "$grok_key" "$grok_trust" \
              < "$4" > "$raw" 2> "$6" )
          rc=$?
        fi
        python3 -I "$grok_reader" convert "$rc" "$grok_key" "$raw" "$5" "$6" || return 1
        return "$rc"
      )
    }
  fi

  judge() {  # <exit code> <answer file> <error file> <out file>: prints "ok <numbers>" or "fail <masked reason>"
    python3 -I - "$@" <<'PY'
import json, os, re, sys
rc, src, err, out = sys.argv[1:5]
# the values of this process's own login variables: taken out of any text before it is written, whatever it says
own = [v for k, v in os.environ.items() if len(v) >= 12 and re.search(r"(?i)token|key|secret|passw", k)]
def mask(s, hard):
    for v in own:
        s = s.replace(v, "***")
    s = re.sub(r"sk-ant-[A-Za-z0-9_-]+", "***", s)
    s = re.sub(r"(?i)\b(bearer|authorization:?)\s+[A-Za-z0-9._~+/=-]{8,}", r"\1 ***", s)
    if hard:   # a reason: one short line, and nothing in it that looks like a key or an address
        s = re.sub(r"[A-Za-z0-9_+=-]{28,}", "***", s)
        s = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[a-z]{2,}", "***", s)
        s = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", s).split())[:300]
    return s
def read(path, n):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(n)
    except OSError:
        return ""
def fail(why):
    print("fail " + mask(why, True))
    sys.exit(0)
try:
    data = json.loads(read(src, 4000000))
    if isinstance(data, list):          # a list of events: the result is the last of its kind
        data = [e for e in data if isinstance(e, dict) and e.get("type") == "result"][-1]
    if not isinstance(data, dict):
        data = None
except Exception:
    data = None
if rc in ("124", "137"):
    fail("no answer within the time limit (exit %s)" % rc)
text = data.get("result") if data else None
if rc != "0" or data is None or data.get("is_error") or not isinstance(text, str) or not text.strip():
    said = text if isinstance(text, str) and text.strip() else ""
    said = said or read(err, 3000).strip() or read(src, 600).strip() or "it printed nothing"
    fail("the second session gave no answer (exit %s): %s" % (rc, said))
text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", mask(text.strip(), False))
if len(text) > 12000:
    text = text[:12000] + "\n(the answer was longer; the rest is not shown)"
try:
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text + "\n")
except OSError:
    fail("the answer could not be written")
line = "findings %d turns %s" % (len(re.findall(r"(?m)^\s*FINDING\b", text)), data.get("num_turns", "?"))
cost = data.get("total_cost_usd")
if isinstance(cost, (int, float)):
    line += " cost-estimate %.2f" % cost
u = data.get("usage")
if isinstance(u, dict):
    n = [u.get(k) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")]
    if all(isinstance(v, int) for v in n):
        line += " tokens new %d cached %d out %d" % (n[0] + n[1], n[2], n[3])
print("ok " + line)
PY
  }
  selftest() {  # one tiny request with the model and the flags of the real one; one more try after a failure
    local t0=$SECONDS rc line= try
    printf 'Reply with the single word READY and nothing else.\n' > "$priv/selftest.prompt"
    for try in 1 2; do
      second "$d" 180 low "$priv/selftest.prompt" "$priv/selftest.json" "$priv/selftest.err"; rc=$?
      line=$(judge "$rc" "$priv/selftest.json" "$priv/selftest.err" "$priv/selftest.out") || line=
      [ -n "$line" ] || line="fail the answer could not be read (exit $rc)"
      case "$line" in ok\ *) break ;; esac
      [ "$try" = 2 ] || sleep 30
    done
    rm -f "$priv"/selftest.*
    case "$line" in
      ok\ *) line=${line#ok }; line=${line#findings 0 }
             say "the second session works (test at the start: $MODEL answered after $((SECONDS - t0)) s; $line)"
             echo "ok after $((SECONDS - t0)) s, $MODEL: $line" > "$own/selftest" ;;
      *) say "THE CHECK DOES NOT WORK on this machine. Test of the second session at the start, $MODEL, two tries, $((SECONDS - t0)) s: ${line#fail }"
         echo "::warning::tc-worker: THE CHECK BEFORE FILING DOES NOT WORK on this machine: ${line#fail }"
         echo "FAILED after $((SECONDS - t0)) s, $MODEL: ${line#fail }" > "$own/selftest" ;;
    esac
  }
  answer() {  # <key> <status line> [<out file>]: the answer of a request, visible to the author's side all at once
    local a="$ans/.$1.$$"; rm -rf "$a"; mkdir -p "$a" || return 0
    [ -z "${3:-}" ] || [ ! -s "$3" ] || cp "$3" "$a/out.txt"
    printf '%s\n' "$2" > "$a/status"; mv "$a" "$ans/$1" 2>/dev/null || rm -rf "$a"
  }
  handle() {  # <key>: one request, taken from check/run/<key>
    local key=$1 r="$run/$1" t0=$SECONDS p="$priv/$1" size dir real= why= line rc x
    mkdir -p "$p"
    if [ -L "$r/prompt.txt" ] || [ ! -f "$r/prompt.txt" ]; then why="no prompt file"
    else
      head -c $((MAXP + 1)) "$r/prompt.txt" > "$p/prompt.txt" 2>/dev/null; size=$(wc -c < "$p/prompt.txt" | tr -d ' ')
      if [ "${size:-0}" = 0 ]; then why="the prompt is empty"; elif [ "$size" -gt "$MAXP" ]; then why="the prompt is larger than $((MAXP / 1000)) kB"; fi
    fi
    if [ -z "$why" ]; then
      if [ -L "$r/dir.txt" ] || [ ! -f "$r/dir.txt" ]; then why="no folder named"
      else
        dir=$(head -c 4100 "$r/dir.txt" | head -1)
        case "$dir" in /*) real=$(realpath -e -- "$dir" 2>/dev/null) || real= ;; esac
        if [ -z "$real" ] || [ ! -d "$real" ] || [ ! -e "$real/.git" ]; then why="the folder named is not a checkout"; real=
        else why="the folder named is not below the checkouts of this machine"
          for x in "${roots[@]}"; do case "$real" in "$x"/*) why= ;; esac; done
        fi
      fi
    fi
    rm -rf "$r"
    if [ -n "$why" ]; then line="fail refused: $why"
    else
      say "request $key: $size bytes; the second session ($MODEL, effort $EFFORT, at most $LIMIT s) starts"
      second "$real" "$LIMIT" "$EFFORT" "$p/prompt.txt" "$p/answer.json" "$p/err.txt"; rc=$?
      line=$(judge "$rc" "$p/answer.json" "$p/err.txt" "$p/out.txt") || line=
      [ -n "$line" ] || line="fail the answer could not be read (exit $rc)"
    fi
    answer "$key" "$line" "$p/out.txt"; rm -rf "$p"
    case "$line" in
      ok\ *) say "request $key: answer after $((SECONDS - t0)) s; ${line#ok }" ;;
      *) say "request $key: NO ANSWER after $((SECONDS - t0)) s: ${line#fail }" ;;
    esac
  }

  if [ "$mode" = test ]; then selftest; rm -rf "$priv"; priv=; return 0; fi      # its result is read at the end of this file
  # everything this loop starts is in one group of its own, so that its end can end all of it
  [ "$(ps -o pgid= -p $$ 2>/dev/null | tr -d ' ')" != "$$" ] || lead=1
  trap 'trap "" TERM; rm -f "$own/alive"; if [ -n "$lead" ]; then kill -TERM 0 2>/dev/null; else kill $(jobs -rp) 2>/dev/null; fi; [ -z "$priv" ] || rm -rf "$priv"' EXIT
  trap 'exit 0' HUP INT TERM
  if [ "$CHECK_ENGINE" = grok ]; then
    say "the starter of the second sessions runs ($MODEL, effort $EFFORT, at most $LIMIT s a check; tools: $tools; key file of this step present: $([ -r "$grok_key" ] && echo yes || echo no))"
  else
  say "the starter of the second sessions runs ($MODEL, effort $EFFORT, at most $LIMIT s a check; tools: $tools; login variable of this step set: $([ -n "${CLAUDE_CODE_OAUTH_TOKEN:-}" ] && echo yes || echo no))"
  fi
  local taken=0 key r
  date +%s > "$own/alive"
  selftest &
  while kill -0 "$follow" 2>/dev/null; do
    date +%s > "$own/alive.new" 2>/dev/null && mv -f "$own/alive.new" "$own/alive" 2>/dev/null
    for r in "$req"/*/; do
      [ -d "$r" ] || continue; key=$(basename "$r")
      [[ $key =~ ^[0-9a-f]{16}$ ]] && [ ! -L "$req/$key" ] || continue
      if [ -e "$ans/$key" ] || [ -e "$run/$key" ]; then rm -rf "$req/$key"; continue; fi   # once per key
      if [ "$taken" -ge "$MAXREQ" ]; then rm -rf "$req/$key"; answer "$key" "fail refused: more than $MAXREQ requests on this machine"; say "request $key: refused, more than $MAXREQ requests on this machine"; continue; fi
      [ "$(jobs -rp | wc -l)" -lt 3 ] || continue                                           # it waits for a free place
      mv "$req/$key" "$run/$key" 2>/dev/null || continue
      taken=$((taken + 1)); handle "$key" &
    done
    sleep 2
  done
  return 0
}
# the loop runs in a group of its own where the system allows it (see the trap above)
if [ "${1:-}" != --summary ] && [ "${1:-}" != --test ] && [ -z "${FRESH_CHECK_LOOP_GROUP:-}" ] && command -v setsid >/dev/null 2>&1 && [ -f "$0" ]; then
  export FRESH_CHECK_LOOP_GROUP=1; exec setsid bash "$0" "$@"
fi
main "$@"
if [ "${1:-}" = --test ]; then   # the result of the test is kept apart from the loop's own later test (check/loop/early); exit 1 unless it says ok
  mv -f "${own:-/nowhere}/selftest" "${own:-/nowhere}/early" 2>/dev/null
  r=$(head -c 700 "${own:-/nowhere}/early" 2>/dev/null | head -1 | tr -d '\000-\037\177' | sed -E 's/sk-ant-[A-Za-z0-9_-]+/***/g' | cut -c1-600)
  case "$r" in ok\ *) exit 0 ;; esac
  echo "::error::tc-worker: THE CHECK BEFORE FILING DOES NOT WORK on this machine; the job ends here, before any proof work: ${r:-the test gave no result}"
  exit 1
fi
exit 0
