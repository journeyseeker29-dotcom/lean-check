#!/usr/bin/env python3
"""Offline tests of the Grok second reader, workflow and live view; no API usage."""
import ast
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, sys.argv[1])
from tauceti_worker.transcript import AgentTranscriptRenderer

KEY = "test-only-reader-key"
BASE = "be7502fc04417a26326a3e232a9a20cc64009c2e"

FAKE = r'''#!/usr/bin/env python3
import json, os, stat, sys, time
from pathlib import Path
a = sys.argv[1:]
agent = Path(sys.argv[0]).name
if a == ["--help"]:
    real = os.environ.get("TEST_REAL_CURSOR_HELP")
    if agent == "cursor-agent" and real:
        print(Path(real).read_text())
    else:
        print("--tools --max-turns --mode <mode> (choices: plan, ask) --api-key-file <path> --trust")
    sys.exit(0)
prompt = sys.stdin.buffer.read().decode("utf-8")
t = Path(os.environ["TEST_DIR"])
record = {"agent": agent, "args": a, "prompt": prompt, "cwd": os.getcwd()}
if agent == "cursor-agent":
    kf = a[a.index("--api-key-file") + 1]
    record["mode"] = stat.S_IMODE(os.stat(kf).st_mode)
    record["leaked"] = any("test-only-reader-key" in x for x in a + list(os.environ.values()))
with open(t / "calls.jsonl", "a") as f:
    f.write(json.dumps(record) + "\n")
mode = (t / "mode").read_text().strip()
if prompt.startswith("Reply with the single word READY") and mode != "selftest-error":
    mode = "ready"
if agent == "claude":
    if mode == "selftest-error":
        print(json.dumps({"type": "result", "is_error": True, "result": "Claude reader failed"}))
        sys.exit(3)
    print(json.dumps({"type": "result", "is_error": False, "result": "READY", "num_turns": 1}))
    sys.exit(0)
recorded = json.loads(Path(os.environ["TEST_RECORDED"]).read_text())
if mode == "ready":
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "READY",
                      "usage": {"inputTokens": 4, "outputTokens": 1}}))
    sys.exit(0)
if mode == "selftest-error":
    mode = "error"
for event in recorded[mode]:
    print(json.dumps(event), flush=True)
if mode == "error":
    print("Reader failed test-only-reader-key person@example.com", file=sys.stderr)
    sys.exit(3)
if mode == "timeout":
    time.sleep(120)
'''


def executable(path, text):
    path.write_text(text)
    path.chmod(0o755)


def wait(predicate, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        if predicate():
            return
        time.sleep(0.1)
    raise AssertionError("timed out waiting for test condition")


def sh(script, env, timeout=30):
    return subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
                          env=env, text=True, capture_output=True, timeout=timeout)


class Env:
    def __init__(self, t):
        self.t = t
        self.bin = t / "bin"
        self.bin.mkdir()
        self.temp = t / "runner"
        self.temp.mkdir()
        self.home = t / "home"
        self.home.mkdir()
        self.d = self.temp / "worker"
        self.d.mkdir()
        for name in ("fresh-check-loop.sh", "fresh-check.sh", "grok-check.py"):
            shutil.copy2(ROOT / "worker" / name, self.d / name)
        executable(self.bin / "cursor-agent", FAKE)
        # A Grok check must never need Claude.
        executable(self.bin / "claude", "#!/bin/sh\nexit 99\n")
        real_sleep = shutil.which("sleep")
        executable(self.bin / "sleep", f'''#!/bin/bash
if [ "$1" = 30 ]; then exit 0; fi
exec {real_sleep} "$@"
''')
        real_timeout = shutil.which("timeout")
        executable(self.bin / "timeout", f'''#!/bin/bash
printf '%s\\n' "$*" >> "{t}/timeouts"
exec {real_timeout} "$@"
''')
        self.auth = self.temp / "tc-grok-auth"
        self.auth.mkdir(mode=0o700)
        self.key = self.auth / "key"
        self.key.write_text(KEY + "\n")
        self.key.chmod(0o600)
        self.roots = self.home / ".local/share/tauceti"
        self.checkout = self.roots / "checkouts" / "one"
        (self.checkout / ".git").mkdir(parents=True)
        self.env = {
            "PATH": str(self.bin) + os.pathsep + os.environ["PATH"],
            "HOME": str(self.home),
            "RUNNER_TEMP": str(self.temp),
            "ENGINE": "grok",
            "BILLING": "subscription",
            "KIND": "roadmap",
            "MODEL": "claude-opus-5-6",
            "EFFORT": "high",
            "CHECK": "true",
            "TEST_DIR": str(t),
            "TEST_RECORDED": str(ROOT / "worker/grok-check-recorded.json"),
        }
        if os.environ.get("TEST_REAL_CURSOR_HELP"):
            self.env["TEST_REAL_CURSOR_HELP"] = os.environ["TEST_REAL_CURSOR_HELP"]
        self.mode("ok")
        self.config()

    def mode(self, mode):
        (self.t / "mode").write_text(mode)

    def config(self, model="grok-4.7-high", limit=720):
        (self.d / "check.conf").write_text(f"MODEL={model}\nEFFORT=high\nLIMIT={limit}\n")

    def calls(self):
        p = self.t / "calls.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def reset_calls(self):
        (self.t / "calls.jsonl").unlink(missing_ok=True)
        (self.t / "timeouts").unlink(missing_ok=True)

    def test(self, env=None, script=None):
        p = sh(script or f'bash "{self.d}/fresh-check-loop.sh" --test "{self.d}"', env or self.env)
        assert KEY not in p.stdout + p.stderr and "person@example.com" not in p.stdout + p.stderr
        return p


def load_converter():
    spec = importlib.util.spec_from_file_location("grok_check", ROOT / "worker/grok-check.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def check_reader():
    m = load_converter()
    recorded = json.loads((ROOT / "worker/grok-check-recorded.json").read_text())
    def raw(mode):
        return "".join(json.dumps(e) + "\n" for e in recorded[mode])
    ok = m.convert(0, raw("ok"), "", KEY)
    assert ok["is_error"] is False and ok["result"].startswith("FINDING 1 [doc]")
    assert ok["usage"] == {"input_tokens": 120, "cache_creation_input_tokens": 5,
                           "cache_read_input_tokens": 40, "output_tokens": 30}
    err = m.convert(3, raw("error"), "", KEY)
    assert err["is_error"] is True and KEY not in err["result"] and "person@example.com" not in err["result"]
    timeout = m.convert(124, raw("timeout"), "", KEY)
    assert timeout["is_error"] is True and "time limit" in timeout["result"]
    assert m.convert(0, raw("timeout"), "", KEY)["is_error"] is True

    with tempfile.TemporaryDirectory() as td:
        x = Env(Path(td))
        p = x.test()
        assert p.returncode == 0, (p.stdout, p.stderr)
        early = (x.d / "check/loop/early").read_text()
        assert early.startswith("ok ") and "grok-4.7-high" in early, early

        x.mode("selftest-error")
        x.reset_calls()
        p = x.test()
        assert p.returncode == 1 and len(x.calls()) == 2, (p.stdout, p.stderr, x.calls())
        assert (x.d / "check/loop/early").read_text().startswith("FAILED")

        # No key, or a key file with the wrong permissions: never start a reader.
        x.mode("ok")
        for bad in ("permissions", "missing"):
            if bad == "permissions":
                x.key.chmod(0o644)
            else:
                x.key.unlink()
            x.reset_calls()
            p = x.test()
            assert p.returncode == 1 and not x.calls(), (bad, p.stdout, p.stderr)

        # Claude continues to start Claude with its previous arguments.
        x.reset_calls()
        executable(x.bin / "claude", FAKE)
        x.config(model="claude-opus-5-6")
        for engine in ("claude", None):
            e = dict(x.env)
            if engine is None:
                e.pop("ENGINE")
            else:
                e["ENGINE"] = engine
            p = x.test(e)
            assert p.returncode == 0, (p.stdout, p.stderr)
        calls = x.calls()
        assert len(calls) == 2 and all(c["agent"] == "claude" for c in calls), calls
        assert calls[0]["args"] == [
            "-p", "--model", "claude-opus-5-6", "--effort", "low", "--output-format", "json",
            "--dangerously-skip-permissions", "--tools", "Read,Grep,Glob", "--max-turns", "60",
            "--disallowedTools", "Bash,Edit,Write,NotebookEdit,Agent,Task,WebFetch,WebSearch"], calls[0]

    with tempfile.TemporaryDirectory() as td:
        x = Env(Path(td))
        x.config(limit=2)
        log = open(x.t / "loop.log", "w+")
        proc = subprocess.Popen(["bash", str(x.d / "fresh-check-loop.sh"), str(x.d), str(os.getpid()), str(x.roots)],
                                env=x.env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            wait(lambda: (x.d / "check/loop/selftest").exists())
            assert (x.d / "check/loop/selftest").read_text().startswith("ok ")
            prompt = "- whole reader prompt λ\n" + ("line of the change\n" * 10000) + "THE END\r\n"
            for i, mode in enumerate(("ok", "error", "timeout"), 1):
                x.mode(mode)
                key = f"{i:016x}"
                req = x.d / "check/req" / key
                staging = x.d / "check/req" / ("." + key)
                staging.mkdir()
                (staging / "prompt.txt").write_bytes(prompt.encode())
                (staging / "dir.txt").write_text(str(x.checkout) + "\n")
                staging.rename(req)
                ans = x.d / "check/ans" / key
                wait(lambda: (ans / "status").exists(), seconds=30)
                status = (ans / "status").read_text()
                if mode == "ok":
                    assert status.startswith("ok ") and "tokens new 125 cached 40 out 30" in status, status
                    assert (ans / "out.txt").read_text().startswith("FINDING 1 [doc]")
                elif mode == "error":
                    assert status.startswith("fail ") and "Reader failed" in status, status
                    assert KEY not in status and "person@example.com" not in status
                else:
                    assert status.startswith("fail no answer within the time limit"), status
                c = x.calls()[-1]
                assert c["agent"] == "cursor-agent" and c["prompt"] == prompt
                assert c["cwd"] == str(x.checkout)
                assert c["mode"] == 0o600 and not c["leaked"]
                a = c["args"]
                assert a[a.index("--mode") + 1] == "ask"
                assert a[a.index("--model") + 1] == "grok-4.7-high"
                assert a[a.index("--api-key-file") + 1] == str(x.key)
                assert not any(flag in a for flag in ("--force", "-f", "--yolo", "--resume", "--continue"))
                assert not any("whole reader prompt" in arg for arg in a)
            lines = (x.t / "timeouts").read_text().splitlines()
            limits = [line.split()[2] for line in lines]
            assert limits == ["180", "2", "2", "2"], limits
            for line in lines:
                assert line.startswith("--signal=TERM --kill-after=30 "), line
        finally:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
            log.close()
        text = (x.t / "loop.log").read_text()
        assert KEY not in text and "person@example.com" not in text
    print("ok: Grok check with recorded ok, error and timeout answers; Claude check unchanged")


def expression_value(expression, inputs):
    """Evaluate the small subset of GitHub expressions used for credential selection."""
    secrets = {"CLAUDE_CODE_OAUTH_TOKEN": "fake-claude", "GROK_BUILD_KEY": KEY,
               "ANTHROPIC_API_KEY": "fake-api"}
    body = expression.strip()
    m = re.fullmatch(r"\$\{\{(.*)\}\}", body, re.S)
    assert m, body
    expr = m.group(1).strip()
    expr = re.sub(r"inputs\.(\w+)", lambda q: repr(inputs.get(q.group(1), "")), expr)
    expr = re.sub(r"secrets\.(\w+)", lambda q: repr(secrets[q.group(1)]), expr)
    expr = expr.replace("&&", " and ").replace("||", " or ")
    node = ast.parse(expr, mode="eval")
    allowed = (ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.Compare, ast.NotEq, ast.Eq,
               ast.Constant, ast.Load)
    assert all(isinstance(n, allowed) for n in ast.walk(node)), expr
    return eval(compile(node, "<expression>", "eval"), {"__builtins__": {}})


def check_workflow():
    workflows = {}
    count = 0
    for name in ("tc-worker.yml", "try.yml"):
        w = yaml.safe_load((ROOT / ".github/workflows" / name).read_text())
        workflows[name] = w
        triggers = w.get("on", w.get(True))
        assert set(triggers) == {"workflow_dispatch"}, (name, triggers)
        for job in w["jobs"].values():
            for step in job.get("steps", []):
                if "run" in step:
                    script = re.sub(r"\$\{\{.*?\}\}", "placeholder", step["run"])
                    q = subprocess.run(["bash", "-n"], input=script, text=True, capture_output=True, timeout=10)
                    assert q.returncode == 0, (name, step.get("name"), q.stderr)
                    count += 1
    steps = workflows["tc-worker.yml"]["jobs"]["work"]["steps"]
    by = {s.get("name"): s for s in steps}
    names = [s.get("name") for s in steps]
    install = names.index("Cursor agent for the Grok engine")
    assert install < names.index("Check before filing") < names.index("Check before filing works") < names.index("Worker round")
    assert "Memory guard" in names

    # Free choice remains present in this branch, and its unchanged files keep their content.
    tracked = subprocess.run(["git", "-C", str(ROOT), "diff", "--name-only", BASE, "HEAD"],
                             text=True, capture_output=True, timeout=10)
    assert tracked.returncode == 0, tracked.stderr
    changed = set(tracked.stdout.splitlines())
    allowed = {
        ".github/workflows/tc-worker.yml", ".github/workflows/try.yml",
        "worker/grok-adapter.py", "worker/grok-live-test.py", "worker/grok-handover-live-test.py", "worker/grok-recorded.jsonl", "worker/grok-frugal-synthetic.jsonl",
        "worker/test_grok_adapter.py", "worker/fresh-check-loop.sh", "worker/grok-check.py",
        "worker/taken.py",
        "worker/fresh-check.sh", "worker/fix-note.md",
        "worker/grok-check-recorded.json", "worker/test_grok_proof.py",
        ".gitignore", "piece/__pycache__/runner.cpython-314.pyc",
    }
    assert changed <= allowed, changed - allowed

    for engine in ("claude", "grok"):
        for billing in ("subscription", "api"):
            inputs = {"engine": engine, "billing": billing}
            for name in ("Doctor", "Check before filing works", "Worker round"):
                env = by[name]["env"]
                claude = expression_value(env["CLAUDE_CODE_OAUTH_TOKEN"], inputs)
                assert claude == ("fake-claude" if engine == "claude" and billing != "api" else ""), (name, inputs, claude)
                if "GROK_BUILD_KEY" in env:
                    grok = expression_value(env["GROK_BUILD_KEY"], inputs)
                    assert grok == (KEY if engine == "grok" else ""), (name, inputs)

    inputs = workflows["tc-worker.yml"].get("on", workflows["tc-worker.yml"].get(True))["workflow_dispatch"]["inputs"]
    assert inputs["engine"]["default"] == "claude"
    for name in ("check", "billing", "keep", "resume", "targets"):
        assert name in inputs

    for engine in ("claude", "grok"):
        for mode in ("ok", "error", "missing-files"):
            with tempfile.TemporaryDirectory() as td:
                x = Env(Path(td))
                x.key.unlink()
                x.auth.rmdir()
                executable(x.bin / "curl", r'''#!/usr/bin/env python3
import os, shutil, sys
from pathlib import Path
a = sys.argv[1:]
dest = a[a.index("-o") + 1]
src = next(v for v in a if v.startswith("https://example.invalid/"))
shutil.copyfile(Path(os.environ["TEST_ROOT"]) / "worker" / src.rsplit("/", 1)[1], dest)
''')
                e = dict(x.env, ENGINE=engine, SRC="https://example.invalid/worker", TEST_ROOT=str(ROOT))
                (x.d / "grok-check.py").unlink()
                p = sh(by["Check before filing"]["run"], e)
                assert p.returncode == 0, (p.stdout, p.stderr)
                conf = (x.d / "check.conf").read_text()
                expected = "grok-4.7-high" if engine == "grok" else "claude-opus-5-6"
                assert conf.splitlines()[0] == "MODEL=" + expected, conf
                assert (x.d / "grok-check.py").exists() == (engine == "grok")

                executable(x.bin / "claude", FAKE)
                if mode == "error":
                    x.mode("selftest-error")
                if mode == "missing-files":
                    (x.d / "fresh-check-loop.sh").unlink()
                if engine == "grok":
                    e["GROK_BUILD_KEY"] = KEY
                else:
                    e["CLAUDE_CODE_OAUTH_TOKEN"] = "fake-claude"
                p = sh(by["Check before filing works"]["run"], e)
                assert (p.returncode == 0) == (mode == "ok"), (engine, mode, p.stdout, p.stderr)
                assert KEY not in p.stdout + p.stderr
                assert not (x.temp / "tc-grok-check-auth").exists()
                assert not (x.temp / "tc-grok-auth").exists()
                if mode != "missing-files":
                    calls = x.calls()
                    assert calls and all(c["agent"] == ("cursor-agent" if engine == "grok" else "claude") for c in calls)

    # The final cleanup also removes a leftover preflight key.
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        for d in ("tc-grok-auth", "tc-grok-check-auth"):
            (t / d).mkdir()
            (t / d / "key").write_text(KEY)
        cleanup = by["Remove Grok engine key file"]
        assert cleanup["if"] == "$" + "{{ always() && inputs.engine == 'grok' }}"
        p = sh(cleanup["run"], dict(os.environ, RUNNER_TEMP=str(t)))
        assert p.returncode == 0
        assert not list(t.iterdir())

    script = by["Worker round"]["run"]
    # The background loop in the worker round receives the environment after the key was removed.
    start = "if [ \"$CHECK\" = true ] && [ \"$KIND\" = roadmap ]"
    assert start in script and 'bash "$RUNNER_TEMP/worker/fresh-check-loop.sh" "$RUNNER_TEMP/worker" $$' in script
    print(f"ok: branch workflow, preflight key cleanup, credentials selection; bash -n on {count} steps")
    return by



SENTENCE = "Copy the files of your earlier session from the folder named above into the checkout first in one command; its claim is still yours; do not choose another target."


def make_archive(path, worker, files):
    import io, tarfile
    note = ("0" * 40 + "\nhead " + "1" * 40 + "\nbranch roadmap/x\nrun 123\nfiles %d\nworker %s\nround 1\n" % (len(files), worker)).encode()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in [("BASE", note), *sorted(files.items())]:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    path.write_bytes(buf.getvalue())


def l_is_fi(lines, i):
    return lines[i].strip() == "fi" and lines[i].startswith("              fi")


def check_resume(by):
    check = by["Input check"]["run"]

    def inputs(**kw):
        e = dict(os.environ, ENGINE="grok", AREA="any41", EFFORT="high", MODEL="grok-4.7",
                 BILLING="subscription", GRANT="10", TARGETS="", RESUME="", KEEP="false", CHECK="false",
                 HAVE_CLAUDE="false", HAVE_GH="true", HAVE_FORGE="true",
                 DRY="true", KIND="roadmap", SKIP="", SECOND="", AGAIN="0")
        e.update(kw)
        return subprocess.run(["bash", "-e", "-c", check], env=e, text=True, capture_output=True, timeout=10)

    for resume in ("123", "123-any41", "123-any41-r2"):
        p = inputs(RESUME=resume)
        assert p.returncode == 0, (resume, p.stdout, p.stderr)
    p = inputs(RESUME="123-any41", SECOND="any42")
    assert p.returncode != 0 and "resume needs one worker" in p.stdout, p.stdout
    p = inputs(RESUME="123-any42")
    assert p.returncode != 0 and "needs area any42" in p.stdout, p.stdout
    p = inputs(RESUME="123-any41,123-any42", SECOND="any42")
    assert p.returncode == 0, (p.stdout, p.stderr)
    p = inputs(RESUME="123-any41-r2,123-any42-r3", SECOND="any42")
    assert p.returncode == 0, (p.stdout, p.stderr)
    bad = [
        (dict(RESUME="123-any41,123-any42", AREA="any42", SECOND="any41"), "needs area any41"),
        (dict(RESUME="123-any41,123-any42", SECOND="any43"), "needs second worker any42"),
        (dict(RESUME="123-any41,123-any42"), "exactly two workers"),
        (dict(RESUME="123-any41,124-any42", SECOND="any42"), "same run id"),
        (dict(RESUME="123-any41,123-any42,123-any43", SECOND="any42"), "must be"),
        (dict(RESUME="123-any41,123-any42", SECOND="any42,any43"), "exactly two workers"),
    ]
    for kw, needle in bad:
        p = inputs(**kw)
        assert p.returncode != 0 and needle in p.stdout and "REFUSED" in p.stdout, (kw, p.stdout, p.stderr)
    print("ok: one-worker resume unchanged; two-worker resume accepted only for matching area and second worker")

    earlier = by["Earlier work"]["run"]
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        store = t / "store"
        store.mkdir()
        make_archive(store / "123-any41.tar.gz", "any41", {"TauCeti/A.lean": b"-- any41 own\n", "notes-a.md": b"a\n"})
        make_archive(store / "123-any42.tar.gz", "any42", {"TauCeti/B.lean": b"-- any42 own\n"})
        binf = t / "bin"
        binf.mkdir()
        executable(binf / "gh", """#!/usr/bin/env python3
import os, sys
from pathlib import Path
url = sys.argv[-1]
name = url.split("/saved/", 1)[1].split(".tar.gz", 1)[0]
src = Path(os.environ["STORE"]) / (name + ".tar.gz")
if not src.exists():
    sys.exit(1)
sys.stdout.buffer.write(src.read_bytes())
""")

        def restore(resume, area, second=""):
            temp = t / ("run-" + resume.replace(",", "_"))
            if temp.exists():
                shutil.rmtree(temp)
            temp.mkdir()
            e = dict(os.environ, PATH=str(binf) + ":" + os.environ["PATH"], RUNNER_TEMP=str(temp),
                     RESUME=resume, AREA=area, SECOND=second, STORE=str(store), HOME=str(t))
            q = subprocess.run(["bash", "-e", "-c", earlier], env=e, text=True, capture_output=True, timeout=30)
            return q, temp / "worker"

        q, w = restore("123-any41", "any41")
        assert q.returncode == 0, (q.stdout, q.stderr)
        assert (w / "earlier" / "TauCeti" / "A.lean").read_text() == "-- any41 own\n"
        assert not list(w.glob("earlier-any*"))

        q, w = restore("123-any41,123-any42", "any41", "any42")
        assert q.returncode == 0, (q.stdout, q.stderr)
        a = sorted(x.relative_to(w / "earlier-any41").as_posix() for x in (w / "earlier-any41").rglob("*") if x.is_file())
        b = sorted(x.relative_to(w / "earlier-any42").as_posix() for x in (w / "earlier-any42").rglob("*") if x.is_file())
        assert a == ["BASE", "TauCeti/A.lean", "notes-a.md"], a
        assert b == ["BASE", "TauCeti/B.lean"], b
        assert not (w / "earlier").exists()

        make_archive(store / "124-any42.tar.gz", "any41", {"TauCeti/A.lean": b"-- any41 own\n"})
        make_archive(store / "124-any41.tar.gz", "any41", {"TauCeti/A.lean": b"-- any41 own\n"})
        q, w = restore("124-any41,124-any42", "any41", "any42")
        assert q.returncode != 0 and "belongs to worker any41, not any42" in q.stdout, (q.stdout, q.stderr)
        q, w = restore("125-any41,125-any42", "any41", "any42")
        assert q.returncode != 0 and "no stored work of 125-any41" in q.stdout, (q.stdout, q.stderr)
    print("ok: one-worker restore unchanged; two-worker restore gives each worker only its own files")

    script = by["Worker round"]["run"]
    lines = script.splitlines()
    start = next(i for i, l in enumerate(lines) if l.strip() == 'if [ -n "$RESUME" ]; then')
    end = next(i for i in range(start, len(lines)) if lines[i].strip().startswith('elif [ "$INSTRUCTIONS" = true ]'))
    block = "\n".join(lines[start:end] + ["              fi"])

    def prompt(engine, resume, area, instructions="false"):
        body = ("round() {\nlocal area=$1 args=()\n" + block + "\nprintf '%s\\n' \"${args[@]}\"\n}\n"
                "round " + area + "\n")
        with tempfile.TemporaryDirectory() as td:
            temp = Path(td)
            (temp / "worker").mkdir()
            (temp / "worker" / "proof-note.txt").write_text("PROOF NOTE.")
            e = dict(os.environ, ENGINE=engine, RESUME=resume, INSTRUCTIONS=instructions, RUNNER_TEMP=str(temp), KIND="roadmap")
            q = subprocess.run(["bash", "-e", "-c", body], env=e, text=True, capture_output=True, timeout=10)
            assert q.returncode == 0, (q.stdout, q.stderr)
            args = q.stdout.splitlines()
            return args[args.index("--extra-roadmap-prompt") + 1], str(temp)

    text, temp = prompt("grok", "123-any41", "any41")
    assert SENTENCE in text and (temp + "/worker/earlier ") in text, text
    text, temp = prompt("claude", "123-any41", "any41")
    assert SENTENCE not in text and (temp + "/worker/earlier ") in text, text
    text, temp = prompt("grok", "123-any41,123-any42", "any41")
    assert SENTENCE in text and (temp + "/worker/earlier-any41 ") in text and "earlier-any42" not in text, text
    text, temp = prompt("grok", "123-any41,123-any42", "any42")
    assert SENTENCE in text and (temp + "/worker/earlier-any42 ") in text and "earlier-any41" not in text, text
    text, _ = prompt("grok", "123-any41,123-any42", "any42", "true")
    assert text.startswith("PROOF NOTE.") and SENTENCE in text, text
    print("ok: resumed Grok prompt contains the sentence; each of two workers is told only its own folder")

    spec = importlib.util.spec_from_file_location("taken", ROOT / "worker" / "taken.py")
    taken = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(taken)
    now = time.time()
    leases = {
        "own": {"owner": "worker41", "host": "h1", "acquired_at": now - 3600, "expires_at": now + 3600},
        "foreign": {"owner": "worker7", "host": "h2", "acquired_at": now - 600, "expires_at": now + 3600},
        "old": {"owner": "worker41", "host": "h1", "acquired_at": now - 7 * 3600, "expires_at": now + 600},
        "expired": {"owner": "worker41", "host": "h1", "acquired_at": now - 600, "expires_at": now - 10},
    }
    refs = [{"ref": "refs/tauceti-claims/author/Roadmap/" + k, "object": {"sha": k}} for k in leases]

    def fake_get(url, tok=""):
        if "matching-refs" in url:
            return refs, {}
        sha = url.rsplit("/", 1)[1]
        return {"message": json.dumps(leases[sha])}, {}

    taken.get = fake_get
    old_wid = os.environ.get("TAUCETI_WORKER_ID")
    try:
        os.environ["TAUCETI_WORKER_ID"] = "worker41"
        out, _ = taken.claims("Roadmap", ["1.2"])
        by_key = {l.split()[1]: l for l in out}
        assert by_key["author/Roadmap/own"].startswith("own"), out
        assert "still yours" in by_key["author/Roadmap/own"], out
        assert by_key["author/Roadmap/foreign"].startswith("CLAIM"), out
        assert by_key["author/Roadmap/old"].startswith("CLAIM"), out
        assert "author/Roadmap/expired" not in by_key, out
        assert sum(1 for l in out if l.startswith("CLAIM")) == 2, out
        os.environ.pop("TAUCETI_WORKER_ID")
        out, _ = taken.claims("Roadmap", ["1.2"])
        assert all(l.startswith("CLAIM") for l in out) and len(out) == 3, out
    finally:
        if old_wid is None:
            os.environ.pop("TAUCETI_WORKER_ID", None)
        else:
            os.environ["TAUCETI_WORKER_ID"] = old_wid
    print("ok: own earlier claim within 6 hours is ours; foreign, older and unknown-worker claims stay CLAIM")


def follower(script, home, engine):
    marker = "cat > \"$RUNNER_TEMP/follow.py\" <<'PY'\n"
    body = script[script.index(marker) + len(marker):]
    body = body[:body.index("\ntry:\n    main()\n")]
    old_argv, old_home = sys.argv, os.environ.get("HOME")
    try:
        sys.argv = ["follow.py", str(os.getpid()), "subscription"] + (["grok"] if engine == "grok" else [])
        os.environ["HOME"] = str(home)
        ns = {}
        exec(compile(body, "follow.py", "exec"), ns)
        return ns
    finally:
        sys.argv = old_argv
        if old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = old_home


def check_live(by):
    with tempfile.TemporaryDirectory() as td:
        x = Env(Path(td))
        # Use the adapter with its recorded Cursor stream and the official renderer.
        recorded = (ROOT / "worker/grok-recorded.jsonl").read_text()
        executable(x.bin / "cursor-agent",
                   "#!/usr/bin/env python3\nimport sys\nsys.stdout.write(" + repr(recorded) + ")\n")
        p = subprocess.run([
            sys.executable, "-I", str(ROOT / "worker/grok-adapter.py"),
            "--cursor-agent", str(x.bin / "cursor-agent"), "--api-key-file", str(x.key),
            "-p", "prompt", "-m", "grok-4.7", "--output-format", "streaming-json",
            "--permission-mode", "bypassPermissions", "--sandbox", "off", "--no-memory", "--verbatim",
            "--reasoning-effort", "high"], env=x.env, text=True, capture_output=True, timeout=15)
        assert p.returncode == 0, (p.stdout, p.stderr)

        script = by["Worker round"]["run"]
        logdir = x.roots / "logs" / "worker1"
        logdir.mkdir(parents=True)
        ns = follower(script, x.home, "grok")

        r = AgentTranscriptRenderer("grok")
        events = p.stdout.splitlines(keepends=True)
        initial = "".join(r.render_line(line) or "" for line in events[:2])
        assert "grok event session_started" in initial, initial
        rest = "".join(r.render_line(line) or "" for line in events[2:]) + r.finish(0)

        path = logdir / "agent-grok-20261231-000000.log"
        path.write_text("")
        log = ns["Log"](str(path))
        with open(path, "a") as f:
            f.write(initial)
        out = "\n".join(log.poll())
        assert "session started model=grok-4.7-high" in out, out
        with open(path, "a") as f:
            f.write(rest)
            # A thinking section between visible sections must remain hidden.
            f.write("[assistant]\nAnother visible line.\n[thinking]\nhidden reasoning\n")
            f.write('[tool shell]\n{"command": "cat /tmp/tc-grok-auth/key"}\n')
            f.write("[result] end_turn\n")
        out += "\n" + "\n".join(log.poll())
        assert out.count("session started") == 1, out
        assert "Fixed the proof." in out and "Another visible line." in out, out
        assert "tool read:" in out and "README.md" in out, out
        assert "tool shell: (hidden)" in out, out
        for hidden in ("Checking the file.", "hidden reasoning", "private prompt", "private tool result"):
            assert hidden not in out, out

        raw = logdir / "agent-grok-raw.log"
        raw.write_text(p.stdout)
        raw_out = "\n".join(ns["Log"](str(raw)).poll())
        assert "session started model=grok-4.7-high" in raw_out
        assert "Fixed" in raw_out and "tool read:" in raw_out, raw_out

        claude = follower(script, x.home, "claude")
        cp = logdir / "agent-claude-20261231-000000.log"
        cp.write_text('[session] claude abc model=claude-opus-5-6\n[assistant]\nClaude text\n[tool Read]\n{"file_path":"A.lean"}\n[result] success\n')
        co = "\n".join(claude["Log"](str(cp)).poll())
        assert "session started model=claude-opus-5-6" in co and "Claude text" in co and "tool Read:" in co, co
        assert "grok-4.7-high" not in co, co

        # Launch selection passes the engine only for Grok.
        lines = script.splitlines()
        idx = next(i for i, l in enumerate(lines) if l.strip() == 'if [ "' + "$" + '{ENGINE:-claude}" = grok ]; then'
                   and "follow.py" in lines[i + 1])
        end = next(i for i in range(idx, len(lines)) if lines[i].strip() == "fi")
        block = "\n".join(lines[idx:end + 1])
        executable(x.bin / "nice", '#!/bin/bash\nprintf "%s\\n" "$@" > "$TEST_DIR/follower-args"\n')
        for engine in ("claude", "grok"):
            q = sh(block + "\nwait\n", dict(x.env, ENGINE=engine))
            assert q.returncode == 0, q.stderr
            args = (x.t / "follower-args").read_text().splitlines()
            assert (args[-1] == "grok") == (engine == "grok"), args
    print("ok: live view shows Grok session start, text and tools; hides thinking and key access")



def check_waiting():
    """fresh-check.sh ended after 5 s leaves its request; the next call attaches and reads the answer;
    the grok filing guard refuses to file while the answer is outstanding."""
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        x = Env(t)
        shutil.copy2(ROOT / "worker/machine-check.py", x.d / "machine-check.py")
        (x.d / "fresh-check-prompt.txt").write_text("Read the change.\n")
        repo = x.checkout
        env = dict(x.env, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
        shutil.rmtree(repo / ".git")
        def g(*a):
            subprocess.run(["git", "-C", str(repo), *a], env=env, check=True, capture_output=True)
        g("init", "-q")
        (repo / "A.lean").write_text("def a := 1\n")
        g("add", "A.lean")
        g("commit", "-q", "-m", "base")
        base = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], env=env, check=True,
                              capture_output=True, text=True).stdout.strip()
        g("update-ref", "refs/remotes/origin/main", base)
        (repo / "A.lean").write_text("def a := 2\n")
        stop = t / "stop"
        stub = t / "stub.sh"
        stub.write_text("""#!/bin/bash
store="%s/check"; mkdir -p "$store/loop" "$store/ans"
while [ ! -e "%s" ]; do
  date +%%s > "$store/loop/alive"
  for r in "$store"/req/*/; do
    [ -d "$r" ] || continue
    k=$(basename "$r"); [ -e "$store/ans/$k" ] && continue
    [ -e "$store/seen-$k" ] || date +%%s > "$store/seen-$k"
    if [ $(( $(date +%%s) - $(cat "$store/seen-$k") )) -ge 12 ]; then
      mkdir -p "$store/ans/$k"; echo "FINDING 1 [naming] test finding" > "$store/ans/$k/out.txt"
      echo "ok findings 1" > "$store/ans/$k/status"
    fi
  done
  sleep 1
done
""" % (x.d, stop))
        loop = subprocess.Popen(["bash", str(stub)], env=env)
        try:
            wait(lambda: (x.d / "check/loop/alive").exists())
            script = 'bash "%s/fresh-check.sh"' % x.d
            first = subprocess.Popen(["bash", "--noprofile", "--norc", "-c", script], cwd=repo, env=env,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
            time.sleep(5)
            os.killpg(first.pid, signal.SIGTERM)
            out1 = first.communicate(timeout=10)[0]
            statuses = list((x.d / "check").glob("*.status"))
            assert len(statuses) == 1, (statuses, out1)
            st = statuses[0].read_text()
            assert st.startswith("waiting "), (st, out1)
            key = statuses[0].name[:-7]
            assert any((x.d / "check" / n / key).is_dir() for n in ("req", "run", "ans")), out1
            assert "not available" not in out1, out1

            spec = importlib.util.spec_from_file_location("adapter", ROOT / "worker/grok-adapter.py")
            adapter = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(adapter)
            scripts = x.home / ".local/share/uv/tools/tauceti/lib/python3.12/site-packages/tauceti_worker/scripts"
            scripts.mkdir(parents=True)
            create = scripts / "gh-safe-pr-create"
            executable(create, '#!/usr/bin/env bash\necho "created $*"\n')
            old_home = os.environ.get("HOME")
            os.environ["HOME"] = str(x.home)
            try:
                adapter.install_filing_guard()
            finally:
                if old_home is None:
                    os.environ.pop("HOME", None)
                else:
                    os.environ["HOME"] = old_home
            assert "tc-grok filing guard" in create.read_text()
            adapter.install_filing_guard()
            assert (scripts / "gh-safe-pr-create.tc-grok-real").exists()
            for d in (x.d / "check/req" / key, x.d / "check/run" / key):
                if d.is_dir():
                    (d / "dir.txt").write_text(str(repo.resolve()) + "\n")
            blocked = subprocess.run([str(create), "--repo", "x"], cwd=repo, env=env, text=True, capture_output=True, timeout=20)
            assert blocked.returncode == 1 and "not filed" in blocked.stderr and "created" not in blocked.stdout, (blocked.returncode, blocked.stdout, blocked.stderr)

            second = subprocess.run(["bash", "--noprofile", "--norc", "-c", script], cwd=repo, env=env,
                                    text=True, capture_output=True, timeout=120)
            assert "FINDING 1 [naming] test finding" in second.stdout, (second.stdout, second.stderr)
            assert "not available" not in second.stdout, second.stdout
            assert statuses[0].read_text().startswith("done "), statuses[0].read_text()
            assert len(list((x.d / "check").glob("seen-*"))) == 1
            allowed = subprocess.run([str(create), "--repo", "x"], cwd=repo, env=env, text=True, capture_output=True, timeout=20)
            assert allowed.returncode == 0 and "created --repo x" in allowed.stdout, (allowed.returncode, allowed.stdout, allowed.stderr)
            third = subprocess.run(["bash", "--noprofile", "--norc", "-c", script], cwd=repo, env=env,
                                   text=True, capture_output=True, timeout=60)
            assert "checked already" in third.stdout and "FINDING 1" in third.stdout, third.stdout
        finally:
            stop.touch()
            loop.wait(timeout=10)
    print("ok: fresh-check ended early stays waiting, the next call reads the answer, filing blocked while waiting")

if __name__ == "__main__":
    if os.environ.get("GITHUB_ACTIONS") != "true":
        sys.exit("Run this test on GitHub Actions.")
    import traceback
    failures = []
    workflow = yaml.safe_load((ROOT / ".github/workflows/tc-worker.yml").read_text())
    by = {step.get("name"): step for step in workflow["jobs"]["work"]["steps"]}
    for name, test in (
        ("reader", check_reader),
        ("workflow", check_workflow),
        ("live view", lambda: check_live(by)),
        ("resume", lambda: check_resume(by)),
        ("waiting check", check_waiting),
    ):
        try:
            test()
        except Exception:
            traceback.print_exc()
            failures.append(name)
    if failures:
        sys.exit("failed: " + ", ".join(failures))
    print("all Grok proof tests passed")
