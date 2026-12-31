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


def shape(v, depth=0):
    """Key names and lengths/numeric values only; never string contents."""
    if isinstance(v, dict):
        if depth > 6:
            return "{...%d keys}" % len(v)
        return "{" + ", ".join("%s: %s" % (k, shape(x, depth + 1)) for k, x in v.items()) + "}"
    if isinstance(v, list):
        if not v:
            return "[]"
        kinds = sorted({type(x).__name__ for x in v})
        inner = shape(v[0], depth + 1) if isinstance(v[0], (dict, list)) else "/".join(kinds)
        chars = sum(len(x) for x in v if isinstance(x, str))
        return "[%d items %s%s]" % (len(v), inner, " str_chars=%d" % chars if chars else "")
    if isinstance(v, str):
        return "str(%d)" % len(v)
    if isinstance(v, bool) or v is None:
        return repr(v)
    if isinstance(v, (int, float)):
        return repr(v)
    return type(v).__name__


def tool_parts(e):
    tc = e.get("tool_call")
    if not isinstance(tc, dict):
        return None, {}
    inner = tc.get("tool")
    if isinstance(inner, dict) and isinstance(inner.get("case"), str):
        return inner["case"], inner.get("value") if isinstance(inner.get("value"), dict) else {}
    for k, v in tc.items():
        if k.endswith("ToolCall") and isinstance(v, dict):
            return k, v
    return "unknown", {}


def home_files():
    home = Path(os.path.expanduser("~"))
    found = {}
    for base in (home,):
        for root, dirs, files in os.walk(base):
            dirs[:] = [x for x in dirs if x not in ("versions", ".git", "work", "lean-check", "node_modules")]
            for f in files:
                fp = Path(root) / f
                try:
                    st = fp.stat()
                except OSError:
                    continue
                found[str(fp.relative_to(home))] = (st.st_size, st.st_mtime)
    return found


def report_shapes(d, key, before, after):
    print("--- first completed event of every tool kind: key names and lengths (no contents) ---")
    seen = set()
    kinds = {}
    shell_args = []
    others = {}
    for f in sorted(d.glob("out-*.jsonl"), key=lambda x: int(x.stem.split("-")[1])):
        for raw in f.read_text(errors="replace").splitlines():
            try:
                e = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(e, dict):
                continue
            t = "%s/%s" % (e.get("type"), e.get("subtype"))
            others[t] = others.get(t, 0) + 1
            if e.get("type") != "tool_call":
                continue
            name, data = tool_parts(e)
            kinds[(name, e.get("subtype"))] = kinds.get((name, e.get("subtype")), 0) + 1
            if name and "shell" in name.lower() and isinstance(data.get("args"), dict):
                names = sorted(data["args"].keys())
                if names not in shell_args:
                    shell_args.append(names)
            if e.get("subtype") != "completed" or name in seen:
                continue
            seen.add(name)
            print("tool %s: event keys=%s; tool_call keys=%s" % (name, sorted(e.keys()), sorted((e.get("tool_call") or {}).keys())))
            print("   data: " + safe(shape(data), key)[:3000])
    print("tool kinds seen (name, subtype): count:", ", ".join("%s/%s: %d" % (k[0], k[1], v) for k, v in sorted(kinds.items(), key=str)))
    print("shell tool argument names:", shell_args if shell_args else "no shell call seen")
    print("event types seen:", ", ".join("%s: %d" % kv for kv in sorted(others.items())))
    print("--- files under the home of cursor-agent, new or changed during the run (names and sizes) ---")
    n = 0
    for name in sorted(after):
        if before.get(name) != after[name]:
            n += 1
            if n <= 80:
                print("%s: %d bytes%s" % (safe(name, key), after[name][0], "" if name not in before else " (changed, was %d)" % before[name][0]))
    print("home files new or changed:", n)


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
        numbers = [4173, 8256, 1904, 6382, 2749, 5061]
        for i, w in enumerate(words, 1):
            lines = ["NUMBER: %d" % numbers[i - 1]]
            k = 0
            while sum(len(x) + 1 for x in lines) < 30000:
                k += 1
                lines.append("line %04d of %s: the quick brown fox jumps over the lazy dog %d" % (k, w, k * 7))
            (work / ("file%d-%s.txt" % (i, w))).write_text("\n".join(lines) + "\n")
        prompt = (
            "Do this task step by step. Read files with the file tools, not with shell commands.\n"
            "There are six files: file1-alpha.txt, file2-bravo.txt, file3-charlie.txt, file4-delta.txt, "
            "file5-echo.txt and file6-foxtrot.txt. Each starts with a line 'NUMBER: <number>'.\n"
            "1. For each of the six files, in order, one file at a time: read the file completely and write its number "
            "as the next line of A.txt (A.txt ends with six lines, one number per line, in file order). "
            "After the number of a file is written into A, go on; the file need not stay in mind.\n"
            "2. Then write B.txt from A: B.txt contains one line, the six numbers of A.txt in the same order, separated by single spaces.\n"
            "3. Then run the shell command `sleep 45; echo done` and wait for it to finish; its output must come back with done.\n"
            "4. Reply with the single word done.\n"
            "Never start a command in the background."
        )
        before_home = home_files()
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
        print("hand-overs (note invocations):", len(notes))
        # Reads of the six files, per invocation, from the recorded streams (paths only).
        reads = []
        shells = []
        for c in calls:
            f = d / ("out-%d.jsonl" % c["n"])
            for raw in f.read_text().splitlines() if f.exists() else []:
                try:
                    e = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(e, dict) or e.get("type") != "tool_call" or e.get("subtype") != "completed":
                    continue
                name, data = tool_parts(e)
                args = data.get("args") if isinstance(data.get("args"), dict) else {}
                if name and "read" in name.lower():
                    path = args.get("path", args.get("file_path", args.get("filePath", args.get("target_file"))))
                    base = Path(path).name if isinstance(path, str) else "?"
                    reads.append((c["n"], "note" if c["note"] else "work", base))
                if name and "shell" in name.lower():
                    cmd_text = args.get("command") if isinstance(args.get("command"), str) else ""
                    if "sleep" in cmd_text:
                        result = data.get("result")
                        blob = json.dumps(result)
                        success = result.get("success") if isinstance(result, dict) else None
                        shells.append({
                            "invocation": c["n"], "timeout_arg": args.get("timeout"),
                            "result_kind": sorted(result.keys()) if isinstance(result, dict) else type(result).__name__,
                            "done_in_result": bool(re.search(r"\bdone\b", blob)),
                            "background": isinstance(success, dict) and any(
                                k in success for k in ("backgroundReason", "background_reason", "shellId", "shell_id")),
                        })
        six = ["file%d-%s.txt" % (i, w) for i, w in enumerate(words, 1)]
        print("--- reads (invocation, kind, file) ---")
        for r_ in reads:
            print("invocation %d (%s): read %s" % r_)
        # Note sessions may re-read files to check them for the note; the work sessions are what the rule is about.
        counts = {f: sum(1 for r_ in reads if r_[2] == f and r_[1] == "work") for f in six}
        note_counts = {f: sum(1 for r_ in reads if r_[2] == f and r_[1] == "note") for f in six}
        print("reads per input file in work sessions:", ", ".join("%s: %d" % kv for kv in counts.items()))
        print("reads per input file in note sessions:", ", ".join("%s: %d" % kv for kv in note_counts.items()))
        twice = [f for f, n in counts.items() if n > 1]
        print("input file read twice in work sessions:", ", ".join(twice) if twice else "none")
        print("--- shell command sleep 45 ---")
        for sh in shells:
            print(sh)
        sleep_done = any(sh["done_in_result"] and not sh["background"] for sh in shells)
        print("sleep returned done:", "yes" if sleep_done else "no")
        # Per-session real new tokens (usage input + cache write) against the estimate.
        print("--- per-session real vs estimated new tokens ---")
        for line in err.splitlines():
            m = re.match(r"grok-adapter session (\d+): kind=(\w+) .*usage=(\S+) estimate=(\d+)", line)
            if m:
                u = m.group(3)
                real = u.split("/")[0] if u != "unknown" else "unknown"
                print("session %s kind=%s real_new=%s estimate=%s" % (m.group(1), m.group(2), real, m.group(4)))
        a = (work / "A.txt").read_text() if (work / "A.txt").exists() else None
        b = (work / "B.txt").read_text() if (work / "B.txt").exists() else None
        want_a = "".join("%d\n" % n for n in numbers)
        want_b = " ".join("%d" % n for n in numbers) + "\n"
        def norm(s):
            return None if s is None else "\n".join(x.rstrip() for x in s.strip().splitlines()) + "\n"
        print("file A:", "missing" if a is None else ("correct" if norm(a) == want_a else "wrong"))
        print("file B:", "missing" if b is None else ("correct" if norm(b) == want_b else "wrong"))
        if a is not None and norm(a) != want_a:
            print("A.txt content:", safe(a, key)[:500])
        if b is not None and norm(b) != want_b:
            print("B.txt content:", safe(b, key)[:500])
        print("files in work dir:", ", ".join(sorted(x.name for x in work.iterdir())))
        ok = (rc == 0 and 1 <= len(notes) <= 3 and not twice and sleep_done
              and norm(a) == want_a and norm(b) == want_b)
        try:
            report_shapes(d, key, before_home, home_files())
        except Exception as ex:
            print("shape report failed:", type(ex).__name__)
        print("live hand-over test:", "passed" if ok else "failed")
        return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
