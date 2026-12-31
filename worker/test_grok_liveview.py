#!/usr/bin/env python3
"""Offline live-view test for the Grok engine; no API usage."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, sys.argv[1])
from tauceti_worker.transcript import AgentTranscriptRenderer

KEY = "test-only-live-key"


def executable(path, text):
    path.write_text(text)
    path.chmod(0o755)


def follower(script, home, engine):
    marker = "cat > \"" + "$RUNNER_TEMP/follow.py\" <<'PY'\n"
    # The marker is written without relying on shell expansion.
    marker = 'cat > "$RUNNER_TEMP/follow.py" <<\'PY\'\n'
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


def main():
    if os.environ.get("GITHUB_ACTIONS") != "true":
        sys.exit("Run this test on GitHub Actions.")
    w = yaml.safe_load((ROOT / ".github/workflows/tc-worker.yml").read_text())
    triggers = w.get("on", w.get(True))
    assert set(triggers) == {"workflow_dispatch"}, triggers
    steps = w["jobs"]["work"]["steps"]
    by = {s.get("name"): s for s in steps}
    count = 0
    for s in steps:
        if "run" in s:
            import re
            script = re.sub(r"\$\{\{.*?\}\}", "placeholder", s["run"])
            q = subprocess.run(["bash", "-n"], input=script, text=True, capture_output=True, timeout=10)
            assert q.returncode == 0, (s.get("name"), q.stderr)
            count += 1
    tryw = yaml.safe_load((ROOT / ".github/workflows/try.yml").read_text())
    assert set(tryw.get("on", tryw.get(True))) == {"workflow_dispatch"}

    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        home = t / "home"
        home.mkdir()
        bindir = t / "bin"
        bindir.mkdir()
        key = t / "key"
        fd = os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(KEY + "\n")
        recorded = (ROOT / "worker/grok-recorded.jsonl").read_text()
        executable(bindir / "cursor-agent", "#!/usr/bin/env python3\nimport sys\nsys.stdout.write(" + repr(recorded) + ")\n")
        env = dict(os.environ, PATH=str(bindir) + os.pathsep + os.environ["PATH"], HOME=str(home))
        p = subprocess.run([
            sys.executable, "-I", str(ROOT / "worker/grok-adapter.py"),
            "--cursor-agent", str(bindir / "cursor-agent"), "--api-key-file", str(key),
            "-p", "prompt", "-m", "grok-4.7", "--output-format", "streaming-json",
            "--permission-mode", "bypassPermissions", "--sandbox", "off", "--no-memory", "--verbatim",
            "--reasoning-effort", "high"], env=env, text=True, capture_output=True, timeout=15)
        assert p.returncode == 0, (p.stdout, p.stderr)
        assert KEY not in p.stdout + p.stderr

        script = by["Worker round"]["run"]
        logdir = home / ".local/share/tauceti/logs/worker1"
        logdir.mkdir(parents=True)
        ns = follower(script, home, "grok")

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
        assert "session started model=grok-4.7-high" in raw_out, raw_out
        assert "Fixed" in raw_out and "tool read:" in raw_out, raw_out

        claude = follower(script, home, "claude")
        cp = logdir / "agent-claude-20261231-000000.log"
        cp.write_text('[session] claude abc model=claude-opus-5-6\n[assistant]\nClaude text\n[tool Read]\n{"file_path":"A.lean"}\n[result] success\n')
        co = "\n".join(claude["Log"](str(cp)).poll())
        assert "session started model=claude-opus-5-6" in co and "Claude text" in co and "tool Read:" in co, co
        assert "grok-4.7-high" not in co, co

        lines = script.splitlines()
        idx = next(i for i, l in enumerate(lines) if l.strip() == 'if [ "' + "$" + '{ENGINE:-claude}" = grok ]; then'
                   and i + 1 < len(lines) and "follow.py" in lines[i + 1])
        end = next(i for i in range(idx, len(lines)) if lines[i].strip() == "fi")
        block = "\n".join(lines[idx:end + 1])
        executable(bindir / "nice", '#!/bin/bash\nprintf "%s\\n" "$@" > "' + str(t / "follower-args") + '"\n')
        for engine in ("claude", "grok"):
            q = subprocess.run(["bash", "-eo", "pipefail", "-c", block + "\nwait\n"],
                               env=dict(env, ENGINE=engine), text=True, capture_output=True, timeout=10)
            assert q.returncode == 0, q.stderr
            args = (t / "follower-args").read_text().splitlines()
            assert (args[-1] == "grok") == (engine == "grok"), args
    print("ok: live view shows Grok session start, text and tools; hides thinking and key access")
    print(f"ok: bash -n on {count} tc-worker steps")


if __name__ == "__main__":
    main()
