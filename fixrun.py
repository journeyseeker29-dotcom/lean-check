"""fixrun: run ONE headless Claude Code fix worker in the checkout of a GitHub runner and pack its result.
Runner side of `solve fix --cloud-worker` (workflow tk/leancheck/fix.yml; the client is tk/cloudfix.py). Python 3
standard library only; deployed to the lean-check repo as fixrun.py (tk-doctor compares the two copies).

  python3 fixrun.py --repo <checkout> --out <dir> --deadline <epoch seconds> --transcript <file>

Reads <checkout>/.oma-cloudfix/request.json ({v, run, pr, base, turns}) and brief.md (both committed by the client
on top of the snapshot commit `base`). Runs `claude -p` with the brief on stdin, tools by allow-list, until it ends
or the deadline passes. Writes into <dir>: result.json (always), fix.patch (checkout against `base`, without
.oma-cloudfix), the worker's files from .oma-cloudfix/out/ and trace.txt (tool names, no content).
The stream log (--transcript) stays outside <dir>: the repo is public, so are its artifacts and logs. It is never
printed; the progress lines carry counts and tool names only.
A worker that did not finish says why in the job log and in result.json (`cli`): the frame kinds, and what the CLI
itself printed (its stderr and start-up text = the lines of the stream log that are no JSON frames; its own error
text when no model message exists). Never a frame's content, and every line goes through redact() first.
Fail closed: every state that is not a finished worker is a `status` other than "ok" and a non-zero exit; a file of
<dir> that contains the OAuth token is not handed out (the output is withheld, exit 3).
Exit: 0 status ok | 1 worker did not finish (timeout, max_turns, limited, failed) | 2 refused | 3 withheld.
"""
import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

REQ = ".oma-cloudfix"
OUT_FILES = ("fix.md", "reply.md", "commit_msg.txt", "pr_body.md", "refs.txt")
MAX_OUT_BYTES = 512 * 1024              # one worker file; a larger one is left out and named in result.json
MAX_PATCH_BYTES = 20 * 1024 * 1024
PROGRESS_S = 120
POLL_S = 5
TOKEN_ENV = "CLAUDE_CODE_OAUTH_TOKEN"
KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
MODEL_KEYS = {"input_tokens": "inputTokens", "cache_creation_input_tokens": "cacheCreationInputTokens",
              "cache_read_input_tokens": "cacheReadInputTokens", "output_tokens": "outputTokens"}
LIMIT_RE = re.compile(r"usage limit|rate limit|limit reached|out of (extra )?usage", re.I)
TAIL_LINES = 12                         # of the CLI's own output, into the public log when the worker did not finish
TAIL_CHARS = 240
SECRET_NAME_RE = re.compile(r"TOKEN|SECRET|KEY|PASSW|CREDENTIAL|AUTH", re.I)
MASKS = (
    (re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]"), ""),                                    # colour codes
    (re.compile(r"(?i)\b(bearer|basic)\s+[^\s\"']+"), r"\1 <hidden>"),
    (re.compile(r"(?i)\b([\w-]*(?:token|secret|passw|api[-_]?key|authorization|credential)[\w-]*)"
                r"(\"?\s*[:=]\s*\"?)[^\s\"',;]+"), r"\1\2<hidden>"),
    (re.compile(r"(?:sk-ant-|gh[pousr]_|github_pat_|eyJ)[\w\-.]{6,}"), "<hidden>"),
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "<address>"),
    # any other long opaque value (letters AND digits: a hash, a key; not a NAME_OF_A_SETTING)
    (re.compile(r"[A-Za-z0-9_\-+]{24,}"),
     lambda m: "<hidden>" if re.search(r"\d", m.group()) and re.search(r"[A-Za-z]", m.group()) else m.group()),
)
# The runner is a throw-away VM, but the worker reads review comments (third-party text): it gets the tools the fix
# needs and nothing that talks to the network. A call outside the list is refused (--permission-mode dontAsk) and
# named in result.json (`denied`): extend the list when a pilot shows a need.
ALLOWED = ["Read", "Edit", "Write", "Grep", "Glob", "mcp__lean-lsp",
           "Bash(lake build:*)", "Bash(lake env lean:*)",
           "Bash(git status:*)", "Bash(git diff:*)", "Bash(git log:*)", "Bash(git show:*)", "Bash(git mv:*)",
           "Bash(git rm:*)", "Bash(grep:*)", "Bash(rg:*)", "Bash(ls:*)", "Bash(cat:*)", "Bash(sed:*)", "Bash(head:*)",
           "Bash(tail:*)", "Bash(wc:*)", "Bash(find:*)", "Bash(mkdir:*)", "Bash(mv:*)", "Bash(rm:*)", "Bash(cp:*)"]
DENIED = ["WebFetch", "WebSearch", "Agent", "Task", "NotebookEdit"]
# as on the PC (~/.claude.json): no lean_build (the worker builds with `lake build --wfail <modules>`), short outputs
LSP_ENV = {"LEAN_MCP_DISABLED_TOOLS": "lean_build", "LEAN_LSP_MAX_OPEN_FILES": "2", "LEAN_MCP_MAX_OUTPUT_CHARS": "6000"}


def say(text):
    print(f"fixrun: {text}", flush=True)


def git(repo, *args, timeout=300):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr.decode("utf-8", "replace").strip()


def read_request(repo):
    """-> (request dict, brief text). Raises ValueError(why) for anything that is not a well-formed request."""
    d = Path(repo) / REQ
    try:
        req = json.loads((d / "request.json").read_text(encoding="utf-8"))
        brief = (d / "brief.md").read_text(encoding="utf-8")
    except (OSError, ValueError) as e:
        raise ValueError(f"no readable {REQ}/request.json + brief.md in the checkout ({type(e).__name__})")
    if not isinstance(req, dict) or req.get("v") != 1:
        raise ValueError("request.json is not a version 1 request")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}", str(req.get("run") or "")):
        raise ValueError("request.json names no valid run id")
    if not re.fullmatch(r"[0-9a-f]{40}", str(req.get("base") or "")):
        raise ValueError("request.json names no base commit")
    if not isinstance(req.get("turns"), int) or not 1 <= req["turns"] <= 200:
        raise ValueError("request.json names no turn limit between 1 and 200")
    if not brief.strip():
        raise ValueError("brief.md is empty")
    rc, out, err = git(repo, "rev-parse", "HEAD~1")
    if rc != 0 or out.decode().strip() != req["base"]:
        raise ValueError("the checkout is not the request commit on top of its base (HEAD~1 != base)")
    return req, brief


def redact(text, token="", env=None):
    """One line of the CLI's own output, made safe for a public log: the token and the value of every environment
    variable with a secret-like name are replaced, then every token-shaped or long opaque value, then addresses;
    control characters go, the line is cut. Fail closed: a line that still holds the token comes back empty."""
    env = os.environ if env is None else env
    values = {token: TOKEN_ENV} if token else {}
    for k, v in env.items():
        if SECRET_NAME_RE.search(k) and len(v.strip()) >= 8:
            values.setdefault(v, k)
            values.setdefault(v.strip(), k)
    for v in sorted(values, key=len, reverse=True):
        text = text.replace(v, f"<{values[v]}>")
    for rx, to in MASKS:
        text = rx.sub(to, text)
    text = "".join(c if c.isprintable() else " " for c in text).strip()[:TAIL_CHARS]
    return "" if token and token.strip() and token.strip() in text else text


def read_stream(log):
    """Counts of a stream-json log, no content: dict(turns, usage, ctx, subtype, is_error, msgs, tools, last_tool,
    models, denied, limited, trace, kinds, text, cli_error). turns None = no result frame (then usage is the sum
    over the messages). kinds = how many frames of each type; text = the last lines that are no JSON frames (the
    CLI's stderr and start-up text, RAW: redact() before use); cli_error = the CLI's own error codes and the text of
    its error result (RAW; model text unless msgs == 0); mcp = {server name: status} of the CLI's first frame."""
    out = dict(turns=None, usage={}, ctx=0, subtype="", is_error=True, msgs=0, tools=0, last_tool="", models=[],
               denied=[], limited=False, trace=[], kinds={}, text=[], cli_error=[], mcp={})
    per_msg, summed, names, models, lim = {}, {}, [], set(), False
    try:
        fh = open(log, encoding="utf-8", errors="replace")
    except OSError:
        return out
    with fh:
        for line in fh:
            try:
                d = json.loads(line)
            except ValueError:
                # a line that starts like a frame is a cut frame (content): it is counted, never kept
                if line.strip() and not line.lstrip().startswith(("{", "[")):
                    out["text"] = (out["text"] + [line.rstrip("\r\n")])[-40:]
                elif line.strip():
                    out["kinds"]["(cut frame)"] = out["kinds"].get("(cut frame)", 0) + 1
                continue
            if not isinstance(d, dict):
                continue
            kind = "/".join(re.sub(r"\W", "", str(d.get(k)))[:30] for k in ("type", "subtype") if d.get(k))
            out["kinds"][kind or "?"] = out["kinds"].get(kind or "?", 0) + 1
            if isinstance(d.get("error"), str) and d["error"] not in out["cli_error"]:
                out["cli_error"].append(d["error"])
            if d.get("type") == "result" and d.get("is_error") and isinstance(d.get("result"), str):
                out["cli_error"].append(d["result"][:600])
            if d.get("type") == "system" and d.get("subtype") == "init" and isinstance(d.get("mcp_servers"), list):
                out["mcp"] = {re.sub(r"[^\w.-]", "", str(x.get("name")))[:40]: re.sub(r"[^\w.-]", "", str(x.get("status")))[:40]
                              for x in d["mcp_servers"] if isinstance(x, dict)}
            if d.get("type") == "assistant":
                m = d.get("message") if isinstance(d.get("message"), dict) else {}
                u = m.get("usage") if isinstance(m.get("usage"), dict) else {}
                out["ctx"] = sum(u.get(k, 0) or 0 for k in KEYS[:3]) or out["ctx"]
                synthetic = m.get("model") == "<synthetic>"
                if not synthetic:
                    per_msg[m.get("id") or f"#{len(per_msg)}"] = u
                    if m.get("model"):
                        models.add(str(m["model"]))
                c = m.get("content") if isinstance(m.get("content"), list) else []
                text = " ".join(str(x.get("text", "")) for x in c if isinstance(x, dict))
                lim = d.get("error") == "rate_limit" or (synthetic and bool(LIMIT_RE.search(text)))
                for x in c:
                    if isinstance(x, dict) and x.get("type") == "tool_use":
                        out["tools"] += 1
                        out["last_tool"] = str(x.get("name") or "?")
                        i = x.get("input") if isinstance(x.get("input"), dict) else {}
                        what = str(i.get("command") or i.get("file_path") or i.get("pattern") or "")
                        out["trace"].append(f"{len(per_msg):3d} {out['last_tool']} {' '.join(what.split())[:120]}".rstrip())
            elif d.get("type") == "result":
                u = d.get("usage") if isinstance(d.get("usage"), dict) else {}
                for k in KEYS:
                    summed[k] = summed.get(k, 0) + (u.get(k, 0) or 0)
                mu = d.get("modelUsage") if isinstance(d.get("modelUsage"), dict) else {}
                whole = {k: sum((m.get(c, 0) or 0) for m in mu.values() if isinstance(m, dict)) for k, c in MODEL_KEYS.items()}
                models |= {str(k) for k in mu}
                out.update(turns=(out["turns"] or 0) + (d.get("num_turns") or 0),
                           usage={k: max(summed[k], whole[k]) for k in KEYS},
                           subtype=str(d.get("subtype") or ""), is_error=bool(d.get("is_error")))
                names += [str(x.get("tool_name")) for x in d.get("permission_denials") or []
                          if isinstance(x, dict) and x.get("tool_name")]
                lim = lim or (bool(d.get("is_error")) and bool(LIMIT_RE.search(str(d.get("result") or "")[:600])))
    out["msgs"] = len(per_msg)
    if out["turns"] is None:
        out["usage"] = {k: sum((u.get(k, 0) or 0) for u in per_msg.values()) for k in KEYS} if per_msg else {}
    out.update(models=sorted(models), denied=sorted(set(names)), limited=lim)
    return out


def why(s, token, env=None):
    """What the CLI itself said about a worker that did not finish -> lines for the public log, each redacted.
    Frame kinds are counts. Its error text is used only when no model message exists (then it cannot be the model's)."""
    lines = ["frames: " + (", ".join(f"{k} {n}" for k, n in s["kinds"].items()) or "none")]
    if s["msgs"] == 0:
        said = [x for x in (redact(" ".join(e.split()), token, env) for e in s["cli_error"]) if x]
        if said:
            lines.append("CLI error: " + " | ".join(said)[:2 * TAIL_CHARS])
    tail = [x for x in (redact(t, token, env) for t in s["text"]) if x][-TAIL_LINES:]
    if tail:
        lines.append(f"CLI output outside its frames (stderr, start-up), last {len(tail)} line(s):")
        lines += [f"| {t}" for t in tail]
    elif len(lines) == 1:
        lines.append("the CLI printed nothing outside its frames and reported no error of its own")
    return lines


def end(p):
    """End our own child and what it started (POSIX: its process group)."""
    try:
        if os.name == "posix":
            os.killpg(p.pid, signal.SIGTERM)
        else:
            p.terminate()
        p.wait(timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        try:
            if os.name == "posix":
                os.killpg(p.pid, signal.SIGKILL)
            else:
                p.kill()
            p.wait(timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            pass


def worker_choice(env=None):
    """(effort, model) from FIX_EFFORT / FIX_MODEL; only listed values pass, anything else is the default."""
    env = os.environ if env is None else env
    effort = str(env.get("FIX_EFFORT", "")).strip().lower()
    model = str(env.get("FIX_MODEL", "")).strip().lower()
    return (effort if effort in ("low", "medium", "high") else "medium",
            model if re.fullmatch(r"sonnet|opus|fable|haiku|claude-[a-z0-9.-]{1,40}", model) else "")


def command(claude, turns, mcp_config):
    effort, model = worker_choice()
    return list(claude) + (["--model", model] if model else []) + [
                           "-p", "--output-format", "stream-json", "--verbose", "--max-turns", str(turns),
                           "--permission-mode", "dontAsk", "--effort", effort, "--setting-sources", "user",
                           "--mcp-config", str(mcp_config), "--strict-mcp-config",
                           "--disallowedTools", *DENIED, "--allowedTools", *ALLOWED]


def work(repo, brief, turns, deadline, transcript, claude, clock=time.time, sleep=time.sleep):
    """Run the worker to its end or to the deadline. -> (status, exit code or None, seconds)."""
    transcript = Path(transcript)
    transcript.parent.mkdir(parents=True, exist_ok=True)
    cfg = transcript.with_name("mcp.json")
    cfg.write_text(json.dumps({"mcpServers": {"lean-lsp": {
        "type": "stdio", "command": "lean-lsp-mcp", "args": [],
        "env": dict(LSP_ENV, LEAN_PROJECT_PATH=str(repo))}}}), encoding="utf-8")
    # SUBPROCESS_ENV_SCRUB: the CLI keeps its credentials out of the environment of Bash calls and MCP servers
    env = dict(os.environ, CLAUDE_CODE_SUBPROCESS_ENV_SCRUB="1", DISABLE_AUTOUPDATER="1")
    t0 = clock()
    with open(transcript, "wb") as log:
        try:
            p = subprocess.Popen(command(claude, turns, cfg), stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT,
                                 cwd=str(repo), env=env, start_new_session=os.name == "posix")
        except OSError as e:
            return f"failed: the claude CLI could not be started ({type(e).__name__})", None, 0
        try:
            p.stdin.write(brief.encode("utf-8"))
            p.stdin.close()
        except OSError:
            pass
        said = t0
        while p.poll() is None:
            if clock() >= deadline:
                end(p)
                return "timeout", p.returncode, int(clock() - t0)
            if clock() - said >= PROGRESS_S:
                said = clock()
                s = read_stream(transcript)
                say(f"minute {int((said - t0) / 60)}: {s['msgs']} model turns, {s['tools']} tool calls, last tool "
                    f"{s['last_tool'] or '-'}, context {s['ctx'] // 1000}k, {max(0, int((deadline - said) / 60))} min left")
            sleep(POLL_S)
    return "", p.returncode, int(clock() - t0)


def pack(repo, out, base):
    """fix.patch (the checkout against `base`, without the request folder) and the worker's files. -> (n files in
    the patch or None = no patch could be made, [notes])."""
    notes = []
    for name in OUT_FILES:
        f = Path(repo) / REQ / "out" / name
        if f.is_file():
            if f.stat().st_size > MAX_OUT_BYTES:
                notes.append(f"{name} left out: over {MAX_OUT_BYTES // 1024} kB")
            else:
                shutil.copyfile(f, Path(out) / name)
    spec = ["--", ".", f":(exclude){REQ}"]
    rc, _, err = git(repo, "add", "-A", *spec)
    if rc != 0:
        return None, notes + [f"git add failed: {err[:200]}"]
    rc, diff, err = git(repo, "diff", "--cached", "--binary", "--no-renames", base, *spec)
    if rc != 0:
        return None, notes + [f"git diff failed: {err[:200]}"]
    if len(diff) > MAX_PATCH_BYTES:
        return None, notes + [f"the patch is {len(diff) // 2**20} MB (over {MAX_PATCH_BYTES // 2**20}): left out"]
    (Path(out) / "fix.patch").write_bytes(diff)
    rc, names, _ = git(repo, "diff", "--cached", "--name-only", "--no-renames", base, *spec)
    return (len(names.split()) if rc == 0 else None), notes


def leaks(out, token):
    """Names of the files of `out` that contain the token. The literal value only: a worker set on encoding it is not
    caught here (the workflow gives the token to one step and the CLI keeps it from the worker's subprocesses)."""
    if not token:
        return []
    t = token.encode("utf-8")
    return sorted(f.name for f in Path(out).rglob("*") if f.is_file() and t in f.read_bytes())


def run(repo, out, deadline, transcript, claude=("claude",), clock=time.time, sleep=time.sleep):
    """The whole job. -> exit code. result.json is written in every case."""
    repo, out = Path(repo), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    res = {"v": 1, "run": None, "pr": None, "base": None, "head": None, "status": "", "turns": 0, "usage": {}, "ctx": 0,
           "models": [], "denied": [], "seconds": 0, "verdict": "", "patch_files": None, "notes": [], "cli": [],
           "mcp": {}}

    def finish(code):
        (out / "result.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
        say(f"status: {res['status']}; verdict: {res['verdict'] or '(none)'}; {res['turns']} turns; "
            f"patch: {res['patch_files'] if res['patch_files'] is not None else 'none'} file(s); {res['seconds']} s")
        for line in res["cli"]:
            say(f"worker: {line}")
        if res["mcp"]:                 # a worker without lean-lsp still runs (it has `lake build`): said, not hidden
            say("MCP servers: " + ", ".join(f"{k} {v}" for k, v in res["mcp"].items()))
        return code

    token = os.environ.get(TOKEN_ENV, "")
    try:
        req, brief = read_request(repo)
    except ValueError as e:
        res["status"] = f"refused: {e}"
        return finish(2)
    rc, head, _ = git(repo, "rev-parse", "HEAD")
    res.update(run=req["run"], pr=req.get("pr"), base=req["base"], head=head.decode().strip() if rc == 0 else None)
    if not token.strip():
        res["status"] = f"refused: the secret {TOKEN_ENV} is not set for this step (repository secret missing or empty)"
        return finish(2)
    if clock() >= deadline:
        res["status"] = "refused: the deadline had passed before the worker could start (set-up took the whole job limit)"
        return finish(2)
    say(f"worker starts: run {req['run']}, at most {req['turns']} turns, {int((deadline - clock()) / 60)} min to the deadline")
    status, code, secs = work(repo, brief, req["turns"], deadline, transcript, claude, clock, sleep)
    s = read_stream(transcript)
    if not status:
        status = ("limited" if s["limited"] else "max_turns" if s["subtype"] == "error_max_turns" else
                  "ok" if code == 0 and s["turns"] is not None and not s["is_error"] else
                  f"failed: the worker ended abnormally (exit {code}, result {s['subtype'] or 'missing'})")
    if status != "ok":                 # say why, in the log and in result.json: the CLI's own words, redacted
        res["cli"] = why(s, token)
        if status.startswith("failed: the worker ended abnormally"):
            said = [l[11:] for l in res["cli"] if l.startswith("CLI error: ")][:1] or \
                   [l[2:] for l in res["cli"] if l.startswith("| ")][-1:]
            status += f"; the CLI said: {said[0][:160]}" if said else "; the CLI said nothing of its own"
    res.update(status=status, turns=s["turns"] if s["turns"] is not None else s["msgs"], usage=s["usage"], ctx=s["ctx"],
               models=s["models"], denied=s["denied"], seconds=secs, mcp=s["mcp"])
    (out / "trace.txt").write_text("\n".join(s["trace"]) + "\n", encoding="utf-8")
    res["patch_files"], res["notes"] = pack(repo, out, req["base"])
    f = out / "fix.md"
    lines = [l.strip() for l in f.read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()] if f.is_file() else []
    res["verdict"] = lines[-1][:300] if lines else ""
    bad = leaks(out, token)
    if bad:
        for g in list(out.iterdir()):
            shutil.rmtree(g, ignore_errors=True) if g.is_dir() else g.unlink()
        res.update(status=f"withheld: the OAuth token was found in the worker's output ({len(bad)} file(s)); nothing is "
                          f"handed out. Revoke the token and set a new one", verdict="", patch_files=None, notes=[],
                   cli=[])
        return finish(3)
    if status == "ok" and res["patch_files"] is None:
        res["status"] = "failed: the worker finished but no patch could be made (" + "; ".join(res["notes"])[:300] + ")"
    return finish(0 if res["status"] == "ok" else 1)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="fixrun")
    ap.add_argument("--repo", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--deadline", required=True, type=int)
    ap.add_argument("--transcript", required=True)
    a = ap.parse_args(argv)
    return run(a.repo, a.out, a.deadline, a.transcript)


if __name__ == "__main__":
    sys.exit(main())
