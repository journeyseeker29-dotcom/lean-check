#!/usr/bin/env python3
"""Run the worker's Grok agent interface through cursor-agent."""

import collections
import contextlib
import json
import os
import re
import shlex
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
            elif a == "--no-handover":
                # The bot bridge: a resumed session there is a NEW helper that knows nothing of the old one, so a
                # hand-over would cost two fresh starts. One helper does the whole task (60 steps, bot-bridge.py).
                i += 1
                global MAX_HANDOVERS
                MAX_HANDOVERS = 0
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


CONTEXT_LIMIT = 110_000
if os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("GROK_TEST_HANDOVER_TOKENS", "").isdigit():
    # Live hand-over test only: a lower limit.
    CONTEXT_LIMIT = max(1000, int(os.environ["GROK_TEST_HANDOVER_TOKENS"]))
HANDOVER_PROMPT = ("write a hand-over note: goal, target and claim, what is done, files, "
                   "open errors, next steps, checks already passed; nothing else")
CONTINUE_PROMPT = ("the files in the working copy are yours, go on; do not claim or start again. "
                   "Files listed in the note as read: do not read them again unless you need a line you do not have.")
# At most this many hand-overs in one run; after that the session just continues.
MAX_HANDOVERS = 6
SHELL_SENTENCE = "Every command is waited for to its end, however long it takes."
STOP_GRACE = 10
HANDOVER_TIMEOUT = 600
# Estimate of one model call: the conversation it resends (chars/4) plus a fixed start.
START_TOKENS = 12_000
# A shell command that cursor-agent moved to the background keeps running after its tool call
# "completed". No hand-over while one is alive, but never hold a due hand-over longer than this.
BACKGROUND_WAIT = 20 * 60
if os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("GROK_TEST_BACKGROUND_WAIT", "").isdigit():
    # Offline tests only: a shorter wait limit.
    BACKGROUND_WAIT = int(os.environ["GROK_TEST_BACKGROUND_WAIT"])
# A backgrounded final verification or full build may run longer than the ordinary wait.
BACKGROUND_LONG_WAIT = 90 * 60
BACKGROUND_REASONS = {"TIMEOUT", "USER_REQUEST", 1, 2}
# Second limit, independent of size: hand over after this many rounds in one work session.
ROUND_LIMIT = 40
if os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("GROK_TEST_HANDOVER_ROUNDS", "").isdigit():
    # Offline tests only: a lower round limit.
    ROUND_LIMIT = max(1, int(os.environ["GROK_TEST_HANDOVER_ROUNDS"]))
# The stream does not carry the text of files read by the read tool (only fileSize, totalLines and
# readRange), so the size of a read comes from the result's fileSize or from the file on disk.
# Shell or grep results without any text or length count as this many tokens.
UNKNOWN_RESULT_TOKENS = 1500
# Estimate of the new (uncached) tokens of one session: the conversation at its end plus this start.
NEW_START_TOKENS = 15_500


def tool_data(event):
    """(tool name, data dict with args and result) of a tool_call event."""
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
    return name, data if isinstance(data, dict) else {}


def text_chars(value):
    """Characters of the strings inside a result."""
    if isinstance(value, str):
        return len(value)
    if isinstance(value, list):
        return sum(text_chars(v) for v in value)
    if isinstance(value, dict):
        return sum(text_chars(v) for v in value.values())
    return 0


def length_fields(value):
    """Sum of numeric fields whose name says length, size or bytes."""
    total = 0
    if isinstance(value, list):
        return sum(length_fields(v) for v in value)
    if isinstance(value, dict):
        for k, v in value.items():
            if type(v) is int and re.search(r"length|size|bytes", str(k), re.I) and not re.search(r"file", str(k), re.I):
                total += max(0, v)
            elif isinstance(v, (dict, list)):
                total += length_fields(v)
    return total


def read_chars(data):
    """Characters a read tool call put into the conversation when its result carries no text."""
    args = data.get("args") if isinstance(data.get("args"), dict) else {}
    result = data.get("result") if isinstance(data.get("result"), dict) else {}
    success = result.get("success") if isinstance(result.get("success"), dict) else {}
    rng = success.get("readRange", success.get("read_range"))
    start = end = None
    if isinstance(rng, dict):
        start = rng.get("startLine", rng.get("start_line"))
        end = rng.get("endLine", rng.get("end_line"))
    offset = args.get("offset")
    limit = args.get("limit")
    partial = (type(start) is int and type(end) is int and type(success.get("totalLines")) is int
               and (start > 1 or end < success["totalLines"])) or type(limit) is int
    path = args.get("path", args.get("file_path", args.get("filePath")))
    lines = None
    if isinstance(path, str) and path:
        try:
            with open(path, "rb") as f:
                raw = f.read(64 * 1024 * 1024)
            lines = raw.splitlines(keepends=True)
        except OSError:
            lines = None
    if lines is not None:
        first = 1
        if type(start) is int:
            first = start
        elif type(offset) is int:
            first = offset if offset >= 1 else 1
        last = len(lines)
        if type(end) is int:
            last = end
        elif type(limit) is int:
            last = first + limit - 1
        return sum(len(x) for x in lines[max(0, first - 1):max(0, last)])
    size = success.get("fileSize", success.get("file_size"))
    if type(size) is int and size >= 0:
        total = success.get("totalLines", success.get("total_lines"))
        if partial and type(start) is int and type(end) is int and type(total) is int and total > 0:
            return size * max(0, min(end, total) - start + 1) // total
        return size
    return 0


def result_chars(event):
    """Characters one completed tool call added to the conversation."""
    name, data = tool_data(event)
    result = data.get("result")
    chars = content_chars(result)
    if name == "read":
        # The real read result has strings (path, contentBlobId) but no file text.
        success = result.get("success") if isinstance(result, dict) else None
        if not (isinstance(success, dict) and isinstance(success.get("content"), str) and success["content"]):
            chars += read_chars(data)
        return chars
    if name in ("shell", "grep") and text_chars(result) == 0:
        lengths = length_fields(result)
        chars += lengths if lengths else UNKNOWN_RESULT_TOKENS * 4
    return chars


def shell_background_id(event):
    """Shell id of a completed shell call that was moved to the background, else None."""
    tc = event.get("tool_call")
    data = None
    if isinstance(tc, dict):
        inner = tc.get("tool")
        if isinstance(inner, dict) and inner.get("case") == "shellToolCall":
            data = inner.get("value")
        elif isinstance(tc.get("shellToolCall"), dict):
            data = tc["shellToolCall"]
    if not isinstance(data, dict):
        return None
    args = data.get("args") if isinstance(data.get("args"), dict) else {}
    result = data.get("result") if isinstance(data.get("result"), dict) else {}
    success = result.get("success") if isinstance(result.get("success"), dict) else {}
    reason = success.get("backgroundReason", success.get("background_reason"))
    shell_id = success.get("shellId", success.get("shell_id"))
    flagged = args.get("isBackground", args.get("is_background")) is True
    if reason in BACKGROUND_REASONS or (flagged and shell_id not in (None, 0)):
        if shell_id not in (None, 0):
            return str(shell_id)
        cid = event.get("call_id")
        return "call:" + str(cid)
    return None


def long_background_command(command):
    """Whether a shell command runs the final verification or a full lake build."""
    if not isinstance(command, str):
        return False
    command = command.strip()
    prefixed = re.match(r"set\s+-o\s+pipefail(?=$|[\s;&])", command)
    if prefixed:
        if re.search(r"""tauceti-local-checks["']?\s+["']?verify(?![\w-])""", command):
            return True
        if re.search(r"\btauceti_worker\b", command) and re.search(r"\bverify\b", command):
            return True

    # Redirections are not build targets; remove them before splitting at shell operators.
    cleaned = re.sub(
        r"""(?:\d+|&)?(?:>>?|<)(?:&(?:\d+|-)|\s*(?:"[^"]*"|'[^']*'|[^\s;&|<>]+))""",
        " ", command)
    for segment in re.split(r"[;&|\n()]+", cleaned):
        try:
            tokens = shlex.split(segment)
        except ValueError:
            tokens = segment.split()
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tok) or tok in ("time", "exec", "command", "env", "nohup"):
                i += 1
            elif tok == "timeout":
                i += 1
                while i < len(tokens) and tokens[i].startswith("-"):
                    i += 1
                i += 1  # duration
            else:
                break
        tokens = tokens[i:]
        if not tokens:
            continue
        program = tokens[0].rsplit("/", 1)[-1]
        rest = tokens[1:]
        if program in ("bash", "sh") and len(rest) >= 2:
            for j, arg in enumerate(rest[:-1]):
                if arg.startswith("-") and not arg.startswith("--") and "c" in arg[1:]:
                    if long_background_command(rest[j + 1]):
                        return True
                    break
                if not arg.startswith("-"):
                    break
        executable = program
        if program.startswith("python"):
            j = 0
            while j < len(rest) and rest[j].startswith("-"):
                j += 1
            if j < len(rest):
                executable = rest[j].rsplit("/", 1)[-1]
        if executable == "tauceti-verify":
            return True
        if program == "lake":
            j = 0
            # Lake options may precede the build subcommand.
            while j < len(rest) and rest[j].startswith("-"):
                j += 1
            if j < len(rest) and rest[j] == "build":
                args = rest[j + 1:]
                targets = []
                k = 0
                while k < len(args):
                    arg = args[k]
                    if arg in ("-K", "-d", "--dir", "-R", "--root"):
                        k += 2
                        continue
                    if arg == "--" or not arg.startswith("-"):
                        if arg != "--":
                            targets.append(arg)
                    k += 1
                if not targets:
                    return True
    return False


def background_command(event):
    _, data = tool_data(event)
    args = data.get("args") if isinstance(data.get("args"), dict) else {}
    result = data.get("result") if isinstance(data.get("result"), dict) else {}
    success = result.get("success") if isinstance(result.get("success"), dict) else {}
    for container in (args, success):
        command = container.get("command")
        if isinstance(command, str) and command:
            return command
    return ""


def content_chars(value):
    if isinstance(value, str):
        return len(value)
    if isinstance(value, list):
        return sum(content_chars(v) for v in value)
    if isinstance(value, dict):
        return sum(content_chars(v) for v in value.values())
    if type(value) in (int, float):
        return len(str(value))
    return 0


def sync_work():
    # Flush changed working files and the Git index to disk without changing the working copy.
    deadline = time.monotonic() + 5

    def git(*args):
        q = subprocess.run(["git", "--no-optional-locks", *args], stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           timeout=max(0.1, deadline - time.monotonic()), check=False)
        if q.returncode:
            raise OSError("git unavailable")
        return os.fsdecode(q.stdout)

    def flush(path):
        try:
            st = os.lstat(path)
            if stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode):
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
        except OSError:
            pass

    try:
        base = Path(git("rev-parse", "--show-toplevel").rstrip("\n"))
        status = git("status", "--porcelain=v1", "-z", "--untracked-files=all").split("\0")
        directories = {base}
        entries = iter(status)
        for entry in entries:
            if time.monotonic() > deadline:
                return
            if len(entry) < 4:
                continue
            path = base / entry[3:]
            if "R" in entry[:2] or "C" in entry[:2]:
                next(entries, None)
            try:
                if stat.S_ISREG(os.lstat(path).st_mode):
                    flush(path)
                    directories.add(path.parent)
            except OSError:
                pass
        flush(Path(git("rev-parse", "--absolute-git-dir").rstrip("\n")) / "index")
        for directory in directories:
            if time.monotonic() > deadline:
                break
            flush(directory)
    except (OSError, subprocess.SubprocessError):
        pass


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
        self.conversation_chars = 0
        self.counted = set()
        self.open_calls = set()
        self.open_anonymous = 0
        self.rounds = 0
        self.reading_calls = 0
        self.calls_before_edit = 0
        self.seen_edit = False
        # Per cursor-agent invocation ("session"): rounds and the conversation size at each round.
        self.sessions = []
        self.session_open = False
        self.s_calls = 0
        self.s_rounds = 0
        self.s_round_chars = []
        self.s_open = set()
        self.s_open_anon = 0
        self.s_counted = set()
        self.s_tools_done = False
        self.s_text_after_tools = False
        self.s_note = False

    def session_call(self, event):
        # Same round rule as count_call, but counted inside one invocation only.
        cid = event.get("call_id")
        subtype = event.get("subtype")
        if subtype not in ("started", "completed"):
            return
        known = isinstance(cid, (str, int))
        if known:
            if str(cid) in self.s_counted:
                if subtype == "completed":
                    self.s_open.discard(str(cid))
                return
            self.s_counted.add(str(cid))
            if subtype == "started":
                self.s_open.add(str(cid))
        elif subtype == "completed" and self.s_open_anon:
            self.s_open_anon -= 1
            return
        elif subtype == "started":
            self.s_open_anon += 1
        if len(self.s_open) + self.s_open_anon <= (1 if subtype == "started" or not known else 0):
            self.s_rounds += 1
            self.s_round_chars.append(self.conversation_chars)

    def count_call(self, event):
        # One count per call: its "started" event, or its "completed" event when no start was seen.
        cid = event.get("call_id")
        subtype = event.get("subtype")
        if subtype not in ("started", "completed"):
            return
        if isinstance(cid, (str, int)):
            if str(cid) in self.counted:
                if subtype == "completed":
                    self.open_calls.discard(str(cid))
                return
            self.counted.add(str(cid))
            if subtype == "started":
                self.open_calls.add(str(cid))
        elif subtype == "completed" and self.open_anonymous:
            self.open_anonymous -= 1
            return
        elif subtype == "started":
            self.open_anonymous += 1
        # A round is one moment with tool calls: calls that start while an earlier call is still open
        # belong to the same round.
        if len(self.open_calls) + self.open_anonymous <= (1 if subtype == "started" or not isinstance(cid, (str, int)) else 0):
            self.rounds += 1
        name = self.tool(event)[0]
        if name in ("read", "grep", "glob", "search", "sem_search", "ls"):
            self.reading_calls += 1
        if name in ("edit", "write", "multi_edit", "delete", "apply_patch", "edit_file", "write_file"):
            self.seen_edit = True
        elif not self.seen_edit:
            self.calls_before_edit += 1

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
            self.count_call(e)
            if self.session_open:
                self.session_call(e)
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
        print(f"grok-adapter summary: tool_calls={calls} new/cached/out={new}/{cached}/{out} minutes={minutes:.2f}"
              f" rounds={self.rounds} reading_calls={self.reading_calls}"
              f" calls_before_first_edit={self.calls_before_edit} conversation_tokens={self.conversation_chars // 4}"
              f" sessions={len(self.sessions)} unknown={sum(1 for x in self.sessions if x['usage'] is None)}"
              f" estimate={sum(x['estimate'] for x in self.sessions)}",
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


class RunConverter(Converter):
    """Present several cursor-agent invocations to the worker as one run."""

    def __init__(self, key):
        super().__init__(key)
        self.announced = set()
        self.saved_usage = []
        self.saved_calls = 0
        self.runs = 0
        self.note_run = False
        self.stopping = False
        self.active = set()
        self.active_anonymous = 0
        self.chars = 0
        self.threshold = CONTEXT_LIMIT
        self.current_prompt = ""
        self.seen_user = False
        self.note_parts = []
        self.run_saw_text = False
        self.last_event = None
        self.launched = False
        self.background = {}
        self.background_long = set()
        self.background_due = None
        self.after_handover = False
        self.handovers = 0
        self.s_note_text = 0
        self.s_note_result = 0

    def emit(self, event):
        kind = event.get("type")
        if kind in ("available_commands", "session_started"):
            if kind in self.announced:
                return
            self.announced.add(kind)
        if self.note_run:
            # The hand-over note belongs to the next session, not to the worker's answer.
            if kind != "usage":
                return
        super().emit(event)

    def begin(self, prompt, note_run=False):
        self.runs += 1
        self.result = None
        self.errors = []
        self.stderr = collections.deque(maxlen=40)
        self.session = None
        self.tools = set()
        self.active = set()
        self.active_anonymous = 0
        self.stream_usage = []
        self.result_usage = []
        self.tool_ids = set()
        self.anonymous_tools = 0
        self.note_run = note_run
        self.stopping = False
        self.current_prompt = prompt
        self.seen_user = False
        self.note_parts = []
        self.run_saw_text = False
        self.last_event = None
        self.session_open = True
        self.launched = False
        self.s_calls = 0
        self.s_rounds = 0
        self.s_round_chars = []
        self.s_open = set()
        self.s_open_anon = 0
        self.s_counted = set()
        self.s_tools_done = False
        self.s_text_after_tools = False
        self.s_note = note_run
        self.s_start_chars = None
        self.s_base_chars = self.chars
        self.s_note_text = 0
        self.s_note_result = 0
        self.conversation_chars = self.chars
        self.background = {}
        self.background_long = set()
        self.background_due = None

    def end_run(self):
        if self.session_open:
            self.session_open = False
            if self.launched:
                self.close_session()
        self.saved_usage.extend(self.stream_usage or self.result_usage)
        self.saved_calls += len(self.tool_ids) + self.anonymous_tools
        self.stream_usage = []
        self.result_usage = []
        self.tool_ids = set()
        self.anonymous_tools = 0

    def close_session(self):
        start = len(self.current_prompt) if self.s_start_chars is None else self.s_start_chars
        sizes = [start] + list(self.s_round_chars[1:])
        if self.s_text_after_tools:
            # The final answer after the last tool round is one more model call.
            sizes.append(self.chars)
        rounds = len(sizes)
        # New tokens: every part of the conversation is processed uncached once; resent parts are cached.
        estimate = max(0, self.chars) // 4 + NEW_START_TOKENS
        if self.s_note:
            # A note session resumes the old conversation, whose size is not new: count only the
            # note prompt and the note answer.
            estimate = (len(HANDOVER_PROMPT) + max(self.s_note_text, self.s_note_result)) // 4 + NEW_START_TOKENS
        entries = self.stream_usage or self.result_usage
        if entries:
            def total(*keys):
                return sum(max(0, e.get(k, 0)) for e in entries for k in keys)
            usage_text = "%d/%d/%d" % (total("input_tokens", "cache_creation_input_tokens"),
                                       total("cache_read_input_tokens"), total("output_tokens"))
            known = True
        else:
            usage_text, known = "unknown", False
        calls = len(self.tool_ids) + self.anonymous_tools
        n = len(self.sessions) + 1
        self.sessions.append({"usage": usage_text if known else None, "estimate": estimate})
        print(f"grok-adapter session {n}: kind={'note' if self.s_note else 'work'} calls={calls} rounds={rounds}"
              f" size_end={self.chars // 4} usage={usage_text} estimate={estimate}",
              file=sys.stderr, flush=True)

    def line(self, raw):
        try:
            e = json.loads(raw.decode("utf-8", errors="replace").strip())
        except ValueError:
            e = None
        self.last_event = e if isinstance(e, dict) else None
        if isinstance(e, dict) and self.note_run and e.get("type") == "result" and isinstance(e.get("result"), str):
            self.s_note_result = len(e["result"])
        if self.session_open and self.s_start_chars is None:
            self.s_start_chars = self.chars
        super().line(raw)
        if not isinstance(e, dict):
            self.conversation_chars = self.chars
            return
        kind = e.get("type")
        if kind == "user":
            message = e.get("message")
            content = message.get("content", []) if isinstance(message, dict) else []
            texts = []
            if isinstance(content, str):
                texts = [content]
            elif isinstance(content, list):
                texts = [b["text"] for b in content
                         if isinstance(b, dict) and isinstance(b.get("text"), str)]
            text = "".join(texts)
            # The initial prompt is already counted; the first user event is Cursor's echo.
            if not self.seen_user:
                self.seen_user = True
            else:
                self.chars += len(text)
        elif kind == "assistant":
            message = e.get("message")
            content = message.get("content", []) if isinstance(message, dict) else []
            if isinstance(content, str):
                content = [{"type": "text", "text": content}]
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str):
                        self.chars += len(block["text"])
                        if block["text"]:
                            self.run_saw_text = True
                            if self.note_run:
                                self.note_parts.append(block["text"])
                                self.s_note_text += len(block["text"])
        elif kind == "tool_call":
            cid = e.get("call_id")
            subtype = e.get("subtype")
            if subtype == "started":
                if cid is not None:
                    self.active.add(str(cid))
                else:
                    self.active_anonymous += 1
            elif subtype == "completed":
                if cid is not None:
                    self.active.discard(str(cid))
                elif self.active_anonymous:
                    self.active_anonymous -= 1
                self.chars += result_chars(e)
                self.s_tools_done = True
                self.s_text_after_tools = False
                shell_id = shell_background_id(e)
                if shell_id is not None:
                    self.background[shell_id] = time.monotonic()
                    if long_background_command(background_command(e)):
                        self.background_long.add(shell_id)
                    else:
                        self.background_long.discard(shell_id)
            if subtype == "completed" and self.tool(e)[0] == "await":
                self.await_finished(e)
        elif kind == "system" and e.get("subtype") == "task_notification":
            # cursor-agent reports a finished background shell here; task_id is its shell id.
            detail = e.get("detail")
            if not (isinstance(detail, str) and "still running" in detail.lower()):
                self.background.pop(str(e.get("task_id")), None)
        elif kind == "system" and e.get("subtype") == "background_shell_timeout":
            self.background.clear()
        if kind == "tool_call" and e.get("subtype") == "started":
            self.s_text_after_tools = False
        elif kind == "assistant" and self.s_tools_done and self.run_saw_text:
            self.s_text_after_tools = True
        self.conversation_chars = self.chars

    def await_finished(self, event):
        result = self.tool(event)[2]
        if not isinstance(result, dict):
            return
        for container in (result, result.get("success")):
            if not isinstance(container, dict):
                continue
            for key in ("complete", "success"):
                done = container.get(key)
                if key == "success" and isinstance(done, dict) and "complete" in done:
                    done = done.get("complete")
                elif key == "success":
                    continue
                if isinstance(done, dict):
                    task = done.get("taskId", done.get("task_id"))
                    if task is not None:
                        self.background.pop(str(task), None)

    def background_alive(self):
        return bool(self.background)

    def idle(self):
        return not self.active and self.active_anonymous == 0

    def should_handover(self):
        e = self.last_event
        if not e or self.note_run or self.result is not None or self.errors:
            return False
        if self.handovers >= MAX_HANDOVERS:
            return False
        if not self.session or not self.idle():
            return False
        if self.after_handover:
            # Counted from this session's own start, not from the start of the run.
            below = self.chars - self.s_base_chars <= CONTEXT_LIMIT * 4
        else:
            below = self.chars <= self.threshold * 4
        if below and self.s_rounds < ROUND_LIMIT:
            return False
        kind = e.get("type")
        boundary = (kind == "tool_call" and e.get("subtype") == "completed") or kind == "assistant"
        if self.background_alive():
            if boundary and self.background_due is None:
                self.background_due = time.monotonic()
            wait = BACKGROUND_WAIT
            if any(shell_id in self.background_long for shell_id in self.background):
                wait = BACKGROUND_LONG_WAIT
            if self.background_due is None or time.monotonic() - self.background_due < wait:
                return False
            # Waited long enough: hand over at this event even if the command is still alive.
            return True
        if self.background_due is not None:
            # The background command ended after a hand-over became due.
            self.background_due = None
            return True
        return boundary

    def totals(self):
        entries = list(self.saved_usage) + list(self.stream_usage or self.result_usage)
        out = {}
        for entry in entries:
            for k, v in entry.items():
                if type(v) is int:
                    out[k] = out.get(k, 0) + max(0, v)
        return out

    def summary(self, started):
        self.conversation_chars = self.chars
        current_stream, current_result = self.stream_usage, self.result_usage
        current_ids, current_anon = self.tool_ids, self.anonymous_tools
        self.stream_usage = list(self.saved_usage) + list(current_stream or current_result)
        self.result_usage = []
        self.anonymous_tools = current_anon + self.saved_calls
        try:
            super().summary(started)
        finally:
            self.stream_usage, self.result_usage = current_stream, current_result
            self.tool_ids, self.anonymous_tools = current_ids, current_anon



GUARD_MARK = "# tc-grok filing guard"
GUARD_BODY = r"""#!/usr/bin/env bash
# tc-grok filing guard
# Engine grok: no pull request is filed while the answer of the check before filing is outstanding.
real="$TC_GROK_REAL_CREATE"
store="${RUNNER_TEMP:-}/worker/check"
if [ -n "${RUNNER_TEMP:-}" ] && [ -d "$store" ]; then
  for f in "$store"/*.status; do
    [ -f "$f" ] || continue
    case "$(head -c 20 "$f" 2>/dev/null)" in
      waiting*|begun*)
        key=$(basename "$f" .status); here=$(pwd -P)
        for d in "$store/req/$key/dir.txt" "$store/run/$key/dir.txt"; do
          [ -f "$d" ] || continue
          [ "$(head -c 4100 "$d" | head -1)" = "$here" ] || continue 2
        done
        echo "gh-safe-pr-create: not filed: the check before filing has no answer yet (its request is still waiting). Run fresh-check.sh again from the root of the checkout, with timeout (ms) 1200000, read all of its answer, fix what is right, and only then file." >&2
        exit 1 ;;
    esac
  done
fi
exec "$real" "$@"
"""


def install_filing_guard():
    """Engine grok only (this adapter): put a guard in front of gh-safe-pr-create, which opens the pull request.

    The guard refuses while a status line of the check before filing says begun or waiting. It never stops a
    filing otherwise, and any failure to install it leaves the script as it was.
    """
    try:
        home = Path(os.environ.get("HOME", os.path.expanduser("~")))
        scripts = sorted(home.glob(".local/share/uv/tools/tauceti/lib/python*/site-packages/tauceti_worker/scripts"))
        for d in scripts:
            target = d / "gh-safe-pr-create"
            real = d / "gh-safe-pr-create.tc-grok-real"
            if not target.is_file() or target.is_symlink():
                continue
            head = target.read_text(encoding="utf-8", errors="replace")[:200]
            if GUARD_MARK in head:
                continue
            if real.exists():
                continue
            os.replace(target, real)
            body = GUARD_BODY.replace('real="$TC_GROK_REAL_CREATE"', "real=" + shlex.quote(str(real)))
            target.write_text(body, encoding="utf-8")
            target.chmod(0o755)
    except (OSError, UnicodeError):
        print("grok-adapter: the filing guard of the check before filing was not installed", file=sys.stderr)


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


REPAIR_BUDGET = (
    "Aim at 25 calls for the whole repair. Read the review once and only the files it names; "
    "at most 12 reading or search calls; plan the answer to ALL findings, then one pass of edits, "
    "one build, one correction pass, the final verification once."
)


def repair_notes(text):
    """Replace the proof budget with the smaller repair budget; keep general advice that fits repairs."""
    match = re.search(
        r"Aim at 70 calls for the whole task\. 1\. Reading budget: [^\n]*?(?= 2\. Think the proof through)",
        text,
    )
    if not match:
        return text
    retained = (
        " In every answer at most 4 calls; every search limited to the needed lines (rg -n -m 20), "
        "every read to at most 120 lines. Look up a name only when you are about to use it."
    )
    rest = text[match.end():]
    for number, start in (
        (2, "Think the proof through"),
        (3, "After a build read ALL errors"),
        (4, "Never start a build while one is running"),
        (5, "If the same error survives three corrections"),
        (6, "No call only to look at the state"),
    ):
        rest = rest.replace(f" {number}. {start}", f" {number - 1}. {start}", 1)
    return text[:match.start()] + REPAIR_BUDGET + retained + rest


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

    added_notes = False
    if notes:
        home = Path(os.environ.get("HOME", os.path.expanduser("~")))
        p = Path(os.environ.get("CLAUDE_CONFIG_DIR") or str(home / ".claude")) / "CLAUDE.md"
        try:
            if p.is_file() and not p.is_symlink():
                note = p.read_text(encoding="utf-8")
                if note.strip() and note.strip() not in prompt:
                    prompt += "\n\n" + SHELL_SENTENCE + "\n\n" + note
                    added_notes = True
        except (OSError, UnicodeError):
            print("grok-adapter: could not read worker repair notes", file=sys.stderr)

    if proof_notes is not None and notes:
        proof_notes = repair_notes(proof_notes)

    if proof_notes is not None and proof_notes.strip() and proof_notes.strip() not in prompt:
        prompt += "\n\n" + ("" if added_notes else SHELL_SENTENCE + "\n\n") + proof_notes

    install_filing_guard()
    executable = executable or shutil.which("cursor-agent") or "cursor-agent"
    base_cmd = [
        executable, "-p", "--force", "--trust",
        "--model", "grok-4.7-high", "--output-format", "stream-json",
        "--api-key-file", key_file,
    ]
    c = RunConverter(key)
    child = None
    started = time.monotonic()
    pending = []
    timers = []

    def send(proc, sig):
        if proc is not None:
            try:
                proc.send_signal(sig)
            except ProcessLookupError:
                pass

    def kill_if_running(proc):
        if proc.poll() is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass

    def later(delay, fn, proc):
        t = threading.Timer(delay, fn, args=(proc,))
        t.daemon = True
        timers.append(t)
        t.start()
        return t

    def handle(sig, _frame):
        pending.append(sig)
        if child is not None:
            send(child, sig)
            if len(pending) == 1:
                later(STOP_GRACE, kill_if_running, child)

    for sig in SIGNALS:
        signal.signal(sig, handle)

    def run(text, resume=None, note_run=False):
        nonlocal child
        c.begin(text, note_run)
        c.session = resume
        cmd = list(base_cmd)
        if resume is not None:
            cmd.append("--resume=" + resume)
        encoded = text.encode("utf-8")
        use_stdin = len(encoded) > 64 * 1024 or text.startswith("-")
        if not use_stdin:
            cmd += ["--", text]
        handover = False
        expired = threading.Event()
        local_timers = []

        def stop(proc, grace=STOP_GRACE):
            if proc.poll() is None:
                send(proc, signal.SIGTERM)
            t = later(grace, kill_if_running, proc)
            local_timers.append(t)

        stack = contextlib.ExitStack()
        try:
            with contextlib.nullcontext():
                inp = stack.enter_context(tempfile.TemporaryFile())
                if use_stdin:
                    inp.write(encoded)
                    inp.seek(0)
                mask = signal.pthread_sigmask(signal.SIG_BLOCK, SIGNALS)
                try:
                    if pending:
                        return None, False, False
                    try:
                        c.launched = True
                        # Stay in the worker's process group so its cleanup reaches all descendants.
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
                        return 127, False, True
                finally:
                    signal.pthread_sigmask(signal.SIG_SETMASK, mask)

            proc = child

            def drain():
                for raw in iter(proc.stderr.readline, b""):
                    line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                    if line.strip():
                        c.stderr.append(c.clean(line)[:4000])

            reader = threading.Thread(target=drain, daemon=True)
            reader.start()
            if note_run:
                def expire(proc):
                    if proc.poll() is None:
                        expired.set()
                        stop(proc)
                local_timers.append(later(HANDOVER_TIMEOUT, expire, proc))
            try:
                for raw in proc.stdout:
                    c.line(raw)
                    if not handover and not pending and c.should_handover():
                        # All tools observed by the adapter have completed.
                        handover = True
                        c.stopping = True
                        stop(proc)
                if pending and proc.poll() is None:
                    local_timers.append(later(STOP_GRACE, kill_if_running, proc))
                while True:
                    try:
                        rc = proc.wait(timeout=1)
                        break
                    except subprocess.TimeoutExpired:
                        if pending and not getattr(proc, "_grok_signal_timer", False):
                            proc._grok_signal_timer = True
                            local_timers.append(later(STOP_GRACE, kill_if_running, proc))
            except BaseException:
                if proc.poll() is None:
                    proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
                raise
            reader.join(timeout=5)
            proc.stdout.close()
            if not reader.is_alive():
                proc.stderr.close()
            if expired.is_set():
                rc = rc or 1
                c.errors.append("cursor-agent hand-over note timed out")
            return rc, handover, False
        finally:
            for t in local_timers:
                t.cancel()
            stack.close()
            c.end_run()
            # No child is active between sessions; a signal in this interval stays pending.
            child = None

    def successful(rc):
        return (
            rc == 0 and c.result is not None and not c.result.get("is_error")
            and c.result.get("subtype") in (None, "success") and not c.errors
        )

    def reset_context(text):
        c.chars = len(text)
        # A single initial prompt may itself exceed the limit; do not loop without progress.
        c.threshold = CONTEXT_LIMIT if len(text) < CONTEXT_LIMIT * 4 else len(text) / 4 + CONTEXT_LIMIT

    def interrupted():
        sync_work()
        c.summary(started)
        sig = pending[0]
        sys.stdout.flush()
        sys.stderr.flush()
        signal.signal(sig, signal.SIG_DFL)
        os.kill(os.getpid(), sig)
        return 128 + sig

    handover_fallback = []
    resume_session = [None]
    try:
        reset_context(prompt)
        current, resume = prompt, None
        while True:
            if pending:
                return interrupted()
            resume_session[0] = resume
            rc, handover, launch_failed = run(current, resume)
            if pending:
                return interrupted()
            if launch_failed and resume is None and handover_fallback:
                # The new session could not even start. Return to the previous session.
                old_session, old_chars, old_threshold = handover_fallback.pop()
                c.chars = old_chars
                c.threshold = max(old_threshold, old_chars / 4) + CONTEXT_LIMIT
                current, resume = CONTINUE_PROMPT, old_session
                continue
            handover_fallback.clear()
            if launch_failed:
                c.emit({"type": "error", "message": "grok-adapter: cannot start cursor-agent"})
                if c.runs > 1:
                    c.summary(started)
                return 127
            if not handover:
                break

            # The agent may have finished on its own just as the boundary was reached.
            if successful(rc):
                break

            old_session = c.session or resume_session[0]
            # Preserve an actual provider limit or authentication error received during shutdown.
            provider_errors = [
                d for d in [*c.errors, *c.stderr]
                if map_error(c.clean(d)) in (LIMIT, RATE, LOGIN)
            ]
            if provider_errors:
                c.errors = provider_errors
                if rc == 0:
                    rc = 1
                if c.result is not None:
                    c.result = dict(c.result, is_error=True)
                break
            if not old_session:
                break

            old_chars = c.chars
            c.handovers += 1
            c.after_handover = True
            note_rc, _, note_launch_failed = run(HANDOVER_PROMPT, old_session, note_run=True)
            if pending:
                return interrupted()
            note = ""
            if not note_launch_failed and successful(note_rc):
                result = c.result.get("result") if c.result else None
                if isinstance(result, str):
                    note = result
                elif result is None:
                    note = "".join(c.note_parts)
            note = c.clean(note).strip()
            # Never pass a note from a different session to a new conversation.
            if c.session and c.session != old_session:
                note = ""
            if note:
                current = prompt + "\n\n" + note + "\n\n" + CONTINUE_PROMPT
                resume = None
                reset_context(current)
                handover_fallback.append((old_session, old_chars, CONTEXT_LIMIT))
            else:
                current = CONTINUE_PROMPT
                resume = old_session
                c.chars = old_chars + len(HANDOVER_PROMPT) + len(CONTINUE_PROMPT)
                c.threshold = max(CONTEXT_LIMIT, c.chars / 4) + CONTEXT_LIMIT

        if pending:
            return interrupted()
        final_result = c.result
        if c.runs > 1 and final_result is not None:
            # Only the final invocation determines whether its result text still needs emitting.
            c.result = dict(final_result)
            totals = c.totals()
            if totals:
                c.result["usage"] = totals
            if not c.run_saw_text:
                text = final_result.get("result")
                if successful(rc) and isinstance(text, str) and text:
                    c.emit({"type": "text", "data": text})
                    c.saw_text = True
        code = c.finish(rc)
    except BaseException:
        c.summary(started)
        raise
    finally:
        for t in timers:
            t.cancel()

    if pending:
        sync_work()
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
