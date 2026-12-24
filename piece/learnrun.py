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
    minutes, t0 = int(os.environ.get("LEARN_MIN", "30")), time.time()
    ok, why = box_tight()
    if not ok: print("learn: REFUSED: the box does not hold"); return 1
    c = case()
    r = str(ROOT)
    me = f"{sys.executable} -I -X utf8 {HERE}/learnrun.py saved"
    (STATE / "settings.json").write_text(json.dumps({
        "permissions": {"allow": [f"Edit(/{r}/piece/checks/*.py)", f"Edit(/{r}/piece/guide.md)"],
                        "deny": ["Read(//proc/**)", "Read(//sys/**)", f"Edit(/{r}/piece/checks/**/*)", f"Edit(/{r}/.learn/**)"]},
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
def judge():
    """-> one word. Reads the artifact as untrusted: every rule is checked here again."""
    art, base = Path(os.environ["ART"]), os.environ["BASE"]
    tree = Path(os.environ["TREE"])
    def say(word, why=""):
        print(f"learn: {word}" + (f" ({why})" if why else "")); return word
    ok, _ = box_tight()
    if not ok: return say("refused", "the box does not hold")
    if not art.is_dir(): return say("refused", "no artifact")
    if [p for p in art.rglob("*") if not (p.is_file() or p.is_dir()) or p.is_symlink()]: return say("refused", "something that is no plain file")
    try: meta = json.loads((art / "learn.json").read_text("utf8"))
    except (OSError, ValueError): return say("refused", "no learn.json")
    if meta.get("base") != base or meta.get("case") != os.environ["CASE"]: return say("refused", "the artifact is of another base or case")
    old = tree_files(SRC, base)
    new = {}
    for p in sorted((art / "files").rglob("*") if (art / "files").is_dir() else []):
        if p.is_dir(): continue
        rel = p.relative_to(art / "files").as_posix()
        if not allowed(rel): return say("refused", "a path that is not piece/checks/<name>.py or piece/guide.md")
        b = p.read_bytes()
        if len(b) > MAX or SECRET.search(b): return say("refused", "a file over the size or with something like a secret")
        new[rel] = b
    extra = [p for p in art.rglob("*") if p.is_file() and p.relative_to(art).parts[0] not in ("files", "learn.json")]
    if extra: return say("refused", "an unexpected file in the artifact")
    if meta.get("bad"): return say("refused", f"job 1 saw {len(meta['bad'])} change(s) outside the rules")
    changed = {p: b for p, b in new.items() if p not in old or old[p][1] != b}
    if not changed:
        return say("ledger", "nothing changed")
    for p in changed:
        if p in old and old[p][0] != "100644": return say("refused", "the old file is no plain file")
    # build the new tree from BASE plus the changed files
    shutil.rmtree(tree, ignore_errors=True); tree.mkdir(parents=True)
    git(tree, "init", "-q")
    for p, (mode, b) in old.items():
        q = tree / p; q.parent.mkdir(parents=True, exist_ok=True); q.write_bytes(b)
        if mode == "120000": q.unlink(); q.symlink_to(b.decode())
    for p, b in changed.items():
        q = tree / p; q.parent.mkdir(parents=True, exist_ok=True); q.write_bytes(b)
    try: c = case()
    except (RuntimeError, ValueError, KeyError): return say("refused", "the case cannot be read")
    added, checks_changed = [], [p for p in changed if p != GUIDE]
    ok_old, rep_old, _ = selftest(SRC)
    base_checks = rep_old.get("checks", {})
    for p in checks_changed:
        n = Path(p).stem
        try: lit_new = literals(changed[p].decode("utf8"))
        except (SyntaxError, UnicodeDecodeError): return say("refused", "a changed check does not parse")
        if p in old:
            try: lit_old = literals(old[p][1].decode("utf8"))
            except (SyntaxError, UnicodeDecodeError): return say("refused", "an old check does not parse")
            for k in ("fires_on", "silent_on"):
                if lit_old[k] is None or lit_new[k] is None: return say("refused", "examples that are not a literal")
                if not subseq(lit_old[k], lit_new[k]): return say("refused", f"an old example of {k} was removed, changed or reordered")
                o = base_checks.get(n, {}).get(k)
                if o is not None and o != lit_old[k]: return say("refused", "the examples that run differ from the ones written")
                added += [e for e in lit_new[k] if e not in lit_old[k]]
        else:
            for k in ("fires_on", "silent_on"):
                if lit_new[k] is None: return say("refused", "examples that are not a literal")
                added += lit_new[k]
            if not lit_new["fires_on"]: return say("refused", "a new check without fires_on")
    if GUIDE in changed and GUIDE in old:
        o = old[GUIDE][1].decode("utf8", "replace").split("\n"); g = changed[GUIDE].decode("utf8", "replace").split("\n")
        if not subseq([l for l in o if l.strip()], [l for l in g if l.strip()]): return say("refused", "a line of the guide was removed or changed")
    if checks_changed and not any(m in added for m in c["mistake"]):
        return say("refused", "the new mistake is not one of the added examples")
    ok_new, rep_new, _ = selftest(tree)
    if not ok_new: return say("refused", "the selftest is red: " + str(rep_new.get("why", "a check is BAD")))
    for p in checks_changed:
        n = Path(p).stem; lit = literals(changed[p].decode("utf8"))
        run = rep_new.get("checks", {}).get(n)
        if not run or run.get("broken") or run["fires_on"] != lit["fires_on"] or run["silent_on"] != lit["silent_on"]:
            return say("refused", "the examples that run differ from the ones written")
    (STATE / "changed.json").write_text(json.dumps(sorted(changed)), "utf8")
    return say("commit", f"{len(changed)} file(s)")


if __name__ == "__main__":
    STATE.mkdir(parents=True, exist_ok=True)
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    if what == "learn": sys.exit(learn())
    if what == "saved": sys.exit(saved())
    if what == "pack": sys.exit(pack())
    if what == "judge": w = judge(); sys.exit({"commit": 0, "ledger": 0, "nothing": 0}.get(w, 1))
    if what == "selftest":
        ok, rep, lines = selftest(Path(os.environ.get("TREE", SRC))); print("\n".join(lines)); sys.exit(0 if ok else 1)
    print(__doc__); sys.exit(2)
