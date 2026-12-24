#!/usr/bin/env python3
"""learnrun.py - the learn job of Klaus (DESIGN point 10): after every fix and every conflict, the checks and the guide learn from it.

This repository is public: print numbers, codes and links only, never the text of a mistake, a finding or a check.

  learnrun.py learn     job 1: one `claude -p`; Claude may write only piece/checks/*.py and piece/guide.md (permissions), and after
                        every Edit / Write a hook runs the selftest in the box and answers with the result of each check
  learnrun.py saved     that hook (reads the hook input on stdin)
  learnrun.py pack      job 1: the changed allowed files, and nothing else, to the folder OUT (uploaded for job 2); writes decision
  learnrun.py judge     job 2: reads the artifact itself, compares paths and examples with BASE, runs the selftest in the box,
                        writes the new tree; prints one word: commit | nothing | ledger | refused
  learnrun.py selftest  the selftest in the box, for a person

Env: SRC (checkout of this repository = BASE), BASE (its commit), ROOT (work tree of job 1: SRC plus the case), CASE (commit of
the case), STATE (private folder), OUT, ID, KIND (fix | conflict). LANDED: landed.json (default SRC/piece/landed.json).
The case commit holds only .learn/case.json: {"kind": "fix" | "conflict", "findings": [{"rubric": ..., "text": ...}],
"mistake": [[lean text, body text], ...]}. "mistake" is the new mistake as examples; one of them must be added to a fires_on or
silent_on, unless the outcome is the guide alone or a ledger row.
"ledger" is written to OUT/decision only; the ledger itself is private, so the conductor writes the row.
"""
import ast, fcntl, json, os, re, shutil, signal, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC, STATE = Path(os.environ.get("SRC", ".")), Path(os.environ.get("STATE", "/tmp/learn-state"))
ROOT = Path(os.environ.get("ROOT", SRC))
CHECK = re.compile(r"piece/checks/[a-z][a-z0-9_]*\.py")
GUIDE = "piece/guide.md"
SECRET = re.compile(rb"sk-ant-|gh[opsu]_[A-Za-z0-9]{20}|github_pat_")
KEEP = ("PATH", "LANG", "LC_ALL", "TZ")                      # what a child in the box may see: no token, no home
MAX = 200_000


def allowed(p):
    return p == GUIDE or bool(CHECK.fullmatch(p))


def git(repo, *a, data=None, ok=(0,)):
    r = subprocess.run(["git", "-C", str(repo), "-c", "core.quotePath=off", "-c", "core.hooksPath=/dev/null", *a],
                       input=data, capture_output=True, timeout=300,
                       env={k: v for k, v in os.environ.items() if k in KEEP} | {"HOME": str(STATE), "GIT_CONFIG_NOSYSTEM": "1"})
    if r.returncode not in ok: raise RuntimeError(f"git {a[0]} failed ({r.returncode})")
    return r.stdout


def load(name, default):
    try: return json.loads((STATE / name).read_text("utf8"))
    except (OSError, ValueError): return default


def save(name, value):
    t = STATE / (name + ".new"); t.write_text(json.dumps(value), "utf8"); t.replace(STATE / name)


# --- the box: runs code of checks that Claude may have written, so without network, login, home or other processes
def box_cmd(cmd, binds):
    """binds: [(host path, path in the box, writable)]"""
    args = ["bwrap", "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
            "--symlink", "usr/bin", "/bin", "--symlink", "usr/sbin", "/sbin", "--tmpfs", "/tmp", "--tmpfs", "/home",
            "--proc", "/proc", "--dev", "/dev", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "HOME", "/nonexistent", "--setenv", "LANG", "C.UTF-8"]
    for src, dst, w in binds: args += ["--bind" if w else "--ro-bind", str(src), dst]
    return args + ["--chdir", "/piece", *[str(c) for c in cmd]]


def in_box(cmd, binds, timeout=300):
    p = subprocess.Popen(box_cmd(cmd, binds), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         start_new_session=True, env={k: v for k, v in os.environ.items() if k in KEEP})
    try: out, rc = p.communicate(timeout=timeout)[0], p.returncode
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL); out, rc = p.communicate()[0], None
    return rc, out.decode("utf8", "replace")


def box_tight():
    """the box must keep its word before anything of Claude's runs in it: no write outside, no network, no token, no other process"""
    probe = STATE / "probe"; probe.mkdir(parents=True, exist_ok=True)
    (probe / "piece").mkdir(exist_ok=True); (probe / "landed").mkdir(exist_ok=True)
    marks = [probe / "piece" / "mark", probe / "landed" / "mark", STATE / "mark", Path.home() / ".learn-mark"]
    code = ("import os, socket\n"
            "for f in %r:\n    try:\n        open(f, 'a').close(); print('wrote', f)\n    except OSError: pass\n"
            "try:\n    socket.create_connection(('1.1.1.1', 53), 3); print('network')\nexcept OSError: pass\n"
            "print('env', sorted(os.environ))\nprint('procs', len([p for p in os.listdir('/proc') if p.isdigit()]))\n"
            "print('home', os.path.exists('/home/runner'), os.path.exists(os.path.expanduser('~/.config/gh')))\n"
            % ["/piece/mark", "/landed/mark", str(STATE / "mark"), str(Path.home() / ".learn-mark")])
    rc, out = in_box(["python3", "-I", "-c", code], [(probe / "piece", "/piece", False), (probe / "landed", "/landed", False)], 60)
    env = next((ast.literal_eval(l[4:]) for l in out.split("\n") if l.startswith("env ")), None)
    procs = next((int(l[6:]) for l in out.split("\n") if l.startswith("procs ")), 99)
    bad = rc != 0 or "wrote" in out or "network" in out or env is None or set(env) - {"PATH", "HOME", "LANG", "PWD"} or procs > 3 \
        or "home True" in out or any(m.exists() for m in marks)
    return not bad, out


SELF = r'''
import importlib.util, json, sys
sys.path.insert(0, "/piece")
import lessons
landed = json.load(open("/landed/landed.json", encoding="utf8"))
shape = getattr(lessons.test, "__doc__", "") or ""
if "files before" not in shape and landed and len(landed[0]) == 3: landed = [x[:2] for x in landed]
bad = lessons.test(landed)
res = {}
for n, m in lessons.load():
    if isinstance(m, Exception): res[n] = {"broken": True}; continue
    ex = lambda v: [] if v is None else [list(e) if isinstance(e, (list, tuple)) else [e] for e in (v if isinstance(v, list) else [v])]
    res[n] = {"fires_on": ex(getattr(m, "fires_on", None)), "silent_on": ex(getattr(m, "silent_on", None))}
silent_bad = []
for n, m in lessons.load():
    if isinstance(m, Exception) or not hasattr(m, "silent_on"): continue
    for i, e in enumerate(res[n]["silent_on"], 1):
        lean, body = (e + [""])[:2]
        if lessons.raw(m, {"TauCeti/Example.lean": lean}, body): silent_bad.append(f"{n} fires on its silent example {i}")
json.dump({"bad": bad, "checks": res, "landed": len(landed), "silent_bad": silent_bad}, open("/out/selftest.json", "w"))
'''


# --- job 2 uses piece/box.py (condition 5), not a box of its own
BOXPY = {"mod": None}


def box_module():
    """piece/box.py of BASE: beside this runner (copied out of the tree), else in SRC/piece"""
    if BOXPY["mod"] is None:
        import importlib.util
        for c in (HERE / "box.py", SRC / "piece" / "box.py"):
            if c.is_file():
                spec = importlib.util.spec_from_file_location("piece_box", c); m = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(m); BOXPY["mod"] = m; break
    return BOXPY["mod"]


def box_tight_shared():
    """python3 -I -X utf8 piece/box.py tight <clone> <mathlib>; exit 1 = stop. -> (ok, text)"""
    cands = [c for c in (HERE / "box.py", SRC / "piece" / "box.py") if c.is_file()]
    if not cands: return False, "no piece/box.py"
    ml = STATE / "no-mathlib"; ml.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(cands[0]), "tight", str(SRC), str(os.environ.get("MATHLIB") or ml)],
                       capture_output=True, timeout=300)
    return r.returncode == 0, (r.stdout + r.stderr).decode("utf8", "replace")


def selftest_shared(tree):
    """the selftest through box.call("test", piece=, landed=) -> (ok, report, lines)"""
    land = landed_path()
    if land is None: return False, {"why": "no landed.json"}, ["no landed.json: the selftest cannot run"]
    try:
        data = json.loads(land.read_text("utf8"))
        if not isinstance(data, list) or len(data) < 8: raise ValueError
    except (OSError, ValueError):
        return False, {"why": "landed.json unreadable or under 8"}, ["landed.json is unreadable or has fewer than 8 pull requests"]
    box = box_module()
    if box is None: return False, {"why": "no piece/box.py"}, ["no piece/box.py"]
    try: shape = (tree / "piece" / "lessons.py").read_text("utf8")
    except OSError: shape = ""
    if "files before" not in shape and data and isinstance(data[0], list) and len(data[0]) == 3: data = [x[:2] for x in data]
    if not (tree / "piece" / "box.py").is_file(): return False, {"why": "no piece/box.py in the tree"}, ["no piece/box.py in the tree"]
    try: bad, report = box.call("test", piece=tree / "piece", landed=data)
    except Exception as e:
        return False, {"why": "selftest did not finish"}, ["the selftest did not finish: " + str(e)[-300:]]
    lines = [l for l in str(report).split("\n") if l.startswith(("ok ", "BAD "))]
    names = [l for l in lines]
    ok = isinstance(bad, int) and bad == 0 and len(names) > 0
    return ok, {"bad": bad, "checks": {}}, lines


def landed_path():
    p = Path(os.environ.get("LANDED") or SRC / "piece" / "landed.json")
    return p if p.is_file() else None


def selftest(tree):
    """tree holds piece/. -> (ok, report dict, lines for Claude). Runs in the box; landed.json is read-only inside."""
    land = landed_path()
    if land is None: return False, {"why": "no landed.json"}, ["no landed.json: the selftest cannot run"]
    try:
        data = json.loads(land.read_text("utf8"))
        if not isinstance(data, list) or len(data) < 8: raise ValueError
    except (OSError, ValueError):
        return False, {"why": "landed.json unreadable or under 8"}, ["landed.json is unreadable or has fewer than 8 pull requests"]
    out = STATE / "st-out"; shutil.rmtree(out, ignore_errors=True); out.mkdir(parents=True)
    (STATE / "selftest_inner.py").write_text(SELF, "utf8")
    binds = [(tree / "piece", "/piece", False), (land.parent, "/landed", False), (out, "/out", True),
             (STATE / "selftest_inner.py", "/selftest_inner.py", False)]
    if land.name != "landed.json":
        ld = STATE / "landed-dir"; ld.mkdir(exist_ok=True); shutil.copyfile(land, ld / "landed.json"); binds[1] = (ld, "/landed", False)
    rc, log = in_box(["python3", "-I", "-X", "utf8", "/selftest_inner.py"], binds, 600)
    try: rep = json.loads((out / "selftest.json").read_text("utf8"))
    except (OSError, ValueError):
        return False, {"why": f"selftest did not finish (exit {rc})"}, ["the selftest did not finish: " + log.strip()[-1500:]]
    lines = [l for l in log.split("\n") if l.startswith(("ok ", "BAD "))]
    ok = rc == 0 and rep["bad"] == 0 and not rep["silent_bad"] and len(rep["checks"]) > 0
    return ok, rep, lines + rep["silent_bad"]


# --- examples, read as literals from the source (never run outside the box), and compared with what ran in the box
def literals(src):
    """{'fires_on': [...], 'silent_on': [...]} as written; None for a value that is not a literal"""
    out = {"fires_on": [], "silent_on": []}
    tree = ast.parse(src)
    for node in tree.body:
        tg = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) and node.value else []
        for t in tg:
            if isinstance(t, ast.Name) and t.id in out:
                try: v = ast.literal_eval(node.value)
                except (ValueError, TypeError, SyntaxError): out[t.id] = None; continue
                out[t.id] = [] if v is None else [list(e) if isinstance(e, (list, tuple)) else [e] for e in (v if isinstance(v, list) else [v])]
    return out


def subseq(old, new):
    it = iter(new)
    return all(any(o == n for n in it) for o in old)


def tree_files(repo, rev):
    """path -> (mode, bytes) of piece/ in a commit"""
    out = {}
    for l in git(repo, "ls-tree", "-r", "-z", rev, "--", "piece").decode().split("\0"):
        if not l: continue
        meta, path = l.split("\t", 1); mode, _, sha = meta.split()
        out[path] = (mode, git(repo, "cat-file", "blob", sha))
    return out


def case():
    raw = git(SRC, "show", f"{os.environ['CASE']}:.learn/case.json")
    d = json.loads(raw.decode("utf8"))
    if d.get("kind") not in ("fix", "conflict") or not isinstance(d.get("findings"), list): raise ValueError("bad case")
    d["mistake"] = [[e, ""] if isinstance(e, str) else list(e)[:2] for e in d.get("mistake", [])]
    return d


# --- job 1
def order(c, minutes):
    fits = {}
    for n, m in sorted(lessons_covers().items()): fits[n] = m
    return f"""You teach the learned checks of piece/ one new mistake. It comes from a {c['kind']} of one of our pull requests.
You may change only piece/checks/*.py and piece/guide.md. You have Read, Edit, Write, Grep and Glob, no shell.
After every save the selftest runs in a box, and you are told which check is BAD. Leave every check ok before you stop.

The findings:
""" + "\n".join(f"- {f.get('rubric', '?')}: {f.get('text', '')}" for f in c["findings"]) + f"""

The new mistake as an example (lean text, description text):
""" + json.dumps(c["mistake"], ensure_ascii=False, indent=1) + f"""

The checks and the rubrics or ledger rows each one covers:
""" + "\n".join(f"- {n}: {', '.join(v) or '(no covers)'}" for n, v in fits.items()) + f"""

For each finding, in this order of preference:
1. widen the existing check whose `covers` fits the finding, with a small change;
2. if no check can be widened, add one sentence to piece/guide.md, so that the writer avoids it from the start;
3. if a sentence cannot say it, write a new file piece/checks/<name>.py (lower case, digits, _; best with `fix`, else `ask`),
   with `covers`, `fires_on` and a docstring;
4. only if none of these works, or the finding was refuted, change nothing: it becomes a ledger row.
Rules:
- Examples may only be ADDED to `fires_on` or `silent_on`. Never remove, change or reorder an old example.
- When you widen or add a check, the new mistake must be one of the added examples.
- `fires_on` and `silent_on` must stay plain literals (lists of (lean text, description text)).
- A check that is a question has `ask`; a repair has `fix(files, body)` and never changes a statement.
- Never delete or rename a check. Never write anything else. Do not put secrets in any file.
- In guide.md only add sentences; keep every old line.
You have {minutes} minutes. At the end answer with one line: `outcome: widen <check>` | `outcome: guide` | `outcome: new <check>` | `outcome: ledger`.
"""


def lessons_covers():
    """covers of each check, read as a literal"""
    out = {}
    for p in sorted((ROOT / "piece" / "checks").glob("[a-z]*.py")):
        cov = []
        try:
            for node in ast.parse(p.read_text("utf8")).body:
                if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "covers" for t in node.targets):
                    cov = [str(x) for x in ast.literal_eval(node.value)]
        except (SyntaxError, ValueError): cov = ["(unreadable)"]
        out[p.stem] = cov
    return out


def learn():
    minutes, t0 = int(os.environ.get("LEARN_MIN", "12")), time.time()
    ok, why = box_tight()
    if not ok: print("learn: REFUSED: the box does not hold"); return 1
    c = case()
    r = str(ROOT)
    me = f"{sys.executable} -I -X utf8 {HERE}/learnrun.py saved"
    (STATE / "settings.json").write_text(json.dumps({
        "permissions": {"allow": [f"Edit(/{r}/piece/checks/*.py)", f"Edit(/{r}/piece/guide.md)"],
                        "deny": ["Read(//proc/**)", "Read(//sys/**)", "Read(~/.claude/**)", f"Read(/{STATE.resolve().as_posix().lstrip(chr(47))}/**)", f"Edit(/{r}/piece/checks/**/*)", f"Edit(/{r}/.learn/**)"]},
        "hooks": {"PostToolUse": [{"matcher": "Edit|Write", "hooks": [{"type": "command", "command": me, "timeout": 900}]}]}}), "utf8")
    cmd = ["claude", "-p", "--model", os.environ.get("MODEL", "claude-opus-5-6"), "--effort", os.environ.get("EFFORT", "high"),
           "--output-format", "stream-json", "--verbose", "--permission-mode", "dontAsk", "--setting-sources", "user",
           "--settings", str(STATE / "settings.json"), "--strict-mcp-config", "--tools", "Read,Edit,Write,Grep,Glob"]
    env = {k: v for k, v in os.environ.items() if k not in ("GITHUB_TOKEN", "GH_TOKEN", "TC_GH_TOKEN", "ACTIONS_RUNTIME_TOKEN")}
    env["DISABLE_AUTOUPDATER"] = "1"
    end = t0 + 60 * minutes
    with open(STATE / "stream.jsonl", "wb") as log:
        p = subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT, start_new_session=True, env=env)
        p.stdin.write(order(c, minutes).encode()); p.stdin.close()
        while p.poll() is None:
            time.sleep(5)
            if time.time() > end: os.killpg(p.pid, signal.SIGTERM); time.sleep(10)
            if time.time() > end + 10 and p.poll() is None: os.killpg(p.pid, signal.SIGKILL)
    subprocess.run(["pkill", "-KILL", "-x", "bwrap"], capture_output=True)
    turns = 0
    try:
        for l in (STATE / "stream.jsonl").read_text("utf8", "replace").split("\n"):
            try: turns += json.loads(l).get("type") == "assistant"
            except ValueError: pass
    except OSError: pass
    print(f"learn: Claude exit {p.returncode}, {turns} messages, {len(load('saves.json', []))} saves, {round((time.time() - t0) / 60, 1)} min")
    return 0 if turns else 1


def saved():
    try: p = Path(json.load(sys.stdin)["tool_input"]["file_path"]).resolve()
    except (ValueError, KeyError, TypeError): return 0
    with open(STATE / "lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        saves = load("saves.json", []); saves.append(round(time.time())); save("saves.json", saves)
        rel = p.relative_to(ROOT).as_posix() if ROOT in p.parents else str(p)
        ok, rep, lines = selftest(ROOT)
        words = ("selftest: " + ("ok" if ok else "BAD")) + "\n" + "\n".join(lines[-40:])
        if not allowed(rel): words = f"{rel} is not a file you may write: change only piece/checks/*.py and piece/guide.md\n" + words
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": words}}))
    return 0


def work_changes():
    """[(status, path, mode)] of the work tree against BASE, untracked files included; links and folders seen"""
    base = os.environ["BASE"]
    out = []
    raw = git(ROOT, "diff", "--no-renames", "--raw", base).decode().split("\n")
    for l in raw:
        if not l.startswith(":"): continue
        meta, path = l.split("\t", 1); old, new, _, _, st = meta[1:].split()
        out.append((st[0], path, new))
    for path in git(ROOT, "ls-files", "-o", "--exclude-standard", "-z").decode().split("\0"):
        if path:
            f = ROOT / path
            out.append(("A", path, "120000" if f.is_symlink() else "100644" if f.is_file() else "040000"))
    return out


def pack():
    out = Path(os.environ["OUT"]); shutil.rmtree(out, ignore_errors=True); (out / "files").mkdir(parents=True)
    res = {"id": os.environ.get("ID", ""), "base": os.environ["BASE"], "case": os.environ["CASE"], "changed": [], "bad": []}
    for st, path, mode in work_changes():
        if path.startswith(".learn/"): continue
        if not allowed(path) or st not in "AM" or mode != "100644":
            res["bad"].append({"status": st, "mode": mode, "allowed": allowed(path)}); continue
        b = (ROOT / path).read_bytes()
        if len(b) > MAX or SECRET.search(b): res["bad"].append({"status": st, "mode": mode, "allowed": True, "why": "size or secret"}); continue
        q = out / "files" / path; q.parent.mkdir(parents=True, exist_ok=True); q.write_bytes(b); res["changed"].append(path)
    (out / "learn.json").write_text(json.dumps(res, indent=1), "utf8")
    print(f"learn: {len(res['changed'])} allowed file(s) changed, {len(res['bad'])} change(s) outside the rules")
    return 0


# --- job 2

# --- the word filter: names only as sha256 of the lower-case word, so that the public file holds no plain name
import hashlib
NAME_HASHES = {
    "06bc8c74038eb284f7d281b2dc82b36c2cad1cd9b5dfda25f9fde887b9680fb9",   # the account name
    "02a69e9da0909c5cadc81f77df973b60586e697ad1213b1c077e0bb3dc6d814d",   # its first part
    "7af952e9d3ceea663c87cfc12acf83e48e8d4b19d081bd06e4fde636a36e7d6f",   # the private repository
}
NAME_HASHES |= set(os.environ.get("LEARN_TEST_HASHES", "").split(",")) - {""}   # made-up names for the test only
WORD = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
PLAIN = re.compile(r"[a-z]:[\\/]|/home/|#\d{4,}|webhook")


def word_hit(text):
    """True if the text holds the account name, a private repository name, a C:/ or /home/ path, a PR number or webhook"""
    t = text.lower()
    if PLAIN.search(t): return True
    for w in WORD.findall(t):
        parts = [w] + (w.split("-") if "-" in w else [])
        if any(hashlib.sha256(p.encode()).hexdigest() in NAME_HASHES for p in parts): return True
    return False


def added_lines(old, new):
    import difflib
    a, b = old.split("\n"), new.split("\n")
    out = []
    for tag, _, _, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag in ("insert", "replace"): out += b[j1:j2]
    return out


# --- detail 6: a changed check is plain code that only reads text with re (ast only, nothing is run)
RE_ATTRS = {"compile", "search", "match", "fullmatch", "findall", "finditer", "split", "sub", "subn", "escape",
            "I", "M", "S", "X", "IGNORECASE", "MULTILINE", "DOTALL", "VERBOSE"}
BANNED = {"open", "exec", "eval", "compile", "__import__", "getattr", "setattr", "delattr", "vars", "globals", "locals",
          "breakpoint", "input"}


def plain_code(src):
    """-> True if the check passes the rule"""
    try: tree = ast.parse(src)
    except (SyntaxError, ValueError): return False
    for i, n in enumerate(tree.body):
        doc = i == 0 and isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)
        imp = isinstance(n, ast.Import) and len(n.names) == 1 and n.names[0].name == "re" and n.names[0].asname is None
        if not (doc or imp or isinstance(n, (ast.Assign, ast.AnnAssign, ast.FunctionDef))): return False
    ok_re_nodes = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Import, ast.ImportFrom)) and n not in tree.body: return False
        if isinstance(n, ast.ImportFrom): return False
        if isinstance(n, ast.Attribute):
            if n.attr.startswith("__"): return False
            if isinstance(n.value, ast.Name) and n.value.id == "re":
                if n.attr not in RE_ATTRS: return False
                ok_re_nodes.add(id(n.value))
            elif n.attr in BANNED: return False
        if isinstance(n, ast.Name):
            if n.id.startswith("__") or n.id in BANNED: return False
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and n.id == "re" and id(n) not in ok_re_nodes: return False
    return True

# --- job 2
LAST = {"code": "", "file": ""}


def judge(ref=None, over=None, artifact=True):
    """-> one word: commit | ledger | refused:<code>. Reads the artifact as untrusted: every rule is checked here again.
    ref: the commit to compare with and to build on (BASE, or the head of main when main moved in piece/).
    over: {path: bytes | None} laid on ref before the comparison (files of main that moved, when judging again)."""
    art, base = Path(os.environ["ART"]), os.environ["BASE"]
    ref = ref or base
    tree = Path(os.environ["TREE"])
    def say(word, code="", path=""):
        if word == "refused":
            LAST.update(code=code, file=path)
            if path: print(f"learn: refused:{code} in {path}")
            return f"refused:{code}"
        print(f"learn: {word}"); return word
    ok, _ = box_tight_shared()
    if not ok: return say("refused", "box")
    new = {}
    if artifact:
        if not art.is_dir(): return say("refused", "artifact")
        if [p for p in art.rglob("*") if not (p.is_file() or p.is_dir()) or p.is_symlink()]: return say("refused", "artifact")
        try: meta = json.loads((art / "learn.json").read_text("utf8"))
        except (OSError, ValueError): return say("refused", "artifact")
        if meta.get("base") != base or meta.get("case") != os.environ["CASE"]: return say("refused", "artifact")
        for p in sorted((art / "files").rglob("*") if (art / "files").is_dir() else []):
            if p.is_dir(): continue
            rel = p.relative_to(art / "files").as_posix()
            if not allowed(rel): return say("refused", "path", rel if rel.isprintable() and len(rel) < 120 else "")
            b = p.read_bytes()
            if len(b) > MAX or SECRET.search(b): return say("refused", "secret", rel)
            new[rel] = b
        extra = [p for p in art.rglob("*") if p.is_file() and p.relative_to(art).parts[0] not in ("files", "learn.json")]
        if extra: return say("refused", "artifact")
        if meta.get("bad"): return say("refused", "outside")
        (STATE / "artifact.json").write_text(json.dumps(sorted(new)), "utf8")
    else:
        for rel in json.loads((STATE / "artifact.json").read_text("utf8")):
            new[rel] = (art / "files" / rel).read_bytes()
    old = tree_files(SRC, ref)
    for p, b in (over or {}).items():
        if b is None: old.pop(p, None)
        else: old[p] = ("100644", b)
    changed = {p: b for p, b in new.items() if p not in old or old[p][1] != b}
    if not changed:
        return say("ledger")
    for p in changed:
        if p in old and old[p][0] != "100644": return say("refused", "path", p)
    # the word filter: every added line of the guide, every changed check
    for p, b in changed.items():
        text = b.decode("utf8", "replace")
        if p == GUIDE:
            lines = added_lines(old[p][1].decode("utf8", "replace") if p in old else "", text)
            if any(word_hit(l) for l in lines): return say("refused", "words", p)
        elif word_hit(text): return say("refused", "words", p)
    # detail 6
    for p, b in changed.items():
        if p != GUIDE and not plain_code(b.decode("utf8", "replace")): return say("refused", "code", p)
    # build the new tree from ref (plus over) and the changed files
    shutil.rmtree(tree, ignore_errors=True); tree.mkdir(parents=True)
    git(tree, "init", "-q")
    for p, (mode, b) in old.items():
        q = tree / p; q.parent.mkdir(parents=True, exist_ok=True); q.write_bytes(b)
        if mode == "120000": q.unlink(); q.symlink_to(b.decode())
    for p, b in changed.items():
        q = tree / p; q.parent.mkdir(parents=True, exist_ok=True); q.write_bytes(b)
    try: c = case()
    except (RuntimeError, ValueError, KeyError): return say("refused", "case")
    added, checks_changed = [], [p for p in changed if p != GUIDE]
    refdir = STATE / "ref"; shutil.rmtree(refdir, ignore_errors=True)
    for p, (mode, b) in old.items():
        q = refdir / p; q.parent.mkdir(parents=True, exist_ok=True); q.write_bytes(b)
    ok_old, rep_old, _ = selftest_shared(refdir)
    base_checks = rep_old.get("checks", {})
    for p in checks_changed:
        n = Path(p).stem
        try: lit_new = literals(changed[p].decode("utf8"))
        except (SyntaxError, UnicodeDecodeError): return say("refused", "parse", p)
        if p in old:
            try: lit_old = literals(old[p][1].decode("utf8"))
            except (SyntaxError, UnicodeDecodeError): return say("refused", "parse", p)
            for k in ("fires_on", "silent_on"):
                if lit_old[k] is None or lit_new[k] is None: return say("refused", "literal", p)
                if not subseq(lit_old[k], lit_new[k]): return say("refused", "examples", p)
                added += [e for e in lit_new[k] if e not in lit_old[k]]
        else:
            for k in ("fires_on", "silent_on"):
                if lit_new[k] is None: return say("refused", "literal", p)
                added += lit_new[k]
            if not lit_new["fires_on"]: return say("refused", "examples", p)
    if GUIDE in changed and GUIDE in old:
        o = old[GUIDE][1].decode("utf8", "replace").split("\n"); g = changed[GUIDE].decode("utf8", "replace").split("\n")
        if not subseq([l for l in o if l.strip()], [l for l in g if l.strip()]): return say("refused", "guide", GUIDE)
    if checks_changed and not any(m in added for m in c["mistake"]):
        return say("refused", "mistake")
    ok_new, rep_new, _ = selftest_shared(tree)
    if not ok_new: return say("refused", "selftest")
    (STATE / "changed.json").write_text(json.dumps({p: changed[p].decode("utf8") for p in sorted(changed)}), "utf8")
    return say("commit")


# --- landing: job land puts a passed result on main itself. Fast-forward, or a rebase / three-way merge of exactly the judged
# files; never force. The normal non-force push is the lock.
def blob(repo, rev, path):
    r = subprocess.run(["git", "-C", str(repo), "ls-tree", "-z", rev, "--", path], capture_output=True, timeout=60)
    out = r.stdout.decode().split("\0")[0]
    if not out: return None
    meta, _ = out.split("\t", 1); mode, _, sha = meta.split()
    return mode, git(repo, "cat-file", "blob", sha)


def merge3(base_b, ours_b, theirs_b):
    """three-way merge of one file: ours and theirs against base -> bytes, or None on a conflict or a delete"""
    if theirs_b is None or (base_b is None and theirs_b != ours_b): return None
    if base_b is None: return ours_b if theirs_b == ours_b else None
    d = STATE / "m3"; d.mkdir(exist_ok=True)
    (d / "ours").write_bytes(ours_b); (d / "base").write_bytes(base_b); (d / "theirs").write_bytes(theirs_b)
    r = subprocess.run(["git", "merge-file", "-p", str(d / "ours"), str(d / "base"), str(d / "theirs")], capture_output=True, timeout=60)
    return r.stdout if r.returncode == 0 else None


def land():
    """prints the answer as its last line: learn: landed <sha> | learn: ledger | learn: refused:<code>"""
    t0 = float(os.environ.get("JOB_T0") or time.time())
    remote, branch = os.environ.get("REMOTE", ""), os.environ.get("BRANCH", "main")
    lid, base = os.environ.get("ID", ""), os.environ["BASE"]
    def answer(line, rc=0):
        print(f"learn: job 2 took {round((time.time() - t0) / 60, 1)} min")
        print(line); return rc
    def refused(code): return answer(f"learn: refused:{code}")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,60}", lid): print("learn: bad id"); return 1
    w = judge()
    if w == "ledger": return answer("learn: ledger")
    if w != "commit": return refused(w.split(":", 1)[1] if ":" in w else "error")
    judged = {p: b.encode("utf8") for p, b in json.loads((STATE / "changed.json").read_text("utf8")).items()}
    if not remote: print("learn: no REMOTE"); return 1
    repo = STATE / "land"; shutil.rmtree(repo, ignore_errors=True); repo.mkdir()
    git(repo, "init", "-q")
    push_env_token = os.environ.get("PUSH_TOKEN", "")
    def fetch(rev):
        git(repo, "fetch", "-q", remote, rev)
    try:
        fetch(base); fetch(f"+refs/heads/{branch}:refs/land/main")
    except RuntimeError: print("learn: cannot fetch base or main"); return 1
    # a retry after a crash: this lesson may be on main already
    for line in git(repo, "log", "--format=%H%x00%B%x01", "-n", "200", "refs/land/main").decode("utf8", "replace").split("\x01"):
        if "\x00" in line:
            sha, body = line.strip("\n").split("\x00", 1)
            if f"Learn-Id: {lid}" in body.split("\n"): return answer(f"learn: landed {sha}")
    try: git(SRC, "fetch", "-q", remote, f"+refs/heads/{branch}:refs/land/main")
    except RuntimeError: print("learn: cannot fetch main"); return 1
    for attempt in (1, 2):
        again_used = False
        main = git(repo, "rev-parse", "refs/land/main").decode().strip()
        files = dict(judged)
        if main != base:
            if git(repo, "merge-base", base, main, ok=(0, 1)).decode().strip() != base:
                return refused("moved")
            moved = git(repo, "diff", "--no-renames", "--name-only", base, main).decode().split("\n")
            moved = [m for m in moved if m]
            piece_moved = any(m == "piece" or m.startswith("piece/") for m in moved)
            for p in judged:
                if p in moved:
                    b0, bm = blob(repo, base, p), blob(repo, main, p)
                    if bm is not None and bm[0] != "100644": return refused("moved")
                    m = merge3(b0[1] if b0 else None, judged[p], bm[1] if bm else None)
                    if m is None: return refused("moved")
                    files[p] = m
            if piece_moved:
                if again_used: return refused("moved")
                again_used = True
                over = {}
                for m in moved:
                    if m.startswith("piece/"):
                        bm = blob(repo, main, m); over[m] = bm[1] if bm else None
                # judge again on main: the artifact's files replaced by the merged ones
                saved_art = {}
                for p, b in files.items():
                    q = Path(os.environ["ART"]) / "files" / p; saved_art[p] = q.read_bytes(); q.write_bytes(b)
                over_rest = {m: b for m, b in over.items() if m not in files}
                w = judge(ref=main, over=over_rest, artifact=False)
                for p, b in saved_art.items(): (Path(os.environ["ART"]) / "files" / p).write_bytes(b)
                if w == "ledger": return answer("learn: ledger")
                if w != "commit": return refused(w.split(":", 1)[1] if ":" in w else "error")
                files = {p: b.encode("utf8") for p, b in json.loads((STATE / "changed.json").read_text("utf8")).items()}
                files = {p: b for p, b in files.items() if allowed(p)}
        git(repo, "read-tree", main)
        for p, b in files.items():
            if not allowed(p): return refused("path")
            sha = git(repo, "hash-object", "-w", "--no-filters", "--stdin", data=b).decode().strip()
            git(repo, "update-index", "--add", "--cacheinfo", f"100644,{sha},{p}")
        tree = git(repo, "write-tree").decode().strip()
        msg = f"learn {lid}: checks and guide after a {os.environ.get('KIND', 'fix')}\n\nLearn-Id: {lid}\n"
        env_id = {"GIT_AUTHOR_NAME": "github-actions[bot]", "GIT_AUTHOR_EMAIL": "41898282+github-actions[bot]@users.noreply.github.com",
                  "GIT_COMMITTER_NAME": "github-actions[bot]", "GIT_COMMITTER_EMAIL": "41898282+github-actions[bot]@users.noreply.github.com"}
        r = subprocess.run(["git", "-C", str(repo), "commit-tree", tree, "-p", main], input=msg.encode(), capture_output=True,
                           env={k: v for k, v in os.environ.items() if k in KEEP} | env_id | {"HOME": str(STATE)})
        if r.returncode: print("learn: commit failed"); return 1
        new = r.stdout.decode().strip()
        cred = ["-c", "credential.helper=", "-c",
                "credential.helper=!f() { echo username=x-access-token; echo \"password=$PUSH_TOKEN\"; }; f"] if push_env_token else []
        p = subprocess.run(["git", "-C", str(repo), *cred, "push", "-q", remote, f"{new}:refs/heads/{branch}"], capture_output=True,
                           timeout=300, env=dict(os.environ, PUSH_TOKEN=push_env_token, GIT_TERMINAL_PROMPT="0"))
        if p.returncode == 0: return answer(f"learn: landed {new}")
        # rejected: fetch, and repeat the merge and the judging once
        try:
            git(repo, "fetch", "-q", remote, f"+refs/heads/{branch}:refs/land/main")
            git(SRC, "fetch", "-q", remote, f"+refs/heads/{branch}:refs/land/main")
        except RuntimeError: print("learn: cannot fetch main"); return 1
        if git(repo, "rev-parse", "refs/land/main").decode().strip() == main:
            print("learn: the push was refused, and main did not move"); return 1
    return refused("moved")


if __name__ == "__main__":
    STATE.mkdir(parents=True, exist_ok=True)
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    if what == "learn": sys.exit(learn())
    if what == "saved": sys.exit(saved())
    if what == "pack": sys.exit(pack())
    if what == "judge":
        w = judge(); print(f"learn: {w}"); sys.exit(0 if w in ("commit", "ledger") else 1)
    if what == "land": sys.exit(land())
    if what == "selftest":
        ok, rep, lines = selftest(Path(os.environ.get("TREE", SRC))); print("\n".join(lines)); sys.exit(0 if ok else 1)
    print(__doc__); sys.exit(2)
