#!/usr/bin/env bash
# test stub, not the real program: answers by the word in $STUB/mode and notes how it was called
S=${STUB:?}
if [ "${1:-}" = --help ]; then echo "  --tools <tools...>   the built-in tools"; exit 0; fi
in=$(cat)
# the loop's test at the start is kept apart: it always fails here (no login), and it is not counted with the requests
if printf '%s' "$in" | grep -q 'single word READY'; then
  printf '%s\n' "$PWD :: $*" >> "$S/calls-selftest"
  printf '%s' '{"type":"result","is_error":true,"num_turns":1,"result":"Not logged in · Please run /login"}'; exit 1
fi
printf '%s\n' "$PWD :: $*" >> "$S/calls"; printf '%s\n' "$in" > "$S/last-stdin"
case "$(cat "$S/mode" 2>/dev/null)" in
  ok) printf '%s' '{"type":"result","is_error":false,"num_turns":7,"total_cost_usd":0.4231,"usage":{"input_tokens":10,"cache_creation_input_tokens":2000,"cache_read_input_tokens":30000,"output_tokens":900},"result":"FINDING 1 [api] Toy.lean: add_zero_toy\n  what: it repeats Nat.add_zero; key sk-ant-oat01-ABCDEFGHIJKLMNOP1234567890 seen\n  evidence: Nat.add_zero\n  fix: delete it"}'; exit 0 ;;
  auth) printf '%s' '{"type":"result","is_error":true,"num_turns":1,"result":"Not logged in · Please run /login"}'; exit 1 ;;
  leak) echo "fatal: token sk-ant-oat01-ABCDEFGHIJKLMNOP1234567890 rejected for someone@example.com, request id req_011CABCDEFGHIJKLMNOPQRSTUVWXYZ0123" >&2; exit 3 ;;
  slow) sleep 30; exit 0 ;;
  *) exit 9 ;;
esac
