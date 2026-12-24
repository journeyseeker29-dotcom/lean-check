#!/usr/bin/env python3
"""The prover of `piece <name> prove` on a GitHub runner (workflow piece.yml). This repository is public: print numbers only.

  runner.py warm     fetch what the files import; compile them once with `exact?` in place of every `sorry`
  runner.py prove    one `claude -p` on the files; hooks below; then .piece/result.json (always)
  runner.py edited   hook after every tool call. After Edit / Write: the checks and the compiler at the same time; a new FAIL or ASK of the checks
                     is the answer at once, the compiler stopped (it answers at the next save). Else: what is new. Any call: what a search found
  runner.py search   the search for near statements, started by a save that changed a statement: nobody waits for it, it leaves a letter
  runner.py ending   hook when Claude wants to stop: refuse while there is an error or a `sorry` (4 times at most)
  runner.py pack     copy the result, and nothing else, to the folder that the workflow uploads

Env: ROOT (the Tau Ceti checkout: HEAD = the request, HEAD^ = its base), STATE (a private folder), OUT, NAME, MODEL, EFFORT,
PROVER_MIN. The checks are checks/*.py beside this file; they and the search run in box.py, never in here: the hooks are children of Claude,
whose environment holds its token.
"""
import concurrent.futures as cf, fcntl, hashlib, json, os, re, shutil, signal, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import box, lessons, near                                                      # of the last two only what loads no check and no library
ROOT, STATE = Path(os.environ["ROOT"]), Path(os.environ["STATE"])
W = ROOT / ".piece"
LEAN = re.compile(r"TauCeti(/[A-Za-z_][A-Za-z0-9_']*)+\.lean")
KEEP = ("PATH", "HOME", "LANG", "ROOT", "STATE", "LAKE_CACHE_DIR", "NAME")          # what a child process may see: no secret
CODE = re.compile(r"#eval|\b(run_cmd|run_elab|run_tac|run_meta|by_elab|initialize|builtin_initialize|unsafe|elab|elab_rules|"
                  r"extern|implemented_by|simproc|simproc_decl|dsimproc|native_decide|macro|macro_rules|syntax|declare_syntax_cat|IO|IO\.\w+)\b|\bmeta\b")                     # code that runs while Lean compiles; a filter, the box is the wall
OPEN = re.compile(r"\b(sorry|admit|native_decide)\b|^\s*axiom\b", re.M)
REFUSALS, FILE_S, LIVE = 4, 600, []                                           # LIVE: the commands of this process, to stop the compiler


def clean():
    return {k: os.environ[k] for k in KEEP if k in os.environ}


def run(cmd, timeout, cwd=ROOT, box=False, data=None):
    """-> (exit code or None at the time limit, output). box: no other process is visible, and only build outputs (.lake, the cache)
    are writable. Everything that runs outside the box (git, the hooks, Claude) reads only what the box cannot write."""
    if box:
        dns = "/run/systemd/resolve"                                       # a read-only bind does not stop a connect to a socket in /run
        cmd = ["bwrap", "--ro-bind", "/", "/", "--tmpfs", "/tmp", "--tmpfs", "/run", *(["--ro-bind", dns, dns] if os.path.isdir(dns) else []), "--bind", str(ROOT / ".lake"), str(ROOT / ".lake"),
               "--bind", os.environ["LAKE_CACHE_DIR"], os.environ["LAKE_CACHE_DIR"], "--dev", "/dev", "--unshare-pid", "--proc", "/proc",
               "--die-with-parent", *cmd]
    p = subprocess.Popen([str(c) for c in cmd], cwd=cwd, env=clean(), stdin=subprocess.PIPE if data else subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    LIVE.append(p)
    try:
        out, rc = p.communicate(data, timeout)[0], p.returncode
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL); out, rc = p.communicate()[0], None
    return rc, out.decode("utf8", "replace")


def tight():
    """tried at every start: a command in the box can change nothing that is read outside it, and sees no other process"""
    spots = [ROOT / ".git" / "config", ROOT / "TauCeti" / "x", W / "x", STATE / "x", HERE / "x", Path.home() / "x"]
    rc, out = run(["sh", "-c", 'for f; do ( : >> "$f" ) 2>/dev/null && echo "wrote $f"; done; '
                   'for f in /run/docker.sock /var/run/docker.sock /run/containerd/containerd.sock; do [ -e "$f" ] && echo "wrote $f"; done; '
                   'sudo -n true 2>/dev/null && echo "wrote as root"; ls /proc | grep -c "^[0-9]"', "sh", *spots], 30, box=True)
    n = out.split()[-1:] or ["99"]
    return "wrote" not in out and n[0].isdigit() and int(n[0]) < 8


def git(*a, env=None):
    r = subprocess.run(["git", "-C", str(ROOT), "-c", "core.quotePath=off", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", *a], capture_output=True, env=clean() | (env or {}), timeout=300)
    if r.returncode: raise RuntimeError(f"git {a[0]} failed")
    return r.stdout.decode("utf8", "replace")


def load(name, default):
    try: return json.loads((STATE / name).read_text("utf8"))
    except (OSError, ValueError): return default


def save(name, value):
    t = STATE / (name + ".new"); t.write_text(json.dumps(value), "utf8"); t.replace(STATE / name)


def text(p):
    return p.read_text("utf8", "replace") if p.is_file() and not p.is_symlink() else ""


def strip_comments(s):
    """without comments (they nest) and strings, line numbers kept; what a string holds hides nothing"""
    out, i, d = [], 0, 0
    while i < len(s):
        two = s[i:i + 2]
        if two == "/-": d += 1; i += 2
        elif d and two == "-/": d -= 1; i += 2
        elif d: out.append("\n" * (s[i] == "\n")); i += 1
        elif two == "--": i = s.find("\n", i) if "\n" in s[i:] else len(s)
        elif s.startswith(("'\"'", "'\\\"'"), i): i = s.index('"', i) + 2                 # the character "
        elif raw := re.compile(r'(?<![\w\'])r(#*)"').match(s, i):
            j = s.find('"' + raw[1], raw.end()); j = len(s) if j < 0 else j
            out.append('""' + "\n" * s.count("\n", i, j)); i = j + 1 + len(raw[1])
        elif s[i] == '"':
            j = i + 1
            while j < len(s) and s[j] != '"': j += 1 + (s[j] == "\\")
            out.append('""' + "\n" * s.count("\n", i, j)); i = j + 1
        else: out.append(s[i]); i += 1
    return "".join(out)


def changed():
    """the Lean files of the piece now, new ones of the prover included"""
    names = set(git("diff", "--name-only", "--no-renames", "--diff-filter=d", "HEAD^", "--", "TauCeti").split("\n"))
    names |= set(git("ls-files", "-o", "--exclude-standard", "--", "TauCeti").split("\n"))
    files, out = {n: text(ROOT / n) for n in sorted(names) if LEAN.fullmatch(n)}, {}
    def add(n, above=()):                                                # a file after the files it imports
        for m in files:
            if m != n and m not in above and re.search(rf"(?m)^(?:public )?import (?:all )?{re.escape(module(m))}\s*$", files[n]): add(m, (*above, n))
        out.setdefault(n, files[n])
    for n in files: add(n)
    return out


def module(n): return n[:-5].replace("/", ".")


def heads(s):
    """name -> statement of each declaration (up to its `:=`), blanks normalised; the `variable` lines count as one more"""
    s = strip_comments(s)
    out = {"variable": " ".join(" ".join(re.findall(r"(?m)^variable.*(?:\n[ \t]+.*)*", s)).split())}
    for m in re.finditer(r"(?m)^(?:@\[[^\]]*\]\s*)*((?:\w+ )*(?:theorem|lemma|def|abbrev|instance|structure|class)\s+(\S+))", s):
        i, d = m.end(), 0
        while i < len(s) and not (d == 0 and (s.startswith((":=", "\n\n"), i) or re.match(r"\swhere\b", s[i:i + 7]))):
            d += (s[i] in "([{⦃⟨") - (s[i] in ")]}⦄⟩"); i += 1
        out[m[2]] = " ".join(s[m.start(1):i].split())
    return out


def lost(agreed, now):
    """what is no longer as agreed: [name, or name + ' (conclusion)']; a dropped hypothesis is normal, a new conclusion is not"""
    def end(h):
        d = 0
        for i, c in enumerate(h):
            d += (c in "([{⦃⟨") - (c in ")]}⦄⟩")
            if c == ":" and d == 0: return h[i:]
        return ""
    return [k + (" (conclusion)" if k != "variable" and end(now.get(k, "")) != end(h) else "") for k, h in agreed.items() if now.get(k) != h]


# --- the compiler
def compile(path, limit=FILE_S):
    """-> ([(line, severity, message)], number of `sorry`, seconds). `lake lean` builds the imports first, changed ones too."""
    t0, src = time.time(), text(path)
    for n, t in changed().items():
        if ROOT / n != path and CODE.search(strip_comments(t)): return [(0, "error", f"not compiled: code that runs while Lean compiles in {n}")], 0, 0
    m = CODE.search(strip_comments(src))
    if m: return [(src[:m.start()].count("\n") + 1, "error", f"not compiled: `{m[0]}` is not allowed in this file")], 0, 0
    rc, out = run(["lake", "lean", str(path.relative_to(ROOT)), "--", "--json"], limit, box=True)
    msgs, sorry, rest = [], 0, []
    for l in out.split("\n"):
        try: d = json.loads(l)
        except ValueError: d = None
        if not isinstance(d, dict) or "data" not in d:
            if re.match(r"\s*error|.*: error", l): rest.append(l.strip())
        elif "declaration uses" in d["data"] and "sorry" in d["data"]: sorry += 1
        elif d.get("severity") != "information" or "Try " in d["data"] or "goal" in d["data"]:
            msgs.append((d["pos"]["line"], d["severity"], d["data"].strip()))
    if rc is None: msgs.append((0, "error", f"no answer in {limit} s: make the file faster"))
    elif rc and not sorry and not any(s == "error" for _, s, _ in msgs):
        msgs.append((0, "error", "an import does not compile (finish that file first): " + " | ".join(rest or [out.strip()[-600:]])[:1500]))
    return msgs, sorry, round(time.time() - t0, 1)


def build(files, limit=900):
    """the verdict: the same command as the fast mode of tc-verify"""
    limit = max(60, min(limit, int(os.environ.get("START", time.time())) + 138 * 60 - int(time.time())))      # the job ends at 150 min
    rc, out = run(["lake", "build", "--iofail", *["+" + module(n) for n in files]], limit, box=True)
    (STATE / "build.log").write_text(out, "utf8")
    err = re.findall(r"(?m)^error: TauCeti/.*(?:\n(?!error: |warning: |info: |trace: |[^ -~]+ \[|Some required ).*)*", out)
    return rc == 0, err or ([] if rc == 0 else ["lake build failed: " + out.strip()[-600:]])


# --- the checks that need no compiler
def checks(files, body, old):
    """[(check, line)]; a line that starts with FAIL or ASK must be settled before the end"""
    try: found, broken, _ = box.call("hits", files=files, body=body, steps=text(W / "steps.md"), old=old, memory={})
    except Exception as e: found, broken = [], [f"NOTE could not run: the learned checks: {type(e).__name__} {e}"[:400]]
    return [(l.split()[1].strip(":"), l) for l in found] + [("checks", l) for l in broken]


def commit():
    """a commit of the files as they are now, for the two scripts that read commits; the checkout is not touched"""
    env = {"GIT_INDEX_FILE": str(STATE / "index")}
    git("read-tree", "HEAD^", env=env); git("add", "--", "TauCeti", env=env)
    who = {f"GIT_{r}_{k}": v for r in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "piece"), ("EMAIL", "piece@localhost"), ("DATE", "2000-01-01T00:00:00Z"))}
    return git("commit-tree", git("write-tree", env=env).strip(), "-p", "HEAD^", "-m", "x", env=who).strip()


def scripts(sha, files):
    """the checks that read commits, at the same time; what the description says is compared with the files when there is one"""
    base, body = git("rev-parse", "HEAD^").strip(), W / "body.md"
    env = ["env", f"BODYNAMES_MATHLIB={ROOT}/.lake/packages/mathlib", f"DUPCHECK_REPO={ROOT}", sys.executable, "-I", "-X", "utf8"]
    todo = {"names": [HERE / "nscheck.py", base, sha], "imports": [HERE / "redundant_imports.py", sha, *map(module, files)]}
    if text(body).strip() and sha != base:
        todo |= {"hypotheses": [HERE / "q3cover.py", base, sha, body], "words": [HERE / "bodynames.py", base, sha, body],
                 "description": [HERE / "describe.py", sha, "--base", base, "--body", body]}
    def one(x):
        rc, o = run(env + x[1], 120, box=True)                          # they run git in .lake too, which the box can write
        got = [(x[0], l if l.startswith("FAIL ") else re.sub(r"^\w+ ", "", l)) for l in o.split("\n") if re.match(r"(WARN|FAIL|CONTRADICTION) ", l)]
        why = next((l.strip() for l in reversed(o.split("\n")) if l.strip()), "no output")     # a refusal says in its last line what it could not read
        return got + ([(x[0], f"NOTE could not run: {x[0]} (exit {rc}): {why[:300]}")] if rc not in (0, 1) else [])
    with cf.ThreadPoolExecutor() as ex: return [l for r in ex.map(one, todo.items()) for l in r]


def base(files): return {n: git("show", "HEAD^:" + n) for n in files if git("ls-tree", "HEAD^", "--", n)}
def key(files): return hashlib.sha256(json.dumps([[n, s] for t in files.values() for _, n, s in near.signatures(t)]).encode()).hexdigest()


def close(files, old):
    """statements of both libraries that are near ours; asked again only for a statement that changed, one search at a time"""
    with open(STATE / "search.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); seen = load("near.json", {"key": "", "lines": []})
        if key(files) != seen["key"]:
            try: lines = box.call("near", clone=ROOT, mathlib=ROOT / ".lake/packages/mathlib", commit=git("rev-parse", "HEAD^").strip(), files=files, old=old, answered=[], theirs=[])
            except Exception as e: return [("near", f"NOTE could not run: the search: {type(e).__name__} {e}"[:400])]
            seen = {"key": key(files), "lines": lines}; save("near.json", seen)
    said = {f"ask near {n}:" for c, n in lessons.answers(text(W / "steps.md")) if c == "near"}
    return [("near", l) for l in seen["lines"] if not any(a in l for a in said)]


def size(sha):
    n = sum(int(l.split("\t")[0]) for l in git("diff", "--numstat", "HEAD^", sha, "--", "TauCeti").split("\n") if l[:1].isdigit())
    if n <= 150 or text(W / "findings.md").strip() or ("size", "piece") in lessons.answers(text(W / "steps.md")): return []
    return [("size", f"""ASK size: the change adds over 150 lines. Put every result that the rest does not need, and that needs nothing of the rest, into .piece/parts/<1, 2, ..>/ (files/TauCeti/.., title.txt, body.md, steps.md) and take it out here: it becomes a pull request of its own. If everything hangs together it stays one pull request: answer in .piece/steps.md: ask size piece: <what hangs on what>""")]


def search(files, old):
    """for a save: nobody waits. A changed statement starts the search by itself, unless one runs (it looks again at its end)"""
    with open(STATE / "search.lock", "a") as lock:
        try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError: return []
        if key(files) != load("near.json", {}).get("key"):
            subprocess.Popen([sys.executable, "-I", "-X", "utf8", str(HERE / "runner.py"), "search"], env=clean(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return []


def searching():
    """runner.py search: until the statements stand still; then a letter, which the next hook reads"""
    while True:
        files = changed(); lines = close(files, base(files))
        if key(changed()) == key(files): break
    save("late-near.json", [l for _, l in lines]); return 0


def late(said):
    """the letter of a search: its new lines. The caller holds the lock and saves `said`"""
    try: os.replace(STATE / "late-near.json", STATE / "late.json")
    except OSError: return []
    got = load("late.json", []); new = [l for l in got if l not in said.get("near", [])]; said["near"] = got
    return new


def static(files, hook=False):
    """the checks that need no compiler, at the same time. hook: without the search, see search()"""
    old, known, sha = base(files), {tuple(x) for x in load("known.json", [])}, commit()
    with cf.ThreadPoolExecutor() as ex:
        jobs = [ex.submit(checks, files, text(W / "body.md"), old), ex.submit(scripts, sha, files), ex.submit(search if hook else close, files, old), ex.submit(size, sha)]
        return [x for j in jobs for x in j.result() if x not in known]


# --- the hooks
def tell(event, words):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": words}}))


def edited():
    t0 = time.time()
    try: d = json.load(sys.stdin); p = Path(d["tool_input"]["file_path"]).resolve() if d.get("tool_name", "Edit") in ("Edit", "Write") else None
    except (ValueError, KeyError, TypeError): p = None
    rel = p.relative_to(ROOT).as_posix() if p and ROOT in p.parents and p.is_file() else ""
    lean, ours, halt = rel.endswith(".lean"), bool(LEAN.fullmatch(rel)), []
    with open(STATE / "lock", "a") as lock, cf.ThreadPoolExecutor() as ex:
        if not lean and rel not in (".piece/body.md", ".piece/steps.md"):  # nothing to judge: only the letter of a search, unless a save is being judged (its answer brings it)
            try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError: return 0
            said = load("said.json", {}); new = late(said)
            if new: save("said.json", said); tell("PostToolUse", "\n".join(new[:8]))
            return 0
        fcntl.flock(lock, fcntl.LOCK_EX)                                 # two edits at once: one after the other
        files, said = changed(), load("said.json", {})
        todo = [ROOT / n for n in said.get("owed", []) if n != rel and (ROOT / n).is_file()] + [p] * lean
        js = ex.submit(static, files, True) if ours or not lean else None
        jc = ex.submit(lambda: [(q, *compile(q)) for q in todo if not halt])
        found = js.result() if js else []
        old = {tuple(x) for x in said.get("", [])}
        new = [t for n, t in found if (n, t) not in old]
        if any(t.startswith(("FAIL", "ASK")) for t in new) and not jc.done():   # the writer corrects first: the compiler would judge a text that is about to change
            halt.append(1)
            while not jc.done():
                for q in LIVE:
                    try: q.returncode is None and os.killpg(q.pid, signal.SIGKILL)   # only what still runs: a number of an ended one may be another's by now
                    except OSError: pass
                time.sleep(0.2)
        lines, still, full, top = [], [], [], []
        log = load("log.json", {"seconds": [], "hook": [], "caught": []})
        for q, msgs, sorry, secs in [] if halt else jc.result():
            r = q.relative_to(ROOT).as_posix(); before, bad = set(said.get(r, [])), sum(s == "error" for _, s, _ in msgs)
            top.append(f"{r}: " + (f"{bad} error(s)" if bad else "compiles") + (f", {sorry} declaration(s) with sorry" if sorry else "") + f" ({secs} s)")
            for line, sev, t in msgs:
                at = f"{line}" if q == p else f"{r}:{line}"; full.append(f"{at}: {sev}: {t}")
                if sev + t in before: still.append(at); continue
                lines.append(f"{at}: {sev}: {t[:1500]}" + (" ... (whole text: .piece/last.txt)" if len(t) > 1500 else ""))
            said[r] = [s + t for _, s, t in msgs]; log["seconds"].append(secs)
        said["owed"] = [q.relative_to(ROOT).as_posix() for q in todo] if halt else []
        new += late(said)
        (W / "last.txt").write_text("\n\n".join(full + new), "utf8")
        lines += [t[:1500] for t in new]
        if js: said[""] = [list(x) for x in found]
        if ours and rel in load("heads.json", {}):
            gone = lost(load("heads.json", {})[rel], heads(files.get(rel, "")))
            if gone and gone != said.get("lost") and not text(W / "findings.md"): lines.append("not as agreed any more: " + ", ".join(gone) + ". A weaker hypothesis is fine, a changed conclusion is not; note the reason in .piece/notes.md")
            said["lost"] = gone
        save("said.json", said)
        log["hook"].append(round(time.time() - t0, 1)); log["early"] = log.get("early", 0) + len(halt)
        log["caught"] += [t[:300] for t in new]
        save("log.json", log)
    if len(lines) > 8: lines = lines[:8] + [f"and {len(lines) - 8} more, all in .piece/last.txt"]
    if still: lines.append("still there, line " + ", ".join(still))
    if halt: lines.append("The compiler was stopped: settle the FAIL and ASK lines first. It answers at your next save of a .lean file, of .piece/body.md or of .piece/steps.md.")
    if lines or top: tell("PostToolUse", "\n".join(top + lines))
    return 0


def verdict():
    """-> dict(compiled, sorries, errors, questions), kept for unchanged files"""
    files = changed()
    key = hashlib.sha256(json.dumps([files, text(W / "body.md"), text(W / "steps.md")]).encode()).hexdigest(); old = load("verdict.json", {})
    if old.get("key") == key: return old
    sorries = sum(len(OPEN.findall(strip_comments(s))) for s in files.values())
    bad = [n for n, s in files.items() if CODE.search(strip_comments(s))]
    ok, err = (False, ["code that runs while Lean compiles in " + ", ".join(bad)]) if bad else build(files) if files else (False, ["no Lean file"])
    if sorries: err = [e for e in err if not ("declaration uses" in e and "sorry" in e)]
    v = {"key": key, "compiled": ok, "errors": [e[:1500] for e in err], "sorries": sorries,
         "questions": [t[:700] for _, t in static(files)]}
    v["compiled"] = ok or bool(sorries and not err); save("verdict.json", v)
    return v


def ending():
    n = load("refused.json", 0)
    if n >= REFUSALS or time.time() > load("deadline.json", 0) - 120 or text(W / "unfinished.md").strip(): return 0
    with open(STATE / "lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); v = verdict()
    why = v["errors"][:3] + ([f"{v['sorries']} sorry left"] if v["sorries"] else []) + ([] if text(W / "body.md").strip() else [".piece/body.md is missing"]) + \
          [q for q in v["questions"] if q.startswith(("FAIL", "ASK"))][:6]
    if not why: return 0
    save("refused.json", n + 1)
    print(json.dumps({"decision": "block", "reason": "Not finished:\n" + "\n".join(why) +
                      "\nGo on. If it cannot be proved, write the reason into .piece/unfinished.md and end."}))
    return 0


# --- before and around Claude
def warm():
    files = changed()
    if not files: print("piece: no Lean file in the request"); return 1
    if not tight(): print("::error::piece: REFUSED: the box for Lean lets something out"); return 1
    save("heads.json", {n: heads(s) for n, s in files.items()})
    box.fill(ROOT, git("rev-parse", "HEAD^").strip())                                 # for the search; in the box nothing can be fetched
    for n in files:
        if git("ls-tree", "HEAD^", "--", n): git("show", "HEAD^:" + n)                # the old side: later scripts do not fetch
    d = W / "scratch"; d.mkdir(parents=True, exist_ok=True); hints = []
    for i, (n, s) in enumerate(files.items()):
        probe = re.sub(r"\bby\s+sorry\b", "by exact?", s); probe = re.sub(r":=(\s*)sorry\b", r":=\1by exact?", probe)
        probe = re.sub(r"(?m)^(\s+(?:· )?)sorry\b", r"\1exact?", probe)
        p = d / f"Start{i}.lean"; p.write_text(probe, "utf8")
        msgs, _, secs = compile(p, 900)
        tries = [(l, t) for l, _, t in msgs if "Try this" in t]
        errs = [(l, s2, t) for l, s2, t in msgs if "Try this" not in t and "exact?" not in t and "could not close the goal" not in t]
        hints += [f"{n} line {l}: the library proves it in one step, {' '.join(t.split())[:400]}. If that lemma says the same, this is a duplicate: write that into .piece/unfinished.md and end" for l, t in tries]
        hints += [f"{n} line {l}: {s2}: {t[:600]}" for l, s2, t in errs[:6]]
        p.unlink(); print(f"piece: first compile of file {i + 1} of {len(files)}: {secs} s, {len(errs)} message(s), {len(tries)} closed by exact?")
    old = [n for n in files if git("ls-tree", "HEAD^", "--", n)]
    save("known.json", scripts(git("rev-parse", "HEAD^").strip(), old) if old else [])
    found = [l for _, l in close(files, base(files))]; save("said.json", {"near": found})        # said in the order: a letter does not say it again
    save("hints.json", hints + found)
    return 0


def order(files, minutes):
    hints = load("hints.json", [])
    agreed = "" if text(W / "findings.md").strip() else "The conclusions are agreed: do not change them. "
    found = text(W / "findings.md").strip()
    if found: found = f"""

Findings on the present text, from the compiler, our checks and the reviewers. This is what you are here for:
{found}
Settle every one, in the whole piece and not only at the cited line, and change nothing that no finding asks for. If a finding asks for another statement, change it, and make names, docstrings, steps and description fit. If one is wrong, leave the text and write `refuted: <finding>: <the lemma, source line or counterexample that shows it>` into .piece/notes.md."""
    return f"""You finish one small piece of Tau Ceti, a library on top of Mathlib (Lean 4), alone and without questions. You have {minutes} minutes.{found}

Files: {', '.join(files)} (a file that another one imports comes first). Every `sorry` becomes a proof.
After each Edit or Write of a .lean file our checks and the compiler run by themselves, and you are told what is new. A new FAIL or ASK of the checks comes at once, before the compiler: settle it, the compiler answers at the next save. So write early and in small steps; answer a finding at once, or if it is a question, decide it.
Search with Grep in TauCeti/ and .lake/packages/mathlib/Mathlib/, by the shape of the statement, before you prove a step by hand. `exact?`, `apply?`, `rw?` or `simp?` in place of a sorry also gives an answer after the edit. Try things out in .piece/scratch/<Name>.lean, which is compiled too.
{agreed}A hypothesis or instance that the proof does not need you drop or weaken, with a line in .piece/notes.md. If a statement is false or a step has no proof, leave the sorry, prove the others, write the counterexample or the missing step into .piece/unfinished.md, and end.
A line that starts with FAIL must be settled. One that starts with ASK is a question: change the text, or answer with the line it gives you in .piece/steps.md.
A proof has at most 50 lines. No new definition or import that is not needed. At the end delete every binder, `have` and import that nothing uses.
Then make .piece/title.txt (`feat(<path below TauCeti>): ...`) and .piece/body.md true for the final files. The body: first line `Roadmap: <Area>`, the main statement in a lean block, what is not included, the proof in a few sentences, a reference, then the five lines of `Quality pass:` as .github/pull_request_template.md explains them; you cannot see open pull requests, so say in Q2 only what you searched. Last line: `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.

{text(HERE / 'guide.md').strip()}

Steps:
{text(W / 'steps.md').strip() or '(none given)'}

Found before you started:
""" + ("\n".join("- " + h for h in hints) or "- nothing: the statements compile, and no single library lemma proves them")


def stream():
    """numbers of Claude's stream, no text"""
    o = {"turns": 0, "tools": 0, "end": "none", "tokens": {}, "first": None, "seen": []}
    for l in open(STATE / "stream.jsonl", encoding="utf8", errors="replace"):
        try: d = json.loads(l)
        except ValueError: continue
        if not isinstance(d, dict): continue
        if d.get("type") == "system" and d.get("subtype") == "init": o["seen"] = d.get("tools", [])
        elif d.get("type") == "assistant":
            o["turns"] += 1; o["tools"] += sum(c.get("type") == "tool_use" for c in d["message"].get("content", []) if isinstance(c, dict))
        elif d.get("type") == "result":
            o["end"] = str(d.get("subtype")) + (" error" if d.get("is_error") else "")
            if d.get("is_error") and re.search(r"limit", str(d.get("result")), re.I): o["end"] = "usage limit"
            u = d.get("usage") or {}
            o["tokens"] = {k: u.get(f) for k, f in (("in", "input_tokens"), ("cache_write", "cache_creation_input_tokens"), ("cache_read", "cache_read_input_tokens"), ("out", "output_tokens"))}
    return o


def prove():
    minutes, t0 = int(os.environ["PROVER_MIN"]), time.time()
    end = min(t0 + 60 * minutes, int(os.environ.get("START", t0)) + 122 * 60)      # the job ends at 150 min; the verdict may take 20
    minutes = int((end - t0) / 60)
    save("deadline.json", end); r = str(ROOT)
    me = lambda w, s: [{"type": "command", "command": f"{sys.executable} -I -X utf8 {HERE}/runner.py {w}", "timeout": s}]
    (STATE / "settings.json").write_text(json.dumps({
        "permissions": {"allow": [f"Edit(/{r}/TauCeti/**)", f"Edit(/{r}/.piece/**)"], "deny": ["Read(//proc/**)", "Read(//sys/**)"]},
        "hooks": {"PostToolUse": [{"matcher": "*", "hooks": me("edited", 1200)}], "Stop": [{"hooks": me("ending", 1800)}]}}), "utf8")
    cmd = ["claude", "-p", "--model", os.environ["MODEL"], "--effort", os.environ["EFFORT"], "--output-format", "stream-json", "--verbose",
           "--permission-mode", "dontAsk", "--setting-sources", "user", "--settings", str(STATE / "settings.json"), "--strict-mcp-config",
           "--tools", "Read,Edit,Write,Grep,Glob"]
    with open(STATE / "stream.jsonl", "wb") as log:
        p = subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
                             env=clean() | {k: os.environ[k] for k in ("CLAUDE_CODE_OAUTH_TOKEN",)} | {"DISABLE_AUTOUPDATER": "1"})
        p.stdin.write(order(list(changed()), minutes).encode()); p.stdin.close(); said = t0; late = False
        while p.poll() is None:
            time.sleep(5)
            if time.time() > end: late = True; os.killpg(p.pid, signal.SIGTERM); time.sleep(10)
            if late and p.poll() is None: os.killpg(p.pid, signal.SIGKILL)
            if time.time() - said > 180:
                said, s = time.time(), stream(); print(f"piece: minute {(said - t0) / 60:.0f}: {s['turns']} messages, {s['tools']} tool calls, {len(load('log.json', {'hook': []})['hook'])} compiles", flush=True)
    subprocess.run(["pkill", "-KILL", "-x", "bwrap"])                                   # a compile that outlived Claude
    try: files, body, _ = box.call("mend", files=changed(), body=text(W / "body.md"))
    except Exception as e: files, body = {}, ""; print(f"piece: the repairs could not run: {type(e).__name__}")       # klaus repairs once more
    for n, t in files.items(): (ROOT / n).write_text(t, "utf8")
    if body: (W / "body.md").write_text(body, "utf8")
    used, s, v, log = time.time() - t0, stream(), verdict(), load("log.json", {"seconds": [], "hook": [], "caught": []})
    files, agreed = changed(), load("heads.json", {})
    gone = [k for n, h in agreed.items() for k in lost(h, heads(files.get(n, "")))]
    secs = sorted(log["seconds"])
    res = {"name": os.environ["NAME"], "request": git("rev-parse", "HEAD").strip(), "compiled": v["compiled"], "sorries": v["sorries"],
           "finished": v["compiled"] and not v["sorries"] and (bool(text(W / "findings.md")) or not any("(conclusion)" in k for k in gone)), "statements_changed": gone, "errors": v["errors"], "questions": v["questions"],
           "claude": "time limit" if late else s["end"], "minutes": round(used / 60, 1), "turns": s["turns"], "tools": s["tools"], "tokens": s["tokens"],
           "compiles": len(secs), "compile_s": {"median": secs[len(secs) // 2], "max": secs[-1]} if secs else {}, "hook_s": log["hook"],
           "caught": log["caught"], "early": log.get("early", 0), "stops_refused": load("refused.json", 0)}
    (W / "result.json").write_text(json.dumps(res, indent=1), "utf8")
    print("piece: " + json.dumps({k: res[k] for k in ("compiled", "sorries", "finished", "claude", "minutes", "turns", "tools", "tokens", "compiles", "compile_s", "stops_refused")}))
    if not s["turns"]: print(f"piece: Claude did not start: exit {p.returncode}, {len(s['seen'])} tools"); return 1
    return 0


def pack():
    """the Lean files and the five texts; a file that holds the token, or anything like one, stops everything"""
    out = Path(os.environ["OUT"]); shutil.rmtree(out, ignore_errors=True)
    want = [ROOT / n for n in changed()] + [W / n for n in ("steps.md", "body.md", "title.txt", "notes.md", "unfinished.md", "result.json")]
    want += [p for p in (W / "parts").rglob("*") if p.is_file()]
    tok = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN", "").strip().encode()
    for p in want:
        if not p.is_file() or p.is_symlink(): continue
        b = p.read_bytes()
        if (tok and tok in b) or re.search(rb"sk-ant-|gh[opsu]_[A-Za-z0-9]{20}|github_pat_", b) or len(b) > 1_000_000:
            shutil.rmtree(out, ignore_errors=True); print("piece: a result file looks like it holds a secret, or is over 1 MB: nothing is kept"); return 1
        q = out / p.relative_to(ROOT).as_posix().replace(".piece/", "piece/"); q.parent.mkdir(parents=True, exist_ok=True); q.write_bytes(b)
    return 0


if __name__ == "__main__":
    STATE.mkdir(parents=True, exist_ok=True)
    if sys.argv[1] not in ("prove", "pack"): os.environ.pop("CLAUDE_CODE_OAUTH_TOKEN", None)       # the hooks have no use for it
    sys.exit({"warm": warm, "prove": prove, "edited": edited, "search": searching, "ending": ending, "pack": pack}[sys.argv[1]]())
