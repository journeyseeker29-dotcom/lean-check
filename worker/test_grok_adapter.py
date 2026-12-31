#!/usr/bin/env python3
"""Offline adapter tests with a fake cursor-agent; no API usage."""
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
ADAPTER = ROOT / "worker" / "grok-adapter.py"
sys.path.insert(0, sys.argv[1])
import tauceti_worker as tc
from tauceti_worker.agents import classify_agent_failure
from tauceti_worker.transcript import AgentTranscriptRenderer

TAIL = [
    "-m", "grok-4.7", "--output-format", "streaming-json",
    "--permission-mode", "bypassPermissions", "--sandbox", "off",
    "--no-memory", "--verbatim", "--reasoning-effort", "high",
]
KEY = "test-only-key-value"


def render(out):
    r = AgentTranscriptRenderer("grok")
    rendered = "".join(r.render_line(line + "\n") or "" for line in out.splitlines())
    return r, rendered


FAKE = r'''#!/usr/bin/env python3
import json, os, signal, sys, time
from pathlib import Path
a = sys.argv[1:]
expected = ["-p", "--force", "--trust", "--model", "grok-4.7-high", "--output-format", "stream-json", "--api-key-file"]
assert a[:len(expected)] == expected, a
rest = a[len(expected)+1:]
prompt = rest[1] if rest else sys.stdin.read()
Path(os.environ["TEST_CAPTURE"]).write_text(json.dumps({
    "prompt": prompt, "cwd": os.getcwd(),
    "xai": "XAI_API_KEY" in os.environ,
    "secret_env": any(v == "test-only-key-value" for v in os.environ.values()),
    "key_in_argv": any("test-only-key-value" in x for x in a),
    "key_file": a[len(expected)],
}))
mode = os.environ.get("TEST_MODE", "ok")
if mode in ("SIGTERM", "SIGINT", "SIGHUP"):
    sig = getattr(signal, mode)
    def stop(n, _):
        Path(os.environ["TEST_SIGNAL"]).write_text(str(n))
        signal.signal(n, signal.SIG_DFL)
        os.kill(os.getpid(), n)
    signal.signal(sig, stop)
    Path(os.environ["TEST_READY"]).touch()
    time.sleep(20)
    sys.exit(9)
if mode == "auth":
    print("Authentication required. Please run 'agent login' to authenticate.", file=sys.stderr)
    sys.exit(1)
if mode == "limit":
    print(json.dumps({"type":"system","subtype":"init","session_id":"s"}), flush=True)
    print(json.dumps({"type":"result","subtype":"error","is_error":True,"result":"You've hit your usage limit."}), flush=True)
    sys.exit(3)
if mode == "rate":
    print("Error: too many requests (429)", file=sys.stderr)
    sys.exit(1)
if mode == "exit":
    print("Error: something went wrong test-only-key-value person@example.com", file=sys.stderr)
    sys.exit(17)
if mode == "missing":
    sys.exit(0)
if mode == "stream":
    print(json.dumps({"type":"assistant","message":{"content":[{"type":"text","text":"first"}]}}), flush=True)
    deadline = time.time() + 10
    while not Path(os.environ["TEST_READY"]).exists() and time.time() < deadline:
        time.sleep(0.05)
    if not Path(os.environ["TEST_READY"]).exists():
        sys.exit(8)
    print(json.dumps({"type":"result","subtype":"success","is_error":False,"result":"first"}), flush=True)
    sys.exit(0)
sys.stdout.write(Path(os.environ["TEST_FIXTURE"]).read_text())
'''


def main():
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        work = t / "work"
        work.mkdir()
        key = t / "key"
        key.write_text(KEY + "\n")
        key.chmod(0o600)
        fake = t / "cursor-agent"
        fake.write_text(FAKE)
        fake.chmod(0o755)
        capture = t / "capture.json"
        (t / "home").mkdir()
        env = dict(os.environ)
        env.update({
            "XAI_API_KEY": "unused-plan-key",
            "CURSOR_API_KEY": KEY,
            "TEST_CAPTURE": str(capture),
            "TEST_FIXTURE": str(ROOT / "worker" / "grok-recorded.jsonl"),
            "TEST_SIGNAL": str(t / "signal"),
            "TEST_READY": str(t / "ready"),
            "HOME": str(t / "home"),
        })
        env.pop("CLAUDE_CONFIG_DIR", None)

        def base(extra=()):
            return [sys.executable, "-I", str(ADAPTER), "--cursor-agent", str(fake),
                    "--api-key-file", str(key), *extra]

        def command(*args, extra=()):
            return [*base(extra), *args, *TAIL]

        def run(args, mode="ok", extra=()):
            return subprocess.run(command(*args, extra=extra), cwd=work,
                                  env=dict(env, TEST_MODE=mode),
                                  text=True, capture_output=True, timeout=15)

        prompt = "hello\nUnicode: λ\n- end"
        p = run(("-p", prompt))
        assert p.returncode == 0, (p.returncode, p.stdout, p.stderr)
        events = [json.loads(x) for x in p.stdout.splitlines()]
        assert [e["type"] for e in events] == [
            "available_commands", "session_started", "thought", "thought", "tool_call",
            "tool_call_update", "text", "text", "usage", "end"], events
        r, rendered = render(p.stdout)
        rendered += r.finish(p.returncode)
        assert r._grok_completed and not r.terminal_failure_text, rendered
        assert "[thinking]\nChecking the file." in rendered, rendered
        assert "[tool read]" in rendered and "README.md" in rendered, rendered
        assert rendered.count("Fixed the proof.") == 1, rendered
        assert "private prompt" not in p.stdout and "private tool result" not in p.stdout
        assert r.usage == {
            "input_tokens": 100, "output_tokens": 25, "cache_read_input_tokens": 50,
            "cache_creation_input_tokens": 3, "reasoning_output_tokens": 7}, r.usage
        c = json.loads(capture.read_text())
        assert c == {"prompt": prompt, "cwd": str(work), "xai": False,
                     "secret_env": False, "key_in_argv": False, "key_file": str(key)}, c
        print("ok: recorded events, official worker renderer, environment, working directory")

        old = dict(os.environ)
        try:
            os.environ.update({
                "XAI_API_KEY": "unused-plan-key",
                "TAUCETI_GROK_HOME": str(t / "grok-home"),
                "TAUCETI_GROK_CMD": shlex.join(base()),
            })
            argv, worker_env = tc.host_agent_argv("official prompt", "grok")
            q = subprocess.run(argv, cwd=work, env={**worker_env, **{
                k: v for k, v in env.items() if k.startswith("TEST_")}},
                text=True, capture_output=True, timeout=15)
            assert q.returncode == 0, (q.stdout, q.stderr)
            assert json.loads(capture.read_text())["prompt"] == "official prompt"
            print("ok: arguments and environment produced by the official worker")
        finally:
            os.environ.clear()
            os.environ.update(old)

        long_prompt = ("whole prompt λ\n" * 10000) + "THE END\r\nline"
        pf = t / "prompt.md"
        pf.write_bytes(long_prompt.encode())
        p = run(("--prompt-file", str(pf)))
        assert p.returncode == 0, p.stderr
        assert json.loads(capture.read_text())["prompt"] == long_prompt
        p = run(("-p", "--starts-with-dash"))
        assert p.returncode == 0 and json.loads(capture.read_text())["prompt"] == "--starts-with-dash"
        print("ok: complete prompt files and prompts beginning with a dash")

        notes = t / "home" / ".claude"
        notes.mkdir()
        (notes / "CLAUDE.md").write_text("repair note")
        p = run(("-p", "original"), extra=("--worker-notes",))
        assert p.returncode == 0
        assert json.loads(capture.read_text())["prompt"] == "original\n\nYour shell tool ends every command after 30 seconds unless you give timeout (ms).\n\nrepair note"
        p = run(("-p", "original"))
        assert json.loads(capture.read_text())["prompt"] == "original"
        print("ok: optional repair notes")

        for mode, code, expected in (
            ("auth", 1, "Failed to authenticate. API Error: 401 Invalid authentication credentials"),
            ("limit", 3, "You have hit your usage limit."),
            ("rate", 1, "You\u2019ve hit the rate limit for your plan."),
            ("exit", 17, "Error: something went wrong *** ***"),
            ("missing", 1, "cursor-agent exited without a final result"),
        ):
            p = run(("-p", "x"), mode=mode)
            assert p.returncode == code, (mode, p.returncode, p.stdout, p.stderr)
            assert KEY not in p.stdout + p.stderr and "person@example.com" not in p.stdout + p.stderr
            r, rendered = render(p.stdout)
            assert r.terminal_failure_text == expected, (mode, r.terminal_failure_text, rendered)
            if mode == "limit":
                assert classify_agent_failure(expected) == "provider subscription limit reached"
            elif mode == "rate":
                assert classify_agent_failure(expected) == "provider rate limited or overloaded"
            elif mode == "auth":
                assert classify_agent_failure(expected) is None
        key.chmod(0o644)
        p = run(("-p", "x"))
        assert p.returncode == 1 and "Failed to authenticate" in p.stdout
        key.chmod(0o600)
        bad = subprocess.run(command("-p", "x") + ["--unknown"], env=env, cwd=work,
                             text=True, capture_output=True, timeout=10)
        assert bad.returncode == 2
        print("ok: errors, redaction, exit codes, key permissions")

        for name in ("SIGTERM", "SIGINT", "SIGHUP"):
            (t / "ready").unlink(missing_ok=True)
            (t / "signal").unlink(missing_ok=True)
            proc = subprocess.Popen(command("-p", "x"), cwd=work,
                                    env=dict(env, TEST_MODE=name),
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                deadline = time.time() + 10
                while not (t / "ready").exists() and time.time() < deadline:
                    time.sleep(0.05)
                assert (t / "ready").exists()
                sig = getattr(signal, name)
                proc.send_signal(sig)
                out, err = proc.communicate(timeout=10)
                assert proc.returncode == -sig, (name, proc.returncode, out, err)
                assert (t / "signal").read_text() == str(int(sig))
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)
        print("ok: signal forwarding")

        (t / "ready").unlink(missing_ok=True)
        proc = subprocess.Popen(command("-p", "x"), cwd=work, env=dict(env, TEST_MODE="stream"),
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            first = proc.stdout.readline()
            assert json.loads(first) == {"type": "text", "data": "first"}
            assert proc.poll() is None
            (t / "ready").touch()
            proc.communicate(timeout=10)
            assert proc.returncode == 0
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
        print("ok: line-by-line streaming")
        check_handover(t)
        check_background(t)
        check_long_waits()
        check_size_and_rounds(t)
        check_workflow(t)
    print("all offline tests passed")


def check_frugal(t, setup, base_env, script):
    expected_note = (
        "Every call resends this whole conversation, so calls are what costs. Aim at 70 calls for the whole task. "
        "1. Reading budget: at most 25 reading or search calls before your first complete draft and 60 in the whole task; in every answer at most 4 calls; every search limited to the needed lines (rg -n -m 20), every read to at most 120 lines. Pick the target from the first list you see that fits; do not survey the project. Look up a name only when you are about to use it. "
        "2. Think the proof through and write complete files, not one lemma per call. "
        "3. After a build read ALL errors, think about all of them, and correct all of them together; put the edits and the next build into ONE shell command "
        "(a small script for the edits, then lake build ... 2>&1 | tail -n 60). "
        "Never build after a single small change while other errors are known. "
        "4. Never start a build while one is running, and never kill one to restart it with a small change. "
        "5. If the same error survives three corrections, stop editing: print the goal once, think, choose another route. "
        "6. No call only to look at the state, to wait briefly or to re-read what you have just written. "
        "Quality, checks and the rules above stay exactly as they are."
        " Long commands: in the shell call set timeout (ms) to 1200000 for fresh-check.sh and to 900000 for lake build, so that the call waits for the command to finish; never poll a running command, and never end it early. For the final verification of the worker (the long command that starts with set -o pipefail and runs tauceti-local-checks verify from tauceti_worker, or tauceti-verify, taking 10-30 min) and for a full lake build without targets, set timeout (ms) to 5400000; if it returned early, wait for the running one, never start a second. If a call of fresh-check.sh ends before its answer, run it again: it waits for the answer of the same request. Do not file the pull request while the answer of the check is outstanding."
    )
    d = t / "frugal"
    d.mkdir()
    home = t / "home"
    capture = d / "capture.json"
    fixture = d / "stream.jsonl"
    marker = "cat > \"$RUNNER_TEMP/follow.py\" <<'PY'\n"
    body = script[script.index(marker) + len(marker):]
    body = body[:body.index("\ntry:\n    main()\n")]
    inspect = "import json,os; print(json.dumps({k:os.environ.get(k) for k in ['TAUCETI_GROK_CMD','TC_GROK_PROOF_NOTES']}))"

    def configured(kind, engine="grok"):
        temp = d / (kind + "-" + engine)
        temp.mkdir()
        env = dict(base_env, KIND=kind, ENGINE=engine, RUNNER_TEMP=str(temp))
        env.pop("TAUCETI_GROK_CMD", None)
        q = subprocess.run(["bash", "-e", "-c", setup + "\npython3 -I -c " + shlex.quote(inspect)],
                           env=env, text=True, capture_output=True, timeout=10)
        assert q.returncode == 0, q.stderr
        data = json.loads(q.stdout)
        assert data["TC_GROK_PROOF_NOTES"] is None, data
        return shlex.split(data["TAUCETI_GROK_CMD"]) if data["TAUCETI_GROK_CMD"] else []

    def session(options, stream, prompt_args, key):
        fixture.write_text(stream)
        options = list(options)
        # Replace only the installed paths; keep the options generated by the workflow.
        options[2] = str(ADAPTER)
        options[options.index("--cursor-agent") + 1] = str(t / "cursor-agent")
        options[options.index("--api-key-file") + 1] = str(key)
        env = dict(base_env, HOME=str(home), TEST_CAPTURE=str(capture), TEST_FIXTURE=str(fixture), TEST_MODE="ok")
        env.pop("CLAUDE_CONFIG_DIR", None)
        before = time.monotonic()
        p = subprocess.run([sys.executable, *options[1:], *prompt_args, *TAIL], cwd=t / "work",
                           env=env, text=True, capture_output=True, timeout=15)
        after = time.monotonic()
        summaries = [l for l in p.stderr.splitlines() if l.startswith("grok-adapter summary:")]
        assert len(summaries) == 1, (p.stdout, p.stderr)
        m = re.fullmatch(r"grok-adapter summary: tool_calls=(\d+) new/cached/out=(\d+)/(\d+)/(\d+) minutes=(\d+\.\d+) rounds=(\d+) reading_calls=(\d+) calls_before_first_edit=(\d+) conversation_tokens=(\d+) sessions=(\d+) unknown=(\d+) estimate=(\d+)", summaries[0])
        assert m, summaries
        assert 0 <= float(m.group(5)) <= (after - before) / 60 + 0.01, summaries
        # Other diagnostics are allowed only for existing failures; this successful summary contains no content.
        assert KEY not in p.stdout + p.stderr
        return p, tuple(int(m.group(i)) for i in range(1, 5)), summaries[0]

    stream = (ROOT / "worker/grok-frugal-synthetic.jsonl").read_text()
    key = t / "key"

    author = configured("roadmap")
    assert author[-2:] == ["--proof-notes", expected_note], author
    assert "--worker-notes" not in author, author
    p, counts, summary = session(author, stream, ("-p", "author prompt"), str(key))
    assert p.returncode == 0, (p.stdout, p.stderr)
    assert json.loads(capture.read_text())["prompt"] == "author prompt\n\nYour shell tool ends every command after 30 seconds unless you give timeout (ms).\n\n" + expected_note
    err_lines = p.stderr.strip().splitlines()
    assert err_lines[-1] == summary and all(l.startswith("grok-adapter session ") for l in err_lines[:-1]), p.stderr
    assert len(err_lines) == 2 and " usage=51/900/24 " in err_lines[0] and "sessions=1 unknown=0 " in summary, p.stderr
    assert counts == (3, 11 + 7 + 13 + 2 + 17 + 1, 200 + 300 + 400, 5 + 19), counts
    extra = re.search(r" rounds=(\d+) reading_calls=(\d+) calls_before_first_edit=(\d+) conversation_tokens=(\d+) sessions=", summary)
    # read, shell, grep: three rounds; read and grep are reading calls; no edit, so all three come before the first edit.
    assert extra and tuple(int(v) for v in extra.groups()[:3]) == (3, 2, 3), summary
    assert int(extra.group(4)) > 0, summary

    repair_budget = (
        "Aim at 25 calls for the whole repair. Read the review once and only the files it names; "
        "at most 12 reading or search calls; plan the answer to ALL findings, then one pass of edits, "
        "one build, one correction pass, the final verification once."
    )
    expected_repair = (
        "Every call resends this whole conversation, so calls are what costs. " + repair_budget +
        " In every answer at most 4 calls; every search limited to the needed lines (rg -n -m 20), "
        "every read to at most 120 lines. Look up a name only when you are about to use it. "
        "1. Think the proof through"
        + expected_note.split("2. Think the proof through", 1)[1]
        .replace(" 3. After a build", " 2. After a build")
        .replace(" 4. Never start a build", " 3. Never start a build")
        .replace(" 5. If the same error", " 4. If the same error")
        .replace(" 6. No call only", " 5. No call only")
    )
    repair = configured("fix")
    assert repair[-3:] == ["--worker-notes", "--proof-notes", expected_note], repair
    pf = d / "prompt.md"
    pf.write_text("repair prompt")
    p, repair_counts, _ = session(repair, stream, ("--prompt-file", str(pf)), str(key))
    assert p.returncode == 0, (p.stdout, p.stderr)
    repair_prompt = json.loads(capture.read_text())["prompt"]
    assert repair_prompt == "repair prompt\n\nYour shell tool ends every command after 30 seconds unless you give timeout (ms).\n\nrepair note\n\n" + expected_repair, repair_prompt
    assert repair_budget in repair_prompt
    for proof_budget in ("Aim at 70 calls", "at most 25 reading or search calls", "60 in the whole task"):
        assert proof_budget not in repair_prompt, repair_prompt
    assert repair_counts == counts

    p, _, _ = session(author, stream, ("-p", "author prompt"), str(key))
    assert p.returncode == 0, (p.stdout, p.stderr)
    author_prompt = json.loads(capture.read_text())["prompt"]
    assert author_prompt == "author prompt\n\nYour shell tool ends every command after 30 seconds unless you give timeout (ms).\n\n" + expected_note, author_prompt
    assert repair_budget not in author_prompt

    assert re.findall(r"(?:^| )(\d+)\. (?=[A-Z])", repair_prompt.split("repair note\n\n", 1)[1]) == ["1", "2", "3", "4", "5"], repair_prompt
    assert re.findall(r"(?:^| )(\d+)\. (?=[A-Z])", expected_note) == ["1", "2", "3", "4", "5", "6"]

    lane_start = script.index("lane() {")
    lane_code = script[lane_start:script.index("lanefree() {", lane_start)]
    capture_round = "import json,os,sys; open(os.environ['TEST_ROUNDS'], 'a').write(json.dumps({'area':sys.argv[1],'kind':os.environ['KIND'],'cmd':os.environ.get('TAUCETI_GROK_CMD')}) + '\\n')"
    mocks = r"""
set +e
HOME="$RUNNER_TEMP/home"; mkdir -p "$HOME"
SECOND=other DRY=false AGAIN=0
lanetmp() { :; }
seedstore() { :; }
du() { :; }
df() { echo 100000; }
# refill runs in a command substitution, so keep its counter in a file.
refill() { echo x >> "$RUNNER_TEMP/refilled"; c=$(wc -l < "$RUNNER_TEMP/refilled"); if [ "$c" -le 2 ]; then echo "$c"; fi; }
"""
    mocks += "round() { python3 -I -c " + shlex.quote(capture_round) + ' "$1"; }\n'

    def switched(kind, engine="grok"):
        temp = d / ("switch-" + kind + "-" + engine)
        temp.mkdir()
        rounds = temp / "rounds.jsonl"
        env = dict(base_env, KIND=kind, ENGINE=engine, RUNNER_TEMP=str(temp), TEST_ROUNDS=str(rounds))
        env.pop("TAUCETI_GROK_CMD", None)
        start = "any1" if kind == "roadmap" else "fix3"
        q = subprocess.run(["bash", "-e", "-c", setup + "\n" + mocks + lane_code + "\nlane " + start + " 1"],
                           env=env, text=True, capture_output=True, timeout=10)
        assert q.returncode == 0, (q.stdout, q.stderr)
        return [json.loads(line) for line in rounds.read_text().splitlines()]

    def without_key_path(cmd):
        # Each test run has its own RUNNER_TEMP; every other argument must be identical.
        result = list(shlex.split(cmd) if isinstance(cmd, str) else cmd)
        i = result.index("--api-key-file") + 1
        assert result[i].endswith("/tc-grok-auth/key"), result[i]
        result[i] = "tc-grok-auth/key"
        return result

    records = switched("roadmap")
    assert [(r["area"], r["kind"]) for r in records] == [("any1", "roadmap"), ("fix1", "fix"), ("fix2", "fix")], records
    assert without_key_path(records[0]["cmd"]) == without_key_path(author), records
    for record in records[1:]:
        switched_cmd = shlex.split(record["cmd"])
        assert without_key_path(switched_cmd) == without_key_path(repair), switched_cmd
        assert switched_cmd.count("--worker-notes") == 1, switched_cmd
        p, _, _ = session(switched_cmd, stream, ("--prompt-file", str(pf)), str(key))
        assert p.returncode == 0, (p.stdout, p.stderr)
        switched_prompt = json.loads(capture.read_text())["prompt"]
        assert switched_prompt == repair_prompt, switched_prompt
        assert repair_budget in switched_prompt and "Aim at 70 calls" not in switched_prompt, switched_prompt
    direct = switched("fix")
    assert direct and all(r["kind"] == "fix" and without_key_path(r["cmd"]) == without_key_path(records[1]["cmd"]) for r in direct), direct
    other_engine = switched("roadmap", "claude")
    assert [r["kind"] for r in other_engine] == ["roadmap", "fix", "fix"], other_engine
    assert all(r["cmd"] is None for r in other_engine), other_engine
    print("ok: repair note numbering and proof lane switching to repair")

    assert configured("roadmap", "claude") == []
    assert configured("fix", "claude") == []

    # The official worker merges stderr into its transcript; the live view must show the summary.
    p, _, summary = session(author, stream, ("-p", "author prompt"), str(key))
    r, rendered = render(p.stdout + summary + "\n")
    rendered += r.finish(p.returncode)
    assert r._grok_completed and not r.terminal_failure_text, rendered
    logs = d / "logs"
    logs.mkdir()
    old_argv, old_home = sys.argv, os.environ.get("HOME")
    try:
        sys.argv = ["follow.py", str(os.getpid()), "subscription", "grok"]
        os.environ["HOME"] = str(home)
        ns = {}
        exec(compile(body, "follow.py", "exec"), ns)
    finally:
        sys.argv = old_argv
        if old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = old_home
    path = logs / "agent-frugal.log"
    path.write_text(rendered)
    shown = "\n".join(ns["Log"](str(path)).poll())
    assert shown.count(summary) == 1, shown

    # The per-session lines are on stderr too; the live view must show them, and only in their numeric form.
    sessions = [x for x in p.stderr.splitlines() if x.startswith("grok-adapter session ")]
    assert sessions, p.stderr
    bad = ["grok-adapter session 1: kind=other calls=1 rounds=1 size_end=1 usage=unknown estimate=1",
           "grok-adapter session 1: kind=work calls=1 rounds=1 size_end=1 usage=unknown estimate=1 extra text"]
    path.write_text(rendered.rstrip("\n") + "\n" + "\n".join(sessions + bad) + "\n")
    shown = "\n".join(ns["Log"](str(path)).poll())
    for line in sessions:
        assert shown.count(line) == 1, (line, shown)
    for line in bad:
        assert line not in shown, (line, shown)

    # Recorded Cursor CLI streams may carry usage only in the final result.
    original = (ROOT / "worker/grok-recorded.jsonl").read_text()
    p, counts, _ = session(author, original, ("-p", "author prompt"), str(key))
    assert p.returncode == 0 and counts == (1, 100 + 3, 50, 25), (counts, p.stderr)

    # An interrupted session still reports the partial sums.
    partial = "".join(stream.splitlines(keepends=True)[:-1])
    p, counts, _ = session(author, partial, ("-p", "author prompt"), str(key))
    assert p.returncode != 0 and counts == (3, 51, 900, 24), (p.returncode, counts, p.stderr)

    # Duplicate or missing note values are rejected.
    for extra in (["--proof-notes", "a", "--proof-notes", "b"], ["--proof-notes"]):
        q = subprocess.run([sys.executable, "-I", str(ADAPTER), "--api-key-file", str(key), *extra,
                            *(["-p", "x", *TAIL] if len(extra) == 4 else [])],
                           text=True, capture_output=True, timeout=10)
        assert q.returncode == 2, (extra, q.returncode, q.stderr)
    print("ok: frugal proof notes for authors and repairs, numeric session summary")


HANDOVER_FAKE = r'''#!/usr/bin/env python3
import copy, json, os, signal, sys, time
from pathlib import Path

d = Path(os.environ["HANDOVER_DIR"])
mode = os.environ["HANDOVER_MODE"]
a = sys.argv[1:]
expected = ["-p", "--force", "--trust", "--model", "grok-4.7-high", "--output-format", "stream-json", "--api-key-file"]
assert a[:len(expected)] == expected, a
rest = a[len(expected)+1:]
resume = None
if rest and rest[0].startswith("--resume="):
    resume = rest.pop(0).split("=", 1)[1]
if rest:
    assert rest[0] == "--" and len(rest) == 2, rest
    prompt = rest[1]
else:
    prompt = sys.stdin.read()

log = d / "calls.jsonl"
previous = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
n = len(previous) + 1
note_prompt = ("write a hand-over note: goal, target and claim, what is done, files, "
               "open errors, next steps, checks already passed; nothing else")
is_note = prompt == note_prompt
sid = resume or ("s%d" % n)
work = Path("progress.txt")
with log.open("a") as f:
    f.write(json.dumps({"n": n, "resume": resume, "prompt": prompt, "note": is_note,
                        "sid": sid, "pid": os.getpid(),
                        "work": work.read_text() if work.exists() else ""}) + "\n")

templates = {}
for raw in Path(os.environ["HANDOVER_FIXTURE"]).read_text().splitlines():
    e = json.loads(raw)
    k = e["type"] + (":" + e["subtype"] if e["type"] == "tool_call" else "")
    templates.setdefault(k, e)

def emit(k, **changes):
    e = copy.deepcopy(templates.get(k, {"type": k}))
    e["session_id"] = sid
    for key, value in changes.items():
        e[key] = value
    print(json.dumps(e), flush=True)

def tool(cid, size=None):
    if size is None:
        emit("tool_call:started", call_id=cid,
             tool_call={"readToolCall": {"args": {"path": "progress.txt"}}})
    else:
        emit("tool_call:completed", call_id=cid,
             tool_call={"readToolCall": {"args": {"path": "progress.txt"},
                                         "result": {"success": {"content": "x" * size}}}})

def record_usage():
    emit("usage", usage={"inputTokens": 10*n, "outputTokens": n,
                         "cacheReadTokens": 100*n, "cacheWriteTokens": 2})

def echo():
    emit("system", subtype="init")
    emit("user", message={"role": "user", "content": [{"type": "text", "text": prompt}]})

def finish(text):
    emit("result", subtype="success", is_error=False, result=text,
         usage={"inputTokens": 10*n, "outputTokens": n,
                "cacheReadTokens": 100*n, "cacheWriteTokens": 2})
    sys.exit(0)

def wait(seconds=12):
    end = time.time() + seconds
    while time.time() < end:
        time.sleep(0.05)
    sys.exit(9)

def stopped(sig, _frame):
    if (d / "parallel-open").exists():
        (d / "violation").write_text("stopped while a tool was running")
    if mode == "save-on-signal":
        with work.open("a") as f:
            f.write("saved on SIGTERM\n")
            f.flush()
            os.fsync(f.fileno())
    (d / "stopped").write_text(str(sig))
    signal.signal(sig, signal.SIG_DFL)
    os.kill(os.getpid(), sig)

signal.signal(signal.SIGTERM, stopped)
echo()

if is_note:
    assert resume, "hand-over must resume the old session"
    record_usage()
    if mode == "signal-note":
        with work.open("a") as f:
            f.write("work during note\n")
        (d / "ready").touch()
        wait()
    if mode == "note-limit":
        emit("result", subtype="error", is_error=True, result="You've hit your usage limit.")
        sys.exit(3)
    if mode == "note-failed":
        print("hand-over failed", file=sys.stderr)
        # Even a returned partial note must not replace the old session after a failure.
        finish_error = {"type": "result", "subtype": "error", "is_error": True,
                        "result": "partial note", "session_id": sid}
        print(json.dumps(finish_error), flush=True)
        sys.exit(4)
    if mode == "note-empty":
        finish("")
    if mode == "note-whitespace":
        finish("  \n ")
    note = "Hand-over from " + sid + ": preserve the existing proof and check."
    emit("assistant", message={"role": "assistant", "content": [{"type": "text", "text": note}]})
    finish(note)

with work.open("a") as f:
    f.write("work %d\n" % n)
record_usage()

if mode == "note-limit" and n == 3:
    assert resume == "s1"
    print("Error: too many requests (429)", file=sys.stderr)
    sys.exit(1)

if mode == "limit" and n == 3:
    tool("same")
    tool("same", 20)
    emit("result", subtype="error", is_error=True, result="You've hit your usage limit.")
    sys.exit(3)

if mode == "limit-before" and n == 1:
    tool("same")
    tool("same", 20)
    emit("error", message="You've hit your usage limit.")
    tool("large")
    tool("large", 450000)
    sys.exit(3)

if mode in ("signal-tool", "save-on-signal") and n == 3:
    tool("running-a")
    tool("running-b")
    tool("running-a", 450000)  # running-b is still active
    (d / "ready").touch()
    wait()

if mode.startswith("note-") and n == 3:
    assert resume == "s1", (mode, resume)
    tool("same")
    tool("same", 100)
    emit("assistant", message={"role": "assistant", "content": [{"type": "text", "text": "Continued old session."}]})
    finish("Continued old session.")

if mode == "signal-note" or mode in ("signal-tool", "save-on-signal", "limit"):
    grow = n == 1
elif mode.startswith("note-"):
    grow = n == 1
else:
    grow = n in (1, 3)

if grow:
    # Below the threshold: the echoed prompt must not cause an early hand-over.
    tool("small")
    tool("small", 1000)
    time.sleep(0.05)
    tool("same")
    tool("parallel")
    (d / "parallel-open").touch()
    tool("same", 440001)
    time.sleep(0.2)
    work_before = work.read_text()
    with work.open("a") as f:
        f.write("parallel tool finished\n")
    (d / "parallel-open").unlink()
    tool("parallel", 10)
    wait()

emit("assistant", message={"role": "assistant", "content": [{"type": "text", "text": "Done."}]})
finish("Done.")
'''


def check_handover(t):
    root = t / "handover"
    root.mkdir()
    fake = root / "cursor-agent"
    fake.write_text(HANDOVER_FAKE)
    fake.chmod(0o755)
    key = t / "key"
    original = "Prove the original target.\nUnicode: λ"
    note_prompt = ("write a hand-over note: goal, target and claim, what is done, files, "
                   "open errors, next steps, checks already passed; nothing else")
    continuation = ("the files in the working copy are yours, go on; do not claim or start again. "
                   "Files listed in the note as read: do not read them again unless you need a line you do not have.")

    def scenario(mode, interrupt=False):
        d = root / mode
        d.mkdir()
        work = d / "work"
        work.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=work, check=True, timeout=10,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        env = dict(os.environ)
        env.update({
            "HANDOVER_DIR": str(d), "HANDOVER_MODE": mode,
            "HANDOVER_FIXTURE": str(ROOT / "worker" / "grok-frugal-synthetic.jsonl"),
            "HOME": str(t / "home"),
        })
        cmd = [sys.executable, "-I", str(ADAPTER), "--cursor-agent", str(fake),
               "--api-key-file", str(key), "-p", original, *TAIL]
        before = time.monotonic()
        proc = subprocess.Popen(cmd, cwd=work, env=env, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                start_new_session=True)
        try:
            if interrupt:
                deadline = time.monotonic() + 10
                while not (d / "ready").exists() and proc.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.05)
                assert (d / "ready").exists(), mode
                # Allow the adapter to read the stream before interrupting it.
                time.sleep(0.1)
                proc.send_signal(signal.SIGTERM)
            out, err = proc.communicate(timeout=20)
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.communicate(timeout=5)
            else:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        after = time.monotonic()
        calls = [json.loads(x) for x in (d / "calls.jsonl").read_text().splitlines()]
        events = [json.loads(x) for x in out.splitlines()]
        types = [e["type"] for e in events]
        detail = (mode, proc.returncode, out, err, [{k: v for k, v in c.items() if k != "prompt"} for c in calls])
        assert not (d / "violation").exists(), detail
        assert (d / "parallel-open").exists() is False, detail
        assert types.count("available_commands") == 1 and types.count("session_started") == 1, detail
        summaries = [x for x in err.splitlines() if x.startswith("grok-adapter summary:")]
        assert len(summaries) == 1, detail
        m = re.fullmatch(r"grok-adapter summary: tool_calls=(\d+) new/cached/out=(\d+)/(\d+)/(\d+) minutes=(\d+\.\d+) rounds=(\d+) reading_calls=(\d+) calls_before_first_edit=(\d+) conversation_tokens=(\d+) sessions=(\d+) unknown=(\d+) estimate=(\d+)", summaries[0])
        assert m, detail
        ns = [c["n"] for c in calls]
        counts = tuple(int(m.group(i)) for i in range(1, 5))
        assert counts[1:] == (sum(10*n + 2 for n in ns), sum(100*n for n in ns), sum(ns)), (counts, detail)
        assert 0 <= float(m.group(5)) <= (after-before)/60 + 0.01, detail
        forwarded_calls = sum(e["type"] == "tool_call" for e in events)
        assert counts[0] == forwarded_calls, (counts, detail)
        saved = (work / "progress.txt").read_text()
        for c in calls:
            if not c["note"]:
                assert "work %d\n" % c["n"] in saved, detail
        assert calls[0]["prompt"] == original and calls[0]["resume"] is None, detail
        assert "Hand-over from" not in out and KEY not in out + err, detail
        for c in calls:
            try:
                os.kill(c["pid"], 0)
            except ProcessLookupError:
                pass
            else:
                # A terminated orphan could briefly remain a zombie.
                statpath = Path("/proc/%d/stat" % c["pid"])
                try:
                    state = statpath.read_text().rsplit(")", 1)[1].split()[0]
                except FileNotFoundError:
                    state = "Z"
                assert state == "Z", (c["pid"], state, detail)
        return proc.returncode, out, err, calls, events, saved, counts, detail

    code, out, err, calls, events, saved, counts, detail = scenario("normal")
    assert code == 0, detail
    normal_result = (code, out, err, calls, events, saved, counts, detail)
    assert len(calls) == 5, detail
    assert [c["resume"] for c in calls] == [None, "s1", None, "s3", None], detail
    assert calls[1]["prompt"] == note_prompt and calls[3]["prompt"] == note_prompt, detail
    for index, sid in ((2, "s1"), (4, "s3")):
        expected = (original + "\n\nHand-over from " + sid
                    + ": preserve the existing proof and check.\n\n" + continuation)
        assert calls[index]["prompt"] == expected, detail
    assert saved.count("parallel tool finished\n") == 2, detail
    assert [e["type"] for e in events].count("end") == 1 and events[-1]["type"] == "end", detail
    assert not any(e["type"] == "error" for e in events), detail
    assert counts[0] == 6, detail
    assert events[-1]["usage"] == {
        "input_tokens": sum(10*n for n in range(1, 6)),
        "output_tokens": sum(range(1, 6)),
        "cache_read_input_tokens": sum(100*n for n in range(1, 6)),
        "cache_creation_input_tokens": 10,
    }, detail
    r, rendered = render(out)
    rendered += r.finish(code)
    assert r._grok_completed and not r.terminal_failure_text, detail
    print("ok: repeated hand-over at idle boundaries, one worker run, summed usage")

    for mode in ("note-failed", "note-empty", "note-whitespace"):
        code, out, err, calls, events, saved, counts, detail = scenario(mode)
        assert code == 0, detail
        assert len(calls) == 3, detail
        assert calls[1]["resume"] == calls[2]["resume"] == "s1", detail
        assert calls[2]["prompt"] == continuation and not calls[2]["note"], detail
        assert "work 1\n" in calls[2]["work"], detail
        assert [e["type"] for e in events].count("end") == 1, detail
        assert not any(e["type"] == "error" for e in events), detail
        r, rendered = render(out)
        rendered += r.finish(code)
        assert r._grok_completed and not r.terminal_failure_text, detail
    print("ok: failed or empty hand-over note resumes the old session")

    for mode, length, exit_code, message in (
        ("limit-before", 1, 3, "You have hit your usage limit."),
        ("limit", 3, 3, "You have hit your usage limit."),
        ("note-limit", 3, 1, "You\u2019ve hit the rate limit for your plan."),
    ):
        code, out, err, calls, events, saved, counts, detail = scenario(mode)
        assert code == exit_code and len(calls) == length, detail
        errors = [e for e in events if e["type"] == "error"]
        assert errors == [{"type": "error", "message": message}], detail
        assert not any(e["type"] == "end" for e in events), detail
        r, rendered = render(out)
        assert r.terminal_failure_text == message, detail
    print("ok: usage and rate limits end the combined run with the mapped error")

    for mode in ("signal-tool", "save-on-signal", "signal-note"):
        code, out, err, calls, events, saved, counts, detail = scenario(mode, interrupt=True)
        assert code == -signal.SIGTERM, detail
        assert len(calls) == (2 if mode == "signal-note" else 3), detail
        assert (root / mode / "stopped").read_text() == str(int(signal.SIGTERM)), detail
        assert "work 1\n" in saved and "parallel tool finished\n" in saved, detail
        if mode == "save-on-signal":
            assert saved.endswith("saved on SIGTERM\n"), detail
        assert not any(e["type"] in ("end", "error") for e in events), detail
    print("ok: SIGTERM during work or hand-over preserves files and starts no further session")

    # Per-session accounting: sessions ended by SIGTERM have no usage, but every session has an estimate.
    code, out, err, calls, events, saved, counts, detail = normal_result
    assert code == 0 and len(calls) == 5, detail
    lines = [x for x in err.splitlines() if x.startswith("grok-adapter session ")]
    assert len(lines) == 5, (lines, detail)
    parsed = []
    for i, line in enumerate(lines, 1):
        m = re.fullmatch(r"grok-adapter session (\d+): kind=(work|note) calls=(\d+) rounds=(\d+)"
                         r" size_end=(\d+) usage=(unknown|\d+/\d+/\d+) estimate=(\d+)", line)
        assert m and int(m.group(1)) == i, (line, detail)
        parsed.append(m.groups())
    assert [g[1] for g in parsed] == ["work", "note", "work", "note", "work"], (lines, detail)
    # This fake reports usage events during the session, so even the sessions ended by SIGTERM
    # (calls 1 and 3) have known usage here; a session without any usage report prints "unknown".
    assert [g[5] for g in parsed] == ["12/100/1", "22/200/2", "32/300/3", "42/400/4", "52/500/5"], (lines, detail)
    note_prompt_chars = len(note_prompt)
    for c, g in zip(calls, parsed):
        assert int(g[3]) >= 1, (lines, detail)
        if g[1] == "note":
            # A note session resumes the old conversation: only the note prompt and the note answer are new.
            answer = len("Hand-over from " + c["sid"] + ": preserve the existing proof and check.")
            assert int(g[6]) == (note_prompt_chars + answer) // 4 + 15500, (lines, detail)
            assert int(g[6]) < int(g[4]) + 15500, (lines, detail)
        else:
            # The estimate is the new (uncached) tokens of the session: its size at the end plus the start.
            assert int(g[6]) == int(g[4]) + 15500, (lines, detail)
    summary = [x for x in err.splitlines() if x.startswith("grok-adapter summary:")][0]
    m = re.search(r" sessions=(\d+) unknown=(\d+) estimate=(\d+)$", summary)
    assert m and (int(m.group(1)), int(m.group(2))) == (5, 0), (summary, detail)
    assert int(m.group(3)) == sum(int(g[6]) for g in parsed), (summary, lines)
    print("ok: per-session calls, rounds, size, usage or unknown, and estimate")


BACKGROUND_FAKE = r"""#!/usr/bin/env python3
import json, os, signal, sys, time
from pathlib import Path

d = Path(os.environ["BG_DIR"])
mode = os.environ["BG_MODE"]
sid = "bg-session"
calls = d / "calls"
n = int(calls.read_text()) + 1 if calls.exists() else 1
calls.write_text(str(n))
prompt = sys.stdin.read() if "--" not in sys.argv else sys.argv[sys.argv.index("--") + 1]

def emit(**e):
    e["session_id"] = sid
    print(json.dumps(e), flush=True)

def stopped(sig, _frame):
    (d / "stopped_at").write_text("finished" if (d / "bg_finished").exists() else "alive")
    signal.signal(sig, signal.SIG_DFL)
    os.kill(os.getpid(), sig)

signal.signal(signal.SIGTERM, stopped)
emit(type="system", subtype="init")
emit(type="user", message={"role": "user", "content": [{"type": "text", "text": prompt}]})
if n > 1:
    # Later sessions (hand-over note or the new conversation) finish at once.
    text = "Hand-over note: the build was moved to the background." if "--resume=" in " ".join(sys.argv) else "Done."
    emit(type="assistant", message={"role": "assistant", "content": [{"type": "text", "text": text}]})
    emit(type="result", subtype="success", is_error=False, result=text,
         usage={"inputTokens": 5, "outputTokens": 1, "cacheReadTokens": 0, "cacheWriteTokens": 0})
    sys.exit(0)

# Recorded shape of a shell call that cursor-agent moved to the background: the completed
# event carries result.success with shellId and backgroundReason, while the command runs on.
emit(type="tool_call", subtype="started", call_id="bg1",
     tool_call={"shellToolCall": {"args": {"command": "lake build TauCeti.Example", "timeout": 30000}}})
emit(type="tool_call", subtype="completed", call_id="bg1",
     tool_call={"shellToolCall": {"args": {"command": "lake build TauCeti.Example", "timeout": 30000},
                                  "result": {"success": {"command": "lake build TauCeti.Example", "workingDirectory": "/tmp/work",
                                                         "exitCode": 0, "shellId": 7, "pid": 4242,
                                                         "msToWait": 30000, "backgroundReason": "TIMEOUT",
                                                         "stdout": "x" * 450000}}}})
# The conversation is now above the hand-over limit. These are boundaries where the adapter
# would otherwise end the session.
for i in range(3):
    time.sleep(0.3)
    emit(type="assistant", message={"role": "assistant", "content": [{"type": "text", "text": "Waiting for the build."}]})
    emit(type="tool_call", subtype="started", call_id="r%d" % i,
         tool_call={"readToolCall": {"args": {"path": "progress.txt"}}})
    emit(type="tool_call", subtype="completed", call_id="r%d" % i,
         tool_call={"readToolCall": {"args": {"path": "progress.txt"}, "result": {"success": {"content": "y" * 100}}}})
if mode == "finish":
    (d / "bg_finished").write_text("1")
    emit(type="system", subtype="task_notification", task_id="7", status="success", title="lake build TauCeti.Example")
    time.sleep(0.3)
    emit(type="assistant", message={"role": "assistant", "content": [{"type": "text", "text": "The build finished."}]})
    time.sleep(3)
    emit(type="result", subtype="success", is_error=False, result="The build finished.",
         usage={"inputTokens": 5, "outputTokens": 1, "cacheReadTokens": 0, "cacheWriteTokens": 0})
    sys.exit(0)
# mode == "alive": the background command never reports its end.
for i in range(40):
    time.sleep(0.5)
    emit(type="assistant", message={"role": "assistant", "content": [{"type": "text", "text": "Still waiting."}]})
sys.exit(9)
"""


def check_background(t):
    root = t / "background"
    root.mkdir()
    fake = root / "cursor-agent"
    fake.write_text(BACKGROUND_FAKE)
    fake.chmod(0o755)
    key = t / "key"
    key.write_text(KEY + "\n")
    key.chmod(0o600)

    def scenario(mode, wait):
        d = root / mode
        d.mkdir()
        env = dict(os.environ, BG_DIR=str(d), BG_MODE=mode, HOME=str(t / "home"),
                   GROK_TEST_BACKGROUND_WAIT=str(wait))
        cmd = [sys.executable, "-I", str(ADAPTER), "--cursor-agent", str(fake),
               "--api-key-file", str(key), "-p", "Prove it.", *TAIL]
        p = subprocess.run(cmd, cwd=d, env=env, text=True, capture_output=True, timeout=60)
        n = int((d / "calls").read_text())
        stopped = (d / "stopped_at").read_text() if (d / "stopped_at").exists() else None
        return p, n, stopped

    p, n, stopped = scenario("finish", 600)
    assert p.returncode == 0, (p.returncode, p.stdout, p.stderr)
    assert stopped == "finished", (stopped, n, p.stderr)
    assert n == 3, (n, p.stderr)  # work, hand-over note, new conversation
    print("ok: no hand-over while a background shell is alive, hand-over after it finished")

    p, n, stopped = scenario("alive", 2)
    assert stopped == "alive", (stopped, n, p.stderr)
    assert n == 3, (n, p.stderr)
    print("ok: a background shell still alive after the wait limit no longer holds the hand-over")


def check_long_waits():
    import contextlib
    import importlib.util
    import io

    workflow = yaml.safe_load((ROOT / ".github/workflows/tc-worker.yml").read_text())
    assert workflow
    sources = {
        "proof notes": (ROOT / ".github/workflows/tc-worker.yml").read_text(),
        "repair notes": (ROOT / "worker/fix-note.md").read_text(),
    }

    overrides = ("GROK_TEST_BACKGROUND_WAIT", "GROK_TEST_HANDOVER_ROUNDS", "GROK_TEST_HANDOVER_TOKENS")
    saved = {k: os.environ.pop(k) for k in overrides if k in os.environ}
    try:
        spec = importlib.util.spec_from_file_location("adapter_long_waits", ADAPTER)
        adapter = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(adapter)
    finally:
        os.environ.update(saved)

    proof = re.search(r"local TC_GROK_PROOF_NOTES='([^']*)'", sources["proof notes"]).group(1)
    sources = {"proof notes": proof, "repair notes": sources["repair notes"],
               "adapter repair text": adapter.repair_notes(proof), "filing guard": adapter.GUARD_BODY}
    for name, text in sources.items():
        assert "2400000" not in text, name
        assert "1200000" in text, name
        if name != "filing guard":
            assert "5400000" in text and "set timeout (ms) to 5400000" in text, name
            assert "900000" in text, name
    for path in (ROOT / ".github/workflows/tc-worker.yml", ROOT / "worker/fix-note.md", ADAPTER):
        assert "2400000" not in path.read_text(), path

    long_commands = [
        'set -o pipefail; "/usr/bin/python3" "/opt/tauceti_worker/scripts/tauceti-local-checks" verify --policy ordinary 2>&1 | tail -40',
        'set -o pipefail && python3 "/opt/bin/tauceti-local-checks" verify --policy ordinary 2>&1 | tail -40',
        'set -o pipefail; "/usr/bin/python3" "/opt/bin/tauceti-verify" 2>&1 | tail -40',
        '"/usr/bin/python3" "/opt/bin/tauceti-verify"',
        "tauceti-verify",
        "lake build",
        "lake build --iofail",
        "set -o pipefail; lake build --iofail 2>&1 | tail -n 60",
        "cd TauCeti && lake build > /tmp/build.log 2>&1",
    ]
    short_commands = [
        "lake build TauCeti.Example",
        "lake build --iofail +TauCeti.Example 2>&1 | tail -n 60",
        "set -o pipefail; lake build TauCeti.Example 2>&1 | tail -n 60",
        "bash worker/fresh-check.sh",
        "set -o pipefail; bash worker/fresh-check.sh 2>&1 | tail -40",
        'set -o pipefail; tauceti-local-checks style 2>&1 | tail -40',
        "rg lake build",
        "sleep 30",
    ]

    clock = [100.0]

    class Clock:
        def monotonic(self):
            return clock[0]

        def __getattr__(self, name):
            return getattr(time, name)

    adapter.time = Clock()

    def start(commands, result_only=False):
        c = adapter.RunConverter(KEY)
        c.begin("Prove it.")
        with contextlib.redirect_stdout(io.StringIO()):
            for i, command in enumerate(commands, 1):
                success = {"command": command, "exitCode": 0, "shellId": i, "backgroundReason": "TIMEOUT"}
                args = {} if result_only else {"command": command}
                c.line(json.dumps({"type": "tool_call", "subtype": "completed", "call_id": str(i),
                                   "session_id": "s1", "tool_call": {"shellToolCall": {
                                       "args": args, "result": {"success": success}}}}).encode())
            c.line(json.dumps({"type": "assistant", "session_id": "s1",
                               "message": {"role": "assistant", "content": [{"type": "text", "text": "Waiting."}]}}).encode())
        c.chars = adapter.CONTEXT_LIMIT * 4 + 1
        assert len(c.background) == len(commands)
        assert not c.should_handover()
        return c

    assert adapter.BACKGROUND_WAIT == 20 * 60
    assert adapter.BACKGROUND_LONG_WAIT == 90 * 60
    for commands, minutes in ((long_commands, 90), (short_commands, 20)):
        for command in commands:
            clock[0] = 100.0
            c = start([command])
            clock[0] = 100.0 + minutes * 60 - 1
            assert not c.should_handover(), (command, minutes)
            clock[0] = 100.0 + minutes * 60
            assert c.should_handover(), (command, minutes)

    clock[0] = 100.0
    c = start([long_commands[0], short_commands[0]], result_only=True)
    clock[0] += 21 * 60
    assert not c.should_handover()
    with contextlib.redirect_stdout(io.StringIO()):
        c.line(json.dumps({"type": "system", "subtype": "task_notification", "task_id": "1"}).encode())
        c.line(json.dumps({"type": "assistant", "session_id": "s1",
                           "message": {"role": "assistant", "content": [{"type": "text", "text": "Waiting."}]}}).encode())
    assert c.should_handover()
    c.begin("New session.")
    assert not c.background_long
    print("ok: verification and full builds wait 90 minutes; other background commands wait 20")


SIZE_FAKE = r'''#!/usr/bin/env python3
import json, os, signal, sys, time
from pathlib import Path

d = Path(os.environ["SIZE_DIR"])
mode = os.environ["SIZE_MODE"]
a = sys.argv[1:]
resume = next((x.split("=", 1)[1] for x in a if x.startswith("--resume=")), None)
prompt = a[a.index("--") + 1] if "--" in a else sys.stdin.read()
log = d / "calls.jsonl"
n = len(log.read_text().splitlines()) + 1 if log.exists() else 1
note_prompt = ("write a hand-over note: goal, target and claim, what is done, files, "
               "open errors, next steps, checks already passed; nothing else")
is_note = prompt == note_prompt
sid = resume or ("s%d" % n)
with log.open("a") as f:
    f.write(json.dumps({"n": n, "resume": resume, "note": is_note, "sid": sid}) + "\n")

def emit(**e):
    e["session_id"] = sid
    print(json.dumps(e), flush=True)

def finish(text):
    emit(type="result", subtype="success", is_error=False, result=text,
         usage={"inputTokens": 10, "outputTokens": 1, "cacheReadTokens": 100, "cacheWriteTokens": 0})
    sys.exit(0)

signal.signal(signal.SIGTERM, lambda sig, _f: sys.exit(0))
emit(type="system", subtype="init")
emit(type="user", message={"role": "user", "content": [{"type": "text", "text": prompt}]})
if is_note:
    note = "Hand-over from " + sid + ": keep going."
    emit(type="assistant", message={"role": "assistant", "content": [{"type": "text", "text": note}]})
    finish(note)

def wait():
    time.sleep(12)
    sys.exit(9)

if n == 1 and mode == "read":
    # Real shape of a read result: no text, only sizes (live run 52955174075).
    for i in range(1, 5):
        name = "big%d.txt" % i
        size = Path(name).stat().st_size
        lines = len(Path(name).read_text().splitlines())
        emit(type="tool_call", subtype="started", call_id="r%d" % i,
             tool_call={"readToolCall": {"args": {"path": name}}})
        emit(type="tool_call", subtype="completed", call_id="r%d" % i,
             tool_call={"readToolCall": {"args": {"path": name}, "result": {"success": {
                 "isEmpty": False, "exceededLimit": False, "totalLines": lines, "fileSize": size,
                 "path": name, "readRange": {"startLine": 1, "endLine": lines},
                 "contentBlobId": "b" * 44}}}})
        time.sleep(0.05)
    wait()
if n == 1 and mode == "rounds":
    for i in range(1, 46):
        emit(type="tool_call", subtype="started", call_id="c%d" % i,
             tool_call={"grepToolCall": {"args": {"pattern": "x"}}})
        emit(type="tool_call", subtype="completed", call_id="c%d" % i,
             tool_call={"grepToolCall": {"args": {"pattern": "x"}, "result": {"success": {"matches": []}}}})
        time.sleep(0.02)
        if (d / "rounds-done").exists():
            break
    wait()
emit(type="assistant", message={"role": "assistant", "content": [{"type": "text", "text": "Done."}]})
finish("Done.")
'''


def check_size_and_rounds(t):
    root = t / "size"
    root.mkdir()
    fake = root / "cursor-agent"
    fake.write_text(SIZE_FAKE)
    fake.chmod(0o755)
    key = t / "key"

    def scenario(mode, extra_env):
        d = root / mode
        d.mkdir()
        work = d / "work"
        work.mkdir()
        for i in range(1, 5):
            (work / ("big%d.txt" % i)).write_text(("line of big file %d with some words\n" % i) * 860)
        env = dict(os.environ, SIZE_DIR=str(d), SIZE_MODE=mode, HOME=str(t / "home"), **extra_env)
        cmd = [sys.executable, "-I", str(ADAPTER), "--cursor-agent", str(fake),
               "--api-key-file", str(key), "-p", "Read the files.", *TAIL]
        p = subprocess.run(cmd, cwd=work, env=env, text=True, capture_output=True, timeout=60)
        calls = [json.loads(x) for x in (d / "calls.jsonl").read_text().splitlines()]
        sessions = [x for x in p.stderr.splitlines() if x.startswith("grok-adapter session ")]
        return p, calls, sessions

    # Reads whose result carries no text: the file size on disk counts, so the limit is crossed.
    p, calls, sessions = scenario("read", {"GROK_TEST_HANDOVER_TOKENS": "25000"})
    detail = (p.returncode, p.stderr, calls, sessions)
    assert p.returncode == 0, detail
    assert [c["note"] for c in calls] == [False, True, False], detail
    assert calls[1]["resume"] == "s1" and calls[2]["resume"] is None, detail
    m = re.search(r"size_end=(\d+)", sessions[0])
    assert m and int(m.group(1)) > 25000, detail
    print("ok: read results without text are sized from the file, hand-over follows")

    # Round limit: small results, size stays below the limit, 40 rounds cause the hand-over.
    p, calls, sessions = scenario("rounds", {})
    detail = (p.returncode, p.stderr, calls, sessions)
    assert p.returncode == 0, detail
    assert [c["note"] for c in calls] == [False, True, False], detail
    m = re.search(r"rounds=(\d+) size_end=(\d+)", sessions[0])
    assert m and 40 <= int(m.group(1)) <= 42 and int(m.group(2)) < 110000, detail
    print("ok: hand-over after 40 rounds in one session")


def check_workflow(t):
    path = ROOT / ".github/workflows/tc-worker.yml"
    w = yaml.safe_load(path.read_text())
    triggers = w.get("on", w.get(True))
    assert set(triggers) == {"workflow_dispatch"}, triggers
    engine = triggers["workflow_dispatch"]["inputs"]["engine"]
    assert engine["default"] == "claude" and engine["options"] == ["claude", "grok"]
    steps = w["jobs"]["work"]["steps"]
    by = {s.get("name"): s for s in steps}
    for s in steps:
        if "run" in s:
            script = s["run"]
            script = re.sub(r"\$\{\{.*?\}\}", "placeholder", script)
            q = subprocess.run(["bash", "-n"], input=script, text=True, capture_output=True, timeout=10)
            assert q.returncode == 0, (s.get("name"), q.stderr)
        if "secrets.GROK_BUILD_KEY" in json.dumps(s):
            assert s["name"] in ("Worker round", "Check before filing works"), s.get("name")

    check = by["Input check"]["run"]

    def inputs(engine, model, claude=False):
        e = dict(os.environ, ENGINE=engine, AREA="any1", EFFORT="high", MODEL=model,
                 BILLING="subscription", GRANT="10", TARGETS="", RESUME="", KEEP="false", CHECK="false",
                 HAVE_CLAUDE=str(claude).lower(), HAVE_GH="true", HAVE_FORGE="true",
                 DRY="true", KIND="roadmap", SKIP="", SECOND="", AGAIN="0")
        return subprocess.run(["bash", "-e", "-c", check], env=e,
                              text=True, capture_output=True, timeout=10).returncode

    assert inputs("claude", "claude-opus-5-6", True) == 0
    assert inputs("claude", "claude-opus-5-6", False) != 0
    assert inputs("claude", "grok-4.7", True) != 0
    assert inputs("grok", "grok-4.7") == 0
    assert inputs("grok", "claude-opus-5-6") == 0
    assert inputs("grok", "grok-4.7-fast") != 0
    api = subprocess.run(["bash", "-e", "-c", check],
                         env=dict(os.environ, ENGINE="grok", AREA="any1", EFFORT="high", MODEL="grok-4.7",
                                  BILLING="api", GRANT="10", TARGETS="", RESUME="", HAVE_API="true", SKIP="", SECOND="", AGAIN="0"),
                         text=True, capture_output=True, timeout=10)
    assert api.returncode != 0 and "engine grok uses billing subscription only" in api.stdout

    script = by["Worker round"]["run"]
    setup = script[:script.index("# every run, both ways to pay:")]
    temp = t / "runner"
    temp.mkdir()
    e = dict(os.environ, BILLING="subscription", ENGINE="grok", GROK_BUILD_KEY=KEY, RUNNER_TEMP=str(temp), KIND="fix", MODEL="claude-opus-5-6")
    inspect = "import json,os; print(json.dumps({k:os.environ.get(k) for k in ['GROK_BUILD_KEY','XAI_API_KEY','TAUCETI_GROK_CMD','MODEL']}))"
    q = subprocess.run(["bash", "-e", "-c", setup + "\npython3 -I -c " + shlex.quote(inspect)],
                       env=e, text=True, capture_output=True, timeout=10)
    assert q.returncode == 0, q.stderr
    assert KEY not in q.stdout
    d = json.loads(q.stdout)
    assert d["GROK_BUILD_KEY"] is None and d["XAI_API_KEY"] == "unused-plan-key"
    assert d["MODEL"] == "grok-4.7" and "--worker-notes" in shlex.split(d["TAUCETI_GROK_CMD"])
    kf = temp / "tc-grok-auth" / "key"
    assert kf.read_text().strip() == KEY and (kf.stat().st_mode & 0o777) == 0o600

    check_frugal(t, setup, e, script)

    q = subprocess.run(["bash", "-e", "-c", setup + "\necho done"],
                       env=dict(e, ENGINE="claude", RUNNER_TEMP=str(t / "none")),
                       text=True, capture_output=True, timeout=10)
    assert q.returncode == 0 and not (t / "none").exists()

    lines = script.splitlines()
    condition = 'if [ "' + "$" + '{ENGINE:-claude}" = grok ]; then'
    starts = [i for i, l in enumerate(lines) if l.strip() == condition]
    assert len(starts) == 4
    argument_blocks = [i for i in starts if i + 1 < len(lines) and "local keep=() ai=0" in lines[i + 1]]
    assert len(argument_blocks) == 1
    start = argument_blocks[0]
    end = next(i for i in range(start, len(lines)) if lines[i].strip() == "fi")
    block = "\n".join(lines[start:end + 1])
    for kind in ("fix", "roadmap"):
        original = next(l.strip() for l in lines
                        if l.strip().startswith("args=(--only ") and
                        (("--only fix," in l) if kind == "fix" else ("--only roadmap" in l)))
        for eng in ("claude", "grok"):
            body = "f() {\n" + next(l.strip() for l in lines if l.strip().startswith("local pay=")) + "\n" + original + "\n" + block + "\nprintf '%s\\n' \"" + "$" + "{args[@]}\"\n}; f"
            q = subprocess.run(["bash", "-e", "-c", body],
                               env=dict(os.environ, BILLING="subscription", ENGINE=eng, MODEL="claude-opus-5-6", EFFORT="high", only=""),
                               text=True, capture_output=True, timeout=10)
            assert q.returncode == 0, q.stderr
            args = q.stdout.splitlines()
            if eng == "grok":
                assert args[args.index("--agent") + 1] == "grok"
                assert args[args.index("--author-model") + 1] == "grok-4.7"
                assert "--quota-cmd" not in args
            else:
                assert args[args.index("--agent") + 1] == "claude"
                assert "--quota-cmd" in args
    print("ok: workflow syntax, input checks, key handling, worker arguments")


if __name__ == "__main__":
    if os.environ.get("GITHUB_ACTIONS") != "true":
        sys.exit("Run this test on GitHub Actions.")
    main()
