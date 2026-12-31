#!/usr/bin/env python3
"""One tiny live request through the adapter."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    if os.environ.get("GITHUB_ACTIONS") != "true":
        sys.exit("Run this test on GitHub Actions.")
    key = os.environ.pop("GROK_BUILD_KEY", "").strip()
    if not key:
        sys.exit("GROK_BUILD_KEY is missing")
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        kf = t / "key"
        fd = os.open(kf, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(key + "\n")
        work = t / "work"
        work.mkdir()
        env = dict(os.environ, XAI_API_KEY="unused-plan-key")
        cmd = [
            sys.executable, "-I", "/usr/local/lib/tc-grok-adapter.py",
            "--cursor-agent", "/usr/local/bin/cursor-agent",
            "--api-key-file", str(kf),
            "-p", "answer ok",
            "-m", "grok-4.7", "--output-format", "streaming-json",
            "--permission-mode", "bypassPermissions", "--sandbox", "off",
            "--no-memory", "--verbatim", "--reasoning-effort", "high",
        ]
        try:
            p = subprocess.run(cmd, cwd=work, env=env, text=True, capture_output=True, timeout=180)
        except subprocess.TimeoutExpired:
            sys.exit("live test timed out after 180 seconds")
        events = []
        for line in p.stdout.splitlines():
            try:
                events.append(json.loads(line))
            except ValueError:
                pass
        text = "".join(e.get("data", "") for e in events if e.get("type") == "text")
        ends = [e for e in events if e.get("type") == "end"]
        errors = [e.get("message", "") for e in events if e.get("type") == "error"]
        print("adapter exit code:", p.returncode)
        print("event types:", ", ".join(e.get("type", "?") for e in events))
        for e in ends:
            print("stop reason:", e.get("stopReason"))
            print("usage:", json.dumps(e.get("usage", {})))
        answer_ok = text.strip().lower().rstrip(".!") == "ok"
        if answer_ok:
            print("answer: ok")
        else:
            print("answer: not exactly ok (content withheld)")
        for error in errors:
            # Only fixed, recognized diagnostics are printed publicly.
            known = [
                "Failed to authenticate. API Error: 401 Invalid authentication credentials",
                "You have hit your usage limit.",
                "You\u2019ve hit the rate limit for your plan.",
                "cursor-agent exited without a final result",
                "grok-adapter: cannot start cursor-agent",
            ]
            if error in known:
                print("error:", error)
            else:
                safe = error.replace(key, "***")
                import re
                safe = re.sub(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+", "***", safe)
                safe = re.sub(r"[A-Za-z0-9_\-]{24,}", "***", safe)
                safe = safe.replace("##[", "# [")
                print("error:", safe[:500])
        return 0 if p.returncode == 0 and ends and ends[-1].get("stopReason") == "end_turn" and answer_ok else 1


if __name__ == "__main__":
    sys.exit(main())
