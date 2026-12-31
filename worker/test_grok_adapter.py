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
        assert json.loads(capture.read_text())["prompt"] == "original\n\nrepair note"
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
        check_workflow(t)
    print("all offline tests passed")


def check_frugal(t, setup, base_env, script):
    expected_note = (
        "Every call resends this whole conversation, so calls are what costs. Aim at 70 calls for the whole task. "
        "1. Before the first line of Lean, read what you need in few calls: several files or searches in ONE shell command, "
        "only the needed lines (rg -n -m, sed -n), never a whole large file. "
        "2. Think the proof through and write complete files, not one lemma per call. "
        "3. After a build read ALL errors, think about all of them, and correct all of them together; put the edits and the next build into ONE shell command "
        "(a small script for the edits, then lake build ... 2>&1 | tail -n 60). "
        "Never build after a single small change while other errors are known. "
        "4. Never start a build while one is running, and never kill one to restart it with a small change. "
        "5. If the same error survives three corrections, stop editing: print the goal once, think, choose another route. "
        "6. No call only to look at the state, to wait briefly or to re-read what you have just written. "
        "Quality, checks and the rules above stay exactly as they are."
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
        m = re.fullmatch(r"grok-adapter summary: tool_calls=(\d+) new/cached/out=(\d+)/(\d+)/(\d+) minutes=(\d+\.\d+)", summaries[0])
        assert m, summaries
        assert 0 <= float(m.group(5)) <= (after - before) / 60 + 0.01, summaries
        # Other diagnostics are allowed only for existing failures; this successful summary contains no content.
        assert KEY not in p.stdout + p.stderr
        return p, tuple(int(m.group(i)) for i in range(1, 5)), summaries[0]

    stream = (ROOT / "worker/grok-frugal-recorded.jsonl").read_text()
    key = t / "key"

    author = configured("roadmap")
    assert author[-2:] == ["--proof-notes", expected_note], author
    assert "--worker-notes" not in author, author
    p, counts, summary = session(author, stream, ("-p", "author prompt"), str(key))
    assert p.returncode == 0, (p.stdout, p.stderr)
    assert json.loads(capture.read_text())["prompt"] == "author prompt\n\n" + expected_note
    assert p.stderr.strip() == summary, p.stderr
    assert counts == (3, 11 + 7 + 13 + 2 + 17 + 1, 200 + 300 + 400, 5 + 19), counts

    repair = configured("fix")
    assert repair[-3:] == ["--worker-notes", "--proof-notes", expected_note], repair
    pf = d / "prompt.md"
    pf.write_text("repair prompt")
    p, repair_counts, _ = session(repair, stream, ("--prompt-file", str(pf)), str(key))
    assert p.returncode == 0, (p.stdout, p.stderr)
    assert json.loads(capture.read_text())["prompt"] == "repair prompt\n\nrepair note\n\n" + expected_note
    assert repair_counts == counts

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
    assert len(starts) == 3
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
