#!/usr/bin/env python3
"""Convert the independent, read-only Grok reader's output for the check judge."""
import json
import os
import re
import stat
import sys

ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")


def read_key(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "r", encoding="utf-8") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or stat.S_IMODE(st.st_mode) != 0o600:
            raise ValueError("invalid key file")
        key = f.read().strip()
    if not key:
        raise ValueError("empty key file")
    return key


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(4000000)
    except OSError:
        return ""


def normalize_usage(raw):
    if not isinstance(raw, dict):
        return {}
    out = {}
    for src, dst in (
        ("inputTokens", "input_tokens"),
        ("cacheWriteTokens", "cache_creation_input_tokens"),
        ("cacheReadTokens", "cache_read_input_tokens"),
        ("outputTokens", "output_tokens"),
        ("reasoningTokens", "reasoning_tokens"),
    ):
        value = raw.get(src, raw.get(dst))
        if type(value) is int:
            out[dst] = value
    if out:
        for name in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"):
            out.setdefault(name, 0)
    return out


def convert(rc, raw, err, key):
    def clean(value):
        if not isinstance(value, str):
            value = json.dumps(value, ensure_ascii=False)
        value = ANSI.sub("", value)
        if key:
            value = value.replace(key, "***")
        return EMAIL.sub("***", value)

    events = []
    plain = []
    try:
        whole = json.loads(raw)
    except ValueError:
        whole = None
    if isinstance(whole, dict):
        events = [whole]
    elif isinstance(whole, list):
        events = [e for e in whole if isinstance(e, dict)]
    else:
        for line in raw.splitlines():
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except ValueError:
                plain.append(line.strip())
                continue
            if isinstance(event, dict):
                events.append(event)

    final = None
    errors = []
    assistant = []
    current = []
    usage = {}
    for e in events:
        kind = e.get("type")
        if kind == "assistant":
            message = e.get("message")
            blocks = message.get("content", []) if isinstance(message, dict) else []
            if isinstance(blocks, str):
                current.append(blocks)
            elif isinstance(blocks, list):
                for b in blocks:
                    if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str):
                        current.append(b["text"])
        elif kind == "tool_call":
            if current:
                assistant.append("".join(current))
                current = []
        elif kind == "result":
            final = e
        elif kind == "error":
            errors.append(clean(e.get("message") or e.get("error") or "cursor-agent reported an error"))
        if kind == "usage":
            usage = normalize_usage(e.get("usage")) or usage
    if current:
        assistant.append("".join(current))

    text = ""
    if final is not None:
        result = final.get("result")
        if isinstance(result, str):
            text = result
        elif result is None and not final.get("is_error"):
            text = assistant[-1] if assistant else ""
        usage = normalize_usage(final.get("usage")) or usage
        if final.get("is_error") or final.get("subtype") not in (None, "success"):
            errors.append(clean(final.get("error") or result or final.get("message") or "cursor-agent reported an error"))

    failed = rc != 0 or final is None or bool(errors) or not text.strip()
    if failed:
        if rc in (124, 137):
            text = "no answer within the time limit (exit %d)" % rc
        else:
            diagnostic = errors[-1] if errors else clean(err.strip())
            diagnostic = diagnostic or (clean("\n".join(plain[-5:])) if plain else "")
            if not diagnostic and final is None:
                diagnostic = "cursor-agent exited without a final result (exit %d)" % rc
            text = diagnostic or text or "cursor-agent returned an empty answer"
    return {"type": "result", "subtype": "error" if failed else "success",
            "is_error": failed, "result": clean(text), "usage": usage}


def main(argv):
    if len(argv) == 2 and argv[0] == "key":
        try:
            read_key(argv[1])
        except (OSError, ValueError):
            print("cannot read the Grok key from a nonempty mode-600 file", file=sys.stderr)
            return 1
        return 0
    if len(argv) == 6 and argv[0] == "convert":
        _, rc, key_file, raw_file, answer_file, error_file = argv
        try:
            key = read_key(key_file)
        except (OSError, ValueError):
            data = {"type": "result", "subtype": "error", "is_error": True,
                    "result": "cannot read the Grok key from a nonempty mode-600 file", "usage": {}}
            # Do not leave unredacted diagnostics behind.
            with open(error_file, "w", encoding="utf-8") as f:
                f.write("")
        else:
            data = convert(int(rc), read(raw_file), read(error_file), key)
            # The converted JSON contains every diagnostic the judge needs.
            with open(error_file, "w", encoding="utf-8") as f:
                f.write(data["result"] if data["is_error"] else "")
        with open(answer_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
            f.write("\n")
        return 0
    if len(argv) == 3 and argv[0] == "run":
        _, key_file, trust = argv
        try:
            read_key(key_file)
        except (OSError, ValueError):
            print("cannot read the Grok key from a nonempty mode-600 file", file=sys.stderr)
            return 1
        env = dict(os.environ)
        for name in list(env):
            if (re.search(r"(?i)token|secret|passw|api_key|auth|credential", name)
                    or name.startswith(("GROK_", "XAI_", "ANTHROPIC_", "OPENAI_", "CLAUDE"))
                    or name in ("GH_PAT", "CURSOR_SERVICE_ACCOUNT_KEY")):
                env.pop(name, None)
        cmd = ["cursor-agent", "-p", "--mode", "ask", "--model", "grok-4.7-high",
               "--output-format", "stream-json", "--api-key-file", key_file]
        if trust == "yes":
            cmd.append("--trust")
        # The prompt remains on standard input; never resume another session.
        try:
            os.execvpe(cmd[0], cmd, env)
        except OSError:
            print("cannot start cursor-agent", file=sys.stderr)
            return 127
    print("invalid Grok check arguments", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
