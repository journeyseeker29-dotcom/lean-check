#!/usr/bin/env python3
"""Run the worker's Grok agent interface through cursor-agent."""

import collections
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import threading
from pathlib import Path

LOGIN = "Failed to authenticate. API Error: 401 Invalid authentication credentials"
LIMIT = "You have hit your usage limit."
RATE = "You\u2019ve hit the rate limit for your plan."
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")
SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGQUIT)


def parse(argv):
    key_file = None
    executable = None
    notes = False
    proof_notes = None
    i = 0

    def fail():
        raise ValueError("invalid adapter arguments")

    def value():
        nonlocal i
        if i >= len(argv):
            fail()
        v = argv[i]
        i += 1
        return v

    def options():
        nonlocal i, key_file, executable, notes, proof_notes
        while i < len(argv):
            a = argv[i]
            if a == "--api-key-file" or a.startswith("--api-key-file="):
                i += 1
                if key_file is not None:
                    fail()
                key_file = a.split("=", 1)[1] if "=" in a else value()
            elif a == "--cursor-agent":
                i += 1
                if executable is not None:
                    fail()
                executable = value()
            elif a == "--worker-notes":
                i += 1
                notes = True
            elif a == "--proof-notes" or a.startswith("--proof-notes="):
                i += 1
                if proof_notes is not None:
                    fail()
                proof_notes = a.split("=", 1)[1] if "=" in a else value()
            else:
                return

    options()
    kind = value()
    if kind not in ("-p", "--prompt-file"):
        fail()
    prompt = value()
    seen = set()
    expected = {
        "-m": {"grok-4.7"},
        "--output-format": {"streaming-json"},
        "--permission-mode": {"bypassPermissions"},
        "--sandbox": {"off"},
        "--reasoning-effort": {"low", "medium", "high"},
    }
    while i < len(argv):
        a = argv[i]
        i += 1
        if a in seen:
            fail()
        seen.add(a)
        if a in expected:
            if value() not in expected[a]:
                fail()
        elif a in ("--no-memory", "--verbatim"):
            continue
        else:
            fail()
    required = {"-m", "--output-format", "--permission-mode", "--sandbox", "--no-memory", "--verbatim"}
    if not required.issubset(seen) or not key_file:
        fail()
    if kind == "--prompt-file":
        with open(prompt, "r", encoding="utf-8", newline="") as f:
            prompt = f.read()
    return prompt, os.path.abspath(key_file), executable, notes, proof_notes


def read_key(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "r", encoding="utf-8") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or stat.S_IMODE(st.st_mode) != 0o600:
            raise ValueError("API key file must be a regular file with mode 600")
        key = f.read().strip()
    if not key:
        raise ValueError("API key file is empty")
    return key


def map_error(message):
    m = message.replace("\u2019", "'").lower()
    if re.search(
        r"authentication required|failed to authenticate|authentication (?:failed|is invalid)|"
        r"unauthenticated|unauthorized|\b401\b|not (?:logged|signed) in|"
        r"invalid (?:api[ _-]?key|authentication|credentials)|"
        r"(?:api[ _-]?key|credentials|auth(?:entication)? token).{0,30}(?:invalid|expired|revoked)|"
        r"(?:expired|revoked).{0,20}(?:api[ _-]?key|credentials)|"
        r"please (?:log|sign) in|run .{0,40}login",
        m,
    ):
        return LOGIN
    if re.search(
        r"usage[ _-]?limit|limit.{0,20}(?:reached|exceeded)|"
        r"(?:hit|reached|exceeded|exhausted).{0,40}(?:limit|usage|allowance|quota)|"
        r"out of (?:usage|requests)|spend(?:ing)? limit|"
        r"(?<!disk )quota exceeded|quota.{0,20}(?:exceeded|exhausted)|"
        r"weekly limit|monthly limit|on-demand usage|enable usage",
        m,
    ):
        return LIMIT
    if re.search(r"rate[ _-]?limit|too many requests|\b429\b|resource[ _-]?exhausted", m):
        return RATE
    status = re.search(r"(?:status(?: code)?|http|api error)[\s:=(]*\b(408|500|502|503|504|529)\b", m)
    if status:
        return f"API Error: {status.group(1)} provider unavailable"
    return message


def usage(raw):
    if not isinstance(raw, dict):
        return {}
    out = {}
    for src, dst in (
        ("inputTokens", "input_tokens"),
        ("outputTokens", "output_tokens"),
        ("cacheReadTokens", "cache_read_input_tokens"),
        ("cacheWriteTokens", "cache_creation_input_tokens"),
        ("reasoningTokens", "reasoning_tokens"),
    ):
        val = raw.get(src, raw.get(dst))
        if type(val) is int:
            out[dst] = val
    return out


class Converter:
    def __init__(self, key):
        self.key = key
        self.session = None
        self.result = None
        self.errors = []
        self.stderr = collections.deque(maxlen=40)
        self.saw_text = False
        self.tools = set()
        self.tool_ids = set()
        self.anonymous_tools = 0
        self.stream_usage = []
        self.result_usage = []

    def clean(self, v):
        if isinstance(v, str):
            v = ANSI.sub("", v)
            if self.key:
                v = v.replace(self.key, "***")
            return EMAIL.sub("***", v)
        if isinstance(v, list):
            return [self.clean(x) for x in v]
        if isinstance(v, dict):
            return {self.clean(k): self.clean(x) for k, x in v.items()}
        return v

    def emit(self, event):
        sys.stdout.write(json.dumps(self.clean(event), ensure_ascii=False) + "\n")
        sys.stdout.flush()

    def tool(self, event):
        tc = event.get("tool_call")
        name, data = "unknown", {}
        if isinstance(tc, dict):
            inner = tc.get("tool")
            if isinstance(inner, dict) and isinstance(inner.get("case"), str):
                name, data = inner["case"], inner.get("value") or {}
            else:
                for k, v in tc.items():
                    if k.endswith("ToolCall") and isinstance(v, dict):
                        name, data = k, v
                        break
        name = re.sub(r"ToolCall$", "", name)
        name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name).lower() or "unknown"
        if not isinstance(data, dict):
            data = {}
        args = data.get("args")
        if not isinstance(args, dict):
            args = {}
        safe = {
            k: v
            for k, v in args.items()
            if k in ("command", "path", "file_path", "filePath", "pattern", "query", "url", "globPattern", "description")
            and isinstance(v, (str, int, float, bool))
        }
        return name, safe, data.get("result")

    def line(self, raw):
        text = raw.decode("utf-8", errors="replace").strip()
        if not text:
            return
        try:
            e = json.loads(text)
        except ValueError:
            self.stderr.append(text[:4000])
            return
        if not isinstance(e, dict):
            return
        if isinstance(e.get("session_id"), str):
            self.session = e["session_id"]
        kind = e.get("type")
        if kind == "system" and e.get("subtype") == "init":
            self.emit({"type": "available_commands", "tools": []})
            # The official renderer writes this as a Grok session marker immediately,
            # before any text or tool call is flushed by the agent.
            self.emit({"type": "session_started", "model": "grok-4.7-high"})
        elif kind == "assistant":
            message = e.get("message")
            content = message.get("content", []) if isinstance(message, dict) else []
            if isinstance(content, str):
                content = [{"type": "text", "text": content}]
            if isinstance(content, list):
                for block in content:
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") == "text" and isinstance(block.get("text"), str):
                        if block["text"]:
                            self.saw_text = True
                            self.emit({"type": "text", "data": block["text"]})
                    elif block.get("type") == "thinking":
                        thought = block.get("thinking", block.get("text"))
                        if isinstance(thought, str) and thought:
                            self.emit({"type": "thought", "data": thought})
        elif kind in ("thinking", "thought"):
            thought = e.get("text", e.get("data"))
            if isinstance(thought, str) and thought:
                self.emit({"type": "thought", "data": thought})
        elif kind == "tool_call":
            name, args, result = self.tool(e)
            cid = e.get("call_id")
            if e.get("subtype") in ("started", "completed"):
                if isinstance(cid, (str, int)):
                    self.tool_ids.add(str(cid))
                elif e.get("subtype") == "started":
                    self.anonymous_tools += 1
            base = {"toolCallId": cid} if isinstance(cid, (str, int)) else {}
            if e.get("subtype") == "started":
                if cid is not None:
                    self.tools.add(str(cid))
                self.emit({"type": "tool_call", "toolName": name, "rawInput": args, **base})
            elif e.get("subtype") == "completed":
                if cid is not None and str(cid) not in self.tools:
                    self.emit({"type": "tool_call", "toolName": name, "rawInput": args, **base})
                failed = isinstance(result, dict) and any(k in result for k in ("error", "rejected", "failure"))
                self.emit({"type": "tool_call_update", **base, "status": "failed" if failed else "completed"})
        elif kind == "usage":
            u = usage(e.get("usage"))
            if u:
                self.stream_usage.append(u)
            if u:
                self.emit({"type": "usage", "usage": u})
        elif kind == "result":
            self.result = e
            u = usage(e.get("usage"))
            if u:
                self.result_usage.append(u)
            if u:
                self.emit({"type": "usage", "usage": u})
            if e.get("is_error") or e.get("subtype") not in (None, "success"):
                err = e.get("error") or e.get("result") or e.get("message") or "cursor-agent reported an error"
                self.errors.append(err if isinstance(err, str) else json.dumps(err))
        elif kind == "error":
            err = e.get("message") or e.get("error") or "cursor-agent reported an error"
            self.errors.append(err if isinstance(err, str) else json.dumps(err))

    def summary(self, started):
        # Dedicated usage events are per call; the final result may repeat their total.
        # Fall back to the final result, where Cursor CLI also reports session usage.
        entries = self.stream_usage or self.result_usage

        def total(*keys):
            return sum(max(0, e.get(k, 0)) for e in entries for k in keys)

        # Cursor CLI's inputTokens excludes cache writes; both are newly processed input.
        new = total("input_tokens", "cache_creation_input_tokens")
        cached = total("cache_read_input_tokens")
        out = total("output_tokens")
        calls = len(self.tool_ids) + self.anonymous_tools
        minutes = max(0.0, time.monotonic() - started) / 60
        print(f"grok-adapter summary: tool_calls={calls} new/cached/out={new}/{cached}/{out} minutes={minutes:.2f}",
              file=sys.stderr, flush=True)

    def finish(self, rc):
        success = (
            rc == 0
            and self.result is not None
            and not self.result.get("is_error")
            and self.result.get("subtype") in (None, "success")
        )
        if success:
            result = self.result.get("result")
            if not self.saw_text and isinstance(result, str) and result:
                self.emit({"type": "text", "data": result})
            end = {"type": "end", "stopReason": "end_turn"}
            if self.session:
                end["sessionId"] = self.session
            u = usage(self.result.get("usage"))
            if u:
                end["usage"] = u
                self.emit(end)
            else:
                self.emit(end)
            return 0

        diagnostics = [*self.errors, *self.stderr]
        message = ""
        # Prefer the terminal diagnostic, while retaining recognition of multiline errors.
        if diagnostics:
            combined = "\n".join(self.clean(d) for d in diagnostics)
            mapped = None
            for d in reversed(diagnostics):
                d = self.clean(d)
                candidate = map_error(d)
                if candidate != d:
                    mapped = candidate
                    break
            if mapped is None:
                candidate = map_error(combined)
                if candidate != combined:
                    mapped = candidate
            message = mapped or self.clean(self.errors[-1] if self.errors else diagnostics[-1])
        if not message:
            message = f"cursor-agent exited with status {rc}" if rc else "cursor-agent exited without a final result"
        self.emit({"type": "error", "message": message})
        return rc if rc != 0 else 1


def child_environment():
    env = dict(os.environ)
    remove = {
        "XAI_API_KEY",
        "GROK_CODE_XAI_API_KEY",
        "GROK_BUILD_KEY",
        "CURSOR_API_KEY",
        "CURSOR_API_KEY_FILE",
        "CURSOR_AUTH_TOKEN",
        "CURSOR_AUTH_TOKEN_FILE",
        "CURSOR_SERVICE_ACCOUNT_KEY",
        "GROK_BUILD_API_KEY",
        "GROK_BUILD_API_KEY_FILE",
        "GROK_BUILD_AUTH_TOKEN",
        "GROK_BUILD_AUTH_TOKEN_FILE",
        "GROK_BUILD_SERVICE_ACCOUNT_KEY",
        "CURSOR_TOKEN_COMMAND",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "ANTHROPIC_API_KEY",
    }
    for name in remove:
        env.pop(name, None)
    return env


def main(argv):
    try:
        prompt, key_file, executable, notes, proof_notes = parse(argv)
    except (ValueError, OSError):
        print("grok-adapter: invalid arguments or unreadable prompt file", file=sys.stderr)
        return 2

    try:
        key = read_key(key_file)
    except (ValueError, OSError):
        Converter("").emit({"type": "error", "message": LOGIN})
        print("grok-adapter: cannot read a nonempty API key from a mode-600 file", file=sys.stderr)
        return 1

    c = Converter(key)
    if notes:
        home = Path(os.environ.get("HOME", os.path.expanduser("~")))
        p = Path(os.environ.get("CLAUDE_CONFIG_DIR") or str(home / ".claude")) / "CLAUDE.md"
        try:
            if p.is_file() and not p.is_symlink():
                note = p.read_text(encoding="utf-8")
                if note.strip() and note.strip() not in prompt:
                    prompt += "\n\n" + note
        except (OSError, UnicodeError):
            print("grok-adapter: could not read worker repair notes", file=sys.stderr)

    if proof_notes is not None and proof_notes.strip() and proof_notes.strip() not in prompt:
        prompt += "\n\n" + proof_notes

    executable = executable or shutil.which("cursor-agent") or "cursor-agent"
    cmd = [
        executable, "-p", "--force", "--trust",
        "--model", "grok-4.7-high", "--output-format", "stream-json",
        "--api-key-file", key_file,
    ]
    encoded = prompt.encode("utf-8")
    use_stdin = len(encoded) > 64 * 1024 or prompt.startswith("-")
    if not use_stdin:
        cmd += ["--", prompt]

    child = None
    pending = []

    def handle(sig, _frame):
        pending.append(sig)
        if child is not None:
            try:
                child.send_signal(sig)
            except ProcessLookupError:
                pass

    for sig in SIGNALS:
        signal.signal(sig, handle)

    with tempfile.TemporaryFile() as inp:
        if use_stdin:
            inp.write(encoded)
            inp.seek(0)
        mask = signal.pthread_sigmask(signal.SIG_BLOCK, SIGNALS)
        try:
            try:
                # Stay in the worker's process group so its cleanup reaches all descendants.
                started = time.monotonic()
                child = subprocess.Popen(
                    cmd,
                    cwd=os.getcwd(),
                    env=child_environment(),
                    stdin=inp if use_stdin else subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    preexec_fn=lambda: signal.pthread_sigmask(signal.SIG_SETMASK, mask),
                )
            except OSError:
                c.emit({"type": "error", "message": "grok-adapter: cannot start cursor-agent"})
                return 127
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, mask)

        def drain():
            for raw in iter(child.stderr.readline, b""):
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                if line.strip():
                    c.stderr.append(c.clean(line)[:4000])

        reader = threading.Thread(target=drain, daemon=True)
        reader.start()
        try:
            for raw in child.stdout:
                c.line(raw)
            rc = child.wait()
        except BaseException:
            if child.poll() is None:
                child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=5)
            c.summary(started)
            raise
        reader.join(timeout=5)
        child.stdout.close()
        if not reader.is_alive():
            child.stderr.close()

    code = c.finish(rc)
    c.summary(started)
    if code < 0:
        sig = -code
        if sig not in (signal.SIGKILL, signal.SIGSTOP):
            signal.signal(sig, signal.SIG_DFL)
        sys.stdout.flush()
        sys.stderr.flush()
        os.kill(os.getpid(), sig)
        return 128 + sig
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
