#!/usr/bin/env python3
"""One cheap live hand-over through the adapter with real cursor-agent. Not a proof."""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")
LONG = re.compile(r"[A-Za-z0-9_\-]{24,}")

WRAPPER = r'''#!/usr/bin/env python3
import json, os, subprocess, sys
from pathlib import Path
d = Path(os.environ["HANDOVER_LIVE_DIR"])
a = sys.argv[1:]
resume = next((x.split("=", 1)[1] for x in a if x.startswith("--resume=")), None)
prompt = sys.stdin.read() if "--" not in a else a[a.index("--") + 1]
log = d / "calls.jsonl"
n = len(log.read_text().splitlines()) + 1 if log.exists() else 1
note = prompt.startswith("write a hand-over note:")
with log.open("a") as f:
    f.write(json.dumps({"n": n, "resume": resume, "note": note, "prompt_chars": len(prompt)}) + "\n")
p = subprocess.Popen(["/usr/local/bin/cursor-agent", *a], stdin=subprocess.DEVNULL if "--" in a else subprocess.PIPE,
                     stdout=subprocess.PIPE)
if "--" not in a:
    p.stdin.write(prompt.encode())
    p.stdin.close()
out = d / ("out-%d.jsonl" % n)
with out.open("wb") as f:
    for raw in p.stdout:
        f.write(raw)
        sys.stdout.buffer.write(raw)
        sys.stdout.buffer.flush()
sys.exit(p.wait())
'''


def safe(text, key):
    text = text.replace(key, "***") if key else text
    text = EMAIL.sub("***", text)
    text = LONG.sub("***", text)
    return text.replace("##[", "# [")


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
        d = t / "rec"
        d.mkdir()
        wrapper = t / "cursor-agent-wrapper"
        wrapper.write_text(WRAPPER)
        wrapper.chmod(0o755)
        work = t / "work"
        work.mkdir()
        words = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot"]
        for i, w in enumerate(words, 1):
            lines = ["FIRST-%s-%d" % (w.upper(), i)]
            k = 0
            while sum(len(x) + 1 for x in lines) < 30000:
                k += 1
                lines.append("line %04d of %s: the quick brown fox jumps over the lazy dog %d" % (k, w, k * 7))
            (work / ("file%d-%s.txt" % (i, w))).write_text("\n".join(lines) + "\n")
        prompt = (
            "Do this task step by step, using the file tools (not shell commands).\n"
            "1. Read file1-alpha.txt, file2-bravo.txt and file3-charlie.txt completely.\n"
            "2. Write A.txt containing exactly two lines: the first line of file1-alpha.txt, then the first line of file3-charlie.txt.\n"
            "3. Then read file4-delta.txt, file5-echo.txt and file6-foxtrot.txt completely.\n"
            "4. Then write B.txt containing exactly three lines: the full content of A.txt (its two lines), then the first line of file6-foxtrot.txt.\n"
            "5. Reply with the single word done.\n"
            "Never start a command in the background."
        )
        env = dict(os.environ, HANDOVER_LIVE_DIR=str(d), GROK_TEST_HANDOVER_TOKENS="25000", XAI_API_KEY="unused-plan-key")
        cmd = [
            sys.executable, "-I", str(ROOT / "worker" / "grok-adapter.py"),
            "--cursor-agent", str(wrapper),
            "--api-key-file", str(kf),
            "-p", prompt,
            "-m", "grok-4.7", "--output-format", "streaming-json",
            "--permission-mode", "bypassPermissions", "--sandbox", "off",
            "--no-memory", "--verbatim", "--reasoning-effort", "high",
        ]
        try:
            p = subprocess.run(cmd, cwd=work, env=env, text=True, capture_output=True, timeout=780)
            rc, out, err = p.returncode, p.stdout, p.stderr
        except subprocess.TimeoutExpired as e:
            rc = "timeout"
            out = e.stdout.decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
            err = e.stderr.decode() if isinstance(e.stderr, bytes) else (e.stderr or "")
        print("adapter exit:", rc)
        print("--- adapter stderr (session lines and summary) ---")
        for line in err.splitlines():
            if line.startswith("grok-adapter"):
                print(safe(line, key))
        calls = [json.loads(x) for x in (d / "calls.jsonl").read_text().splitlines()] if (d / "calls.jsonl").exists() else []
        print("--- cursor-agent invocations ---")
        for c in calls:
            print("invocation %d: resume=%s note_prompt=%s prompt_chars=%d" % (
                c["n"], "yes" if c["resume"] else "no", c["note"], c["prompt_chars"]))
        notes = [c for c in calls if c["note"]]
        handover = bool(notes) and any(c["resume"] for c in notes)
        print("hand-over happened:", "yes" if handover else "no")
        for c in notes:
            f = d / ("out-%d.jsonl" % c["n"])
            text, result, sid = [], None, None
            for raw in f.read_text().splitlines() if f.exists() else []:
                try:
                    e = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(e.get("session_id"), str):
                    sid = e["session_id"]
                if e.get("type") == "assistant":
                    for b in (e.get("message") or {}).get("content") or []:
                        if isinstance(b, dict) and isinstance(b.get("text"), str):
                            text.append(b["text"])
                if e.get("type") == "result":
                    result = e.get("result")
            body = result if isinstance(result, str) and result.strip() else "".join(text)
            print("--- hand-over note of invocation %d (resumed: %s, same session as requested: %s) ---" % (
                c["n"], "yes" if c["resume"] else "no", "yes" if sid == c["resume"] else "no"))
            print(safe(body.strip(), key)[:6000] or "(empty)")
            print("--- end of hand-over note ---")
        new_sessions = [c for c in calls if c["resume"] is None and c["n"] > 1]
        print("new session after the note:", "yes" if new_sessions else "no")
        a = (work / "A.txt").read_text() if (work / "A.txt").exists() else None
        b = (work / "B.txt").read_text() if (work / "B.txt").exists() else None
        want_a = "FIRST-ALPHA-1\nFIRST-CHARLIE-3\n"
        want_b = "FIRST-ALPHA-1\nFIRST-CHARLIE-3\nFIRST-FOXTROT-6\n"
        def norm(s):
            return None if s is None else "\n".join(x.rstrip() for x in s.strip().splitlines()) + "\n"
        print("file A:", "missing" if a is None else ("correct" if norm(a) == want_a else "wrong"))
        print("file B:", "missing" if b is None else ("correct" if norm(b) == want_b else "wrong"))
        if a is not None and norm(a) != want_a:
            print("A.txt content:", safe(a, key)[:500])
        if b is not None and norm(b) != want_b:
            print("B.txt content:", safe(b, key)[:500])
        print("files in work dir:", ", ".join(sorted(x.name for x in work.iterdir())))
        ok = rc == 0 and handover and norm(a) == want_a and norm(b) == want_b
        print("live hand-over test:", "passed" if ok else "failed")
        return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
