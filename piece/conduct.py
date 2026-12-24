#!/usr/bin/env python3
"""conduct.py - the only program that klaus.yml gives the login to. It fetches the private tools and the stored piece, runs klaus.py until the
piece is done, needs a person, or this machine's time is over, and stores the piece.

THIS REPOSITORY IS PUBLIC. What klaus.py and the other tools print goes into .piece/klaus.log of the piece, on its private branch. The public log
gets exit codes, minutes and links to runs of this repository. An error in here is named by its kind only.

  conduct.py run      the piece PIECE with COMMAND ("" | check | looked | fix <n> | fix <n> check | fix <n> looked)
  conduct.py again    on a machine of its own, when the time was over or the first machine got nowhere: counts, and starts the next run
Env: GH_TOKEN = the login | KLAUS_STORE = <owner>/<name> of the private repository (tools in its folder piece/, branch klaus/<piece> per piece) |
READ_TOKEN = the job's own token | K = an empty folder | START = when the job began | ID = the mark of this start | what setup.sh names.
Exit codes of klaus.py: 0 done | 1 a person must look | 2 no verdict: 3 more tries | 3 a limit: wait, try again | 5 time is over: the next run.
The output `code` of the step is the last of them; it stays empty when klaus.py did not get to its end or its result could not be stored.
"""
import json, os, pathlib, re, shutil, signal, subprocess, sys, threading, time, traceback

HERE, K = pathlib.Path(__file__).resolve().parent, pathlib.Path(os.environ["K"])
CI, OWNER, PIECE, COMMAND = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_REPOSITORY_OWNER"], os.environ["PIECE"], os.environ.get("COMMAND", "").split()
PY, TOOLS, LOG = [sys.executable, "-I", "-X", "utf8"], K / "tools", K / "work" / PIECE / ".piece" / "klaus.log"
T0, LAST = float(os.environ.get("START") or time.time()), 330                       # minutes; the job ends at 350, GitHub's limit is 360
GH = """#!/bin/bash
# reading the runs of this repository is paid by the job's own token; everything else, and what that token cannot read, by the login
case "$*" in "run view "*"-R $GITHUB_REPOSITORY"*|"run list "*"-R $GITHUB_REPOSITORY"*|"api repos/$GITHUB_REPOSITORY/actions/runs/"*|"api -i repos/$GITHUB_REPOSITORY/actions/workflows/klaus.yml/runs"*)
  t=$(mktemp); GH_TOKEN=$READ_TOKEN REAL "$@" > "$t" 2> /dev/null && { cat "$t"; rm -f "$t"; exit 0; }; rm -f "$t";;
esac
exec REAL "$@"
"""


class Stop(Exception):
    """said in public: no private word in it. final: another machine would get no further"""
    def __init__(self, text, final=False): super().__init__(text); self.final = final


def minutes(): return (time.time() - T0) / 60


def say(text):
    print("klaus: " + text, flush=True)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf8") as f: f.write(text + "\n\n")


KEEP, LOCK = [], threading.Lock()                                                   # what is said before the folder of the piece is here
HIDE = [v.encode() for v in (os.environ.get("GH_TOKEN", ""), os.environ.get("READ_TOKEN", "")) if len(v) > 7]


def hide(data):
    """no login in the private log and in no message, should a program ever print one"""
    for v in HIDE: data = data.replace(v, b"***")
    return data


def note(data):
    """into the private log"""
    with LOCK:
        KEEP.append(hide(data))
        if not (K / "work" / PIECE).is_dir(): return
        LOG.parent.mkdir(exist_ok=True)
        with open(LOG, "ab") as f: f.write(b"".join(KEEP))
        KEEP.clear()


def quiet(cmd, tries=3, fine=(0,), timeout=900):
    """-> exit code. What it prints goes to the private log"""
    for i in range(tries):
        if i: time.sleep(20 * i)
        try: p = subprocess.run([str(c) for c in cmd], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout); rc, out = p.returncode, p.stdout
        except subprocess.TimeoutExpired as e: rc, out = 124, e.stdout or b""
        if out or rc: note(f"$ {' '.join(pathlib.Path(str(c)).name for c in cmd[:7])} .. exit {rc}\n".encode() + out)
        if rc in fine: break
    return rc


def program(name, *a, **kw): return quiet([*PY, TOOLS / name, *a], **kw)


def login():
    """for gh and git of this process and its children; no file, no address and no argument ever holds it"""
    home, real = K / "home", shutil.which("gh") or "/usr/bin/gh"
    for d in (home, K / "bin", K / "work", K / "prereview-bodies"): d.mkdir(parents=True, exist_ok=True)
    (K / "bin/gh").write_text(GH.replace("REAL", real), "utf8", newline="\n"); (K / "bin/gh").chmod(0o755)
    conf = [("credential.helper", ""), ("credential.https://github.com.helper", '!f() { echo username=x-access-token; echo "password=$GH_TOKEN"; }; f')]
    os.environ.update({f"GIT_CONFIG_{w}_{i}": x[j] for i, x in enumerate(conf) for j, w in enumerate(("KEY", "VALUE"))} | {
        "GIT_CONFIG_COUNT": str(len(conf)), "GIT_TERMINAL_PROMPT": "0", "HOME": str(home), "PATH": f"{K}/bin:{os.environ['PATH']}", "PYTHONUNBUFFERED": "1", "PIECE_CONF": str(K / "piece.json")} |
        {f"GIT_{r}_{k}": v for r in ("AUTHOR", "COMMITTER") for k, v in (("NAME", OWNER), ("EMAIL", f"{OWNER}@users.noreply.github.com"))})


def settings(own):
    """the config of klaus.py: what the private klaus.json says (the switch, the commands for messages), and where things are on this machine"""
    e, t = os.environ, K / "piece.new"
    t.write_text(json.dumps(json.loads(own.replace("{private}", str(K / "private"))) | {
        "work": str(K / "work"), "clone": e.get("DUPCHECK_REPO"), "mathlib": e.get("BODYNAMES_MATHLIB"), "roadmap": e.get("BODYNAMES_ROADMAP"), "tk": str(TOOLS / "tk"), "piece": str(HERE),
        "store": [*PY, str(TOOLS / "klaus_store.py"), "store"], "start": [*PY, str(TOOLS / "klaus_start.py"), "start"]}), "utf8"); os.replace(t, K / "piece.json")


def tools():
    """the private tools, and over them this folder: of a check there is one copy, the public one"""
    p = K / "private"; shutil.rmtree(p, ignore_errors=True)
    if quiet(["git", "clone", "-q", "--depth", "1", "--single-branch", "--branch", "main", f"https://github.com/{os.environ['KLAUS_STORE']}", p]): raise Stop("the private tools could not be read")
    if not all((p / "piece" / x).is_file() for x in ("klaus.py", "klaus.json", "klaus_store.py", "klaus_start.py")): raise Stop("the private tools are not complete", final=True)
    shutil.copytree(p / "piece", TOOLS); shutil.rmtree(TOOLS / "checks", ignore_errors=True)
    shutil.copytree(HERE, TOOLS, dirs_exist_ok=True); shutil.copy(HERE / "gate-rules.json", K); settings((p / "piece/klaus.json").read_text("utf8"))


def switch(every=300):
    """the switch may be turned while Klaus runs: klaus.json is read again every 5 minutes"""
    git = ["git", "--git-dir", str(K / "switch")]; subprocess.run([*git, "init", "-q", "--bare"], capture_output=True)
    while True:
        time.sleep(every)
        if quiet([*git, "fetch", "-q", "--depth", "1", f"https://github.com/{os.environ['KLAUS_STORE']}", "refs/heads/main"], tries=1, timeout=120): continue
        try: settings(subprocess.run([*git, "show", "FETCH_HEAD:piece/klaus.json"], capture_output=True, timeout=120).stdout.decode())
        except ValueError: note(b"klaus.json could not be read again\n")


def klaus(words, shown):
    """one call -> (exit code, the end of what it said). It ends by itself in time (KLAUS_MINUTES); when it does not, it is ended"""
    left, late, tail = max(LAST - minutes(), 1), [], []
    note(f"\n=== {time.strftime('%F %H:%M:%SZ', time.gmtime())} run {os.environ.get('GITHUB_RUN_ID', '')}: klaus {' '.join(words)}, {left:.0f} minutes\n".encode())
    p = subprocess.Popen([*PY, str(TOOLS / "klaus.py"), *words], cwd=K, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True, env={**os.environ, "KLAUS_MINUTES": f"{left:.0f}"})
    end = threading.Timer(60 * (left + 5), lambda: (late.append(1), os.killpg(p.pid, signal.SIGKILL))); end.daemon = True; end.start()
    for l in p.stdout:
        l = hide(l); note(l); tail = [*tail[-39:], l.decode("utf8", "replace")]
        for u in re.findall(rf"https://github\.com/{re.escape(CI)}/actions/runs/\d+", tail[-1]):
            if u not in shown: shown.add(u); say(f"minute {minutes():.0f}: {u}")
    rc = p.wait(); end.cancel()
    return 5 if late else rc if rc in (0, 1, 2, 3, 5) else 2, "".join(tail)


def pause(code, tail, bad):
    """seconds until the next try here"""
    if code == 2: return 60 * 3 ** bad
    m = re.findall(r"after (\d\d):(\d\d):(\d\d)Z", tail)                            # GitHub says when, Claude's limit does not
    return min(max((int(m[-1][0]) * 3600 + int(m[-1][1]) * 60 + int(m[-1][2]) - time.time()) % 86400, 60), 3900) if m else 1800


def person(code, tail):
    """a message, by the command in klaus.json: this piece stands still until somebody looks"""
    cmd = json.loads((K / "piece.json").read_text("utf8")).get("person", []); words = {"{subject}": f"klaus {PIECE}: a person must look (exit {code})", "{text}": "Last output:\n" + tail.strip()[-3000:]}
    if cmd: quiet([words.get(x, x) for x in cmd], timeout=200)


def run():
    login(); tools(); fix, look, mark = COMMAND[:1] == ["fix"], COMMAND[-1:] == ["check"], K / "work" / PIECE / ".piece" / "start.json"
    rc = program("klaus_store.py", "load", PIECE, fine=(0, 4))
    if rc == 4 and not fix: raise Stop("nothing is stored under this name", final=True)
    if rc not in (0, 4): raise Stop("the stored piece could not be read")
    if os.environ.get("ID") and mark.exists() and json.loads(mark.read_text("utf8")).get("id") != os.environ["ID"]: say("a later start has this piece, nothing to do here"); return 0
    if LOG.exists() and LOG.stat().st_size > 2_000_000: LOG.write_bytes(LOG.read_bytes()[-1_000_000:])
    threading.Thread(target=switch, daemon=True).start()
    words, bad, shown = COMMAND if fix else [PIECE, *COMMAND], 0, set()
    while True:
        code, tail = klaus(words, shown); say(f"exit {code} after {minutes():.0f} minutes"); bad += code == 2
        if words[-1] == "looked": words = words[:-1]                                # said once
        if code in (0, 1, 5) or bad > 3: break
        wait = pause(code, tail, bad)
        if minutes() + wait / 60 > LAST - 40: code = 5; break
        time.sleep(wait)
    if look and code == 5: code = 2                                                 # a look is not gone on with
    if code in (1, 2) and not look: person(code, tail)
    if program("klaus_store.py", "store", PIECE, tries=2, timeout=200): raise Stop("the piece could not be stored at the end")
    if code == 5: say("the time of this machine is over, the next run goes on")
    return code


def again():
    """counts in the stored state, then starts; the end of GitHub's limit is waited for in klaus_start.py"""
    login(); tools()
    rc = program("klaus_start.py", "again", PIECE, *(w for w in COMMAND if w != "looked"), fine=(0, 1), timeout=4500, tries=1)
    if rc: person(rc, b"".join(KEEP).decode("utf8", "replace"))
    if rc not in (0, 1): raise Stop("the next run could not be started")
    say("started again three times already, a person must look" if rc else "the next run is started"); return rc


if __name__ == "__main__":
    code, done = 2, ""
    try: code = done = {"run": run, "again": again}[sys.argv[1]]()
    except Stop as e:
        say(f"stopped: {e}")
        if e.final: code = done = 1
    except Exception as e:
        say(f"stopped by an error of its own: {type(e).__name__}"); note(traceback.format_exc().encode())
        if (TOOLS / "klaus_store.py").exists(): program("klaus_store.py", "store", PIECE, tries=1, timeout=200)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f: f.write(f"code={done}\n")
    sys.exit(0 if code == 5 else code)
