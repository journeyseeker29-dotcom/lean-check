#!/usr/bin/env python3
"""ci - GitHub Actions helpers: watch a run (Monitor-friendly, never silent) and off-PC Lean builds.

  ci-watch <run-id|run-url> [-R owner/repo] [--log] [--interval S] [--timeout S]
      One line per failed step (`STEP FAILED: <job> / <step>`), then exactly one terminal line
      `RUN DONE: <conclusion>`. While the Build step runs: one `PROGRESS:` line at its start and one every
      10 min - step, minutes against the pre-flight estimate, modules built against the pre-flight count
      (both from the workflow's notices; never lake's [x/y], whose y grows during the build).
      `STALL: ...` (terminal, exit 5) when the Build step has run over 1.5 x the estimate (at least 10 min):
      the caller cancels the run (`gh run cancel`) and narrows the build. ci-watch cancels nothing itself.
      --log   on a non-success conclusion, download the `build-log` artifact and print its
              error/warning lines (same summary format as a local `lk build`).
      exit 0 success | 1 run finished without success | 3 MONITOR ERROR (gh failed repeatedly)
           | 4 MONITOR ERROR (timeout; the run is NOT cancelled by ci-watch) | 5 STALL
      --interval is at least 60 s (one GitHub quota for everything of this account); an answer "rate limit exceeded" is
      waited out until the quota's reset and is no failure.
      Default repo: journeyseeker29-dotcom/lean-check. Uses only `gh --jq` (no external jq).
      OMA_RUN_OWNER=<who> ci-watch <run>   a run that an engineer or a test dispatched by hand (workflow test,
              diagnostic): ci-watch records it in .oma/ci-runs.log as <who>'s, and the autopilot Stop hook asks the
              lead about no run in that file. Start it right after the dispatch.

The remote build used by `lk build` (see lk.py) lives here too: snapshot -> push ci/lk-<name> ->
dispatch -> watch -> log -> delete branch.
LK_REMOTE_AUDIT=<file> (set by `precheck --build --remote` for its build of the changed modules): the file holds
`lk audit` argument lists, `;` between two; the runner checks them right after its build (same job and caches,
tk/leancheck/audit.py = lk's rules). The path of the downloaded audit.log is written to <file>.out. The build keeps
its own verdict: a failed audit is rc 0 for the build plus `audit: FAIL` rows; no audit.log = the audit did not run.
"""
import hashlib, math, os, re, secrets, subprocess, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))   # python -I does not add the script's folder (lazy `import lk`, `import cost`)

# Paths: each from the environment, today's Windows value when it is not set (empty counts as not set), so that nothing
# changes where they are not set. On Linux: OMA_GH=gh (the name on PATH), and the folders below under the job's folders.
GH = os.environ.get("OMA_GH") or "C:/Program Files/GitHub CLI/gh.exe"
CI_REPO = "journeyseeker29-dotcom/lean-check"
WORKFLOW = "build.yml"
OWNER = "journeyseeker29-dotcom"          # only forks of this account are ever pushed to
CI_LOG = Path(os.environ.get("OMA_CI_LOG") or "C:/Users/user/open-math-agents/.oma/ci-runs.log")
LOG_DIR = Path(os.environ.get("LK_LOG_DIR") or "C:/Users/user/.lk-logs")
POLL_S = 60                               # no loop asks GitHub faster: 5000 REST calls per hour for the whole account
WATCH_TIMEOUT_S = 3 * 3600
REMOTE_TIMEOUT_S = 75 * 60                # lk offload: cancel the run after this
QUOTA_MAX_S = 3700                        # GitHub's quota window is an hour: the longest single wait for its reset
MAX_GH_ERRORS = 5                         # consecutive gh failures before MONITOR ERROR
STALE_BRANCH_S = 6 * 3600
MAX_SNAPSHOT_FILES = 500
PROGRESS_S = 600                          # one PROGRESS line per this many seconds of the Build step
STALL_FACTOR = 1.5                        # Build step over this many times the pre-flight estimate = STALL
STALL_FLOOR_S = 600                       # ... but never before this (small builds: start-up dominates)
BUILD_STEP = "Build"
AUDIT_STEP = "Audit"                      # build.yml: runs only after a green Build step
AUDIT_ENV = "LK_REMOTE_AUDIT"             # file with the audit input of this build (precheck --build --remote)
AUDIT_INPUT_MAX = 30000                   # characters; GitHub takes 65535 for all workflow inputs together
AUDIT_ROW = re.compile(r"audit: (PASS|FAIL) (\S+) (\S+)(?: (.*))?")
AUDIT_END = re.compile(r"audit: (OK|FAILED|REFUSED)\b.*")
OWNER_ENV = "OMA_RUN_OWNER"               # set for `ci-watch` by whoever dispatched a run by hand: the run is theirs
# toolkit file (under tk/) -> its path on CI_REPO's default branch; tk-doctor FAILS when they differ
DEPLOYED = (("leancheck/build.yml", ".github/workflows/build.yml"), ("cost.py", "cost.py"),
            ("leancheck/audit.py", "audit.py"),      # the runner audit of build.yml (input `audit`): lk audit's rules
            ("leancheck/fix.yml", ".github/workflows/fix.yml"), ("leancheck/fixrun.py", "fixrun.py"),   # cloud fix worker
            ("leancheck/review.yml", ".github/workflows/review.yml"), ("leancheck/reviewrun.py", "reviewrun.py"),  # tcreview
            ("leancheck/tc-verify.yml", ".github/workflows/tc-verify.yml"))       # tcdispatch verify
JOB_LIMIT_MIN = (60, 120)                 # the workflow's job time limit: default and ceiling
QUEUE_MIN = 15                            # set-up/queue allowance: added to the job limit asked for and to lk's wait
RC_INFRA = 6                              # remote build could not give a verdict (infrastructure)
MAX_REMOTE = 3                            # open remote builds of ours (run name ci/lk-...) at once; the next one waits
SLOT_WAIT_S = 30 * 60                     # ... at most this long, then lk fails (rc 6) with the open runs named
SLOT_POLL_S = 60
SLOT_SAY_S = 300                          # the WAITING line again after this long
SLOT_LOCK_S = 15 * 60                     # a dispatch lock older than this is stale (push timeout 600 s)

# status<TAB>conclusion on line 1, then job<TAB>step<TAB>status<TAB>conclusion per step
STATE_JQ = ('([.status, (.conclusion // "")] | @tsv), '
            '(.jobs[] | . as $j | (.steps // [])[] | [$j.name, .name, .status, (.conclusion // "")] | @tsv)')


def gh(*args, timeout=120):
    """Run gh once. -> (rc, stdout, stderr). Never raises (rc 127 = gh missing, 124 = timeout)."""
    try:
        r = subprocess.run([GH, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except FileNotFoundError:
        return 127, "", f"gh not found at {GH}"
    except subprocess.TimeoutExpired:
        return 124, "", f"gh timed out after {timeout} s"


QUOTA_JQ = "[.resources.core, .resources.graphql | select(.remaining == 0) | .reset] | max // 0"


def quota_wait(err):
    """Seconds to wait when `err` is GitHub's rate-limit answer (until the reset, at least POLL_S), else None.
    Asking for the limits costs no quota."""
    if "rate limit" not in str(err).lower():
        return None
    rc, out, _ = gh("api", "rate_limit", "--jq", QUOTA_JQ)
    reset = int(out.strip()) if rc == 0 and out.strip().isdigit() else 0
    return int(min(max(reset + 10 - time.time(), POLL_S), QUOTA_MAX_S))


def git(root, *args, env=None, timeout=300, stdin=None):
    """stdin: text for git's standard input (a file list goes there, never into argv: WinError 206 at ~32k chars)."""
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=env, timeout=timeout, input=stdin)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def run_id_of(text):
    m = re.search(r"actions/runs/(\d+)", text) or re.fullmatch(r"\s*(\d+)\s*", text)
    return m.group(1) if m else None


def run_state(run, repo, early=False):
    """-> (status, conclusion, [(job, step) failed ...]) or raises RuntimeError(msg) on a gh failure.
    A run that goes on costs one request and names no failed step, unless `early` asks for the steps every time."""
    if not early:
        rc, out, err = gh("api", f"repos/{repo}/actions/runs/{run}", "--jq", ".status")
        if rc != 0 or not out.strip():
            raise RuntimeError((err.strip() or out.strip() or f"gh rc={rc}").splitlines()[-1][:300])
        if out.strip() != "completed":
            return out.strip(), "", []
    rc, out, err = gh("run", "view", str(run), "-R", repo, "--json", "status,conclusion,jobs", "--jq", STATE_JQ)
    if rc != 0:
        raise RuntimeError((err.strip() or out.strip() or f"gh rc={rc}").splitlines()[-1][:300])
    lines = [l for l in out.splitlines() if l.strip()]
    if not lines:
        raise RuntimeError("gh returned no run state")
    head = lines[0].split("\t")
    status, concl = head[0], (head[1] if len(head) > 1 else "")
    failed = []
    for l in lines[1:]:
        p = l.split("\t")
        if len(p) >= 4 and p[3] in ("failure", "timed_out"):
            failed.append((p[0], p[1]))
    return status, concl, failed


STEP_JQ = ('.jobs[] | . as $j | (.steps // [])[] | select(.status == "in_progress") '
           '| [($j.databaseId | tostring), .name, .startedAt] | @tsv')
NOTE_JQ = '.[] | select(.annotation_level == "notice") | .message'


def parse_notes(messages):
    """Workflow notices -> (to_build, est_min, built); None where a number is not (yet) known."""
    to_build = est = built = None
    for m in messages:
        if m.startswith("preflight:"):
            a, b = re.search(r"\bto_build=(\d+)", m), re.search(r"\bestimate_min=(\d+(?:\.\d+)?)", m)
            to_build, est = (int(a.group(1)) if a else to_build), (float(b.group(1)) if b else est)
        elif m.startswith("progress:"):
            a = re.search(r"\bbuilt=(\d+)", m)
            if a:
                built = max(built or 0, int(a.group(1)))
    return to_build, est, built


def run_progress(run, repo, now=None):
    """-> {step, step_s, to_build, est_min, built} for the step in progress, or None (nothing known).
    The numbers are the workflow's own notices; lake's [x/y] counter is never used (y grows)."""
    rc, out, _ = gh("run", "view", str(run), "-R", repo, "--json", "jobs", "--jq", STEP_JQ)
    rows = [l.split("\t") for l in out.splitlines() if l.count("\t") >= 2] if rc == 0 else []
    if not rows:
        return None
    job, step, started = rows[0][:3]
    try:
        import calendar
        step_s = (time.time() if now is None else now) - calendar.timegm(time.strptime(started[:19],
                                                                                      "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return None
    rc, out, _ = gh("api", f"repos/{repo}/check-runs/{job}/annotations", "--jq", NOTE_JQ)
    to_build, est, built = parse_notes(out.splitlines() if rc == 0 else [])
    return {"step": step, "step_s": max(0, step_s), "to_build": to_build, "est_min": est, "built": built}


def progress_line(p):
    """Never a percentage: step, minutes against the estimate, modules built against the pre-flight count."""
    num = lambda v, f="{}": f.format(v) if v is not None else "?"
    return (f"PROGRESS: step {p['step']}, {p['step_s'] / 60:.0f} min of est. {num(p['est_min'], '{:.0f}')} min, "
            f"built {num(p['built'])} of {num(p['to_build'])} modules (pre-flight count)")


def watch(run, repo=CI_REPO, interval=POLL_S, timeout=WATCH_TIMEOUT_S, out=print, sleep=time.sleep,
          max_errors=MAX_GH_ERRORS, progress=None, every=PROGRESS_S):
    """Poll until the run completes. Prints failed steps (once each) and one terminal line; with
    progress (a function like run_progress) also PROGRESS lines for the Build step and STALL.
    -> (code, conclusion, failed_steps); code 0 success, 1 other conclusion, 3 gh error, 4 timeout, 5 STALL."""
    seen, errors, t0 = [], 0, time.time()
    last_step, last_said, quota = None, 0.0, 0
    while True:
        try:
            status, concl, failed = run_state(run, repo, early=True)
            errors = 0
        except RuntimeError as e:
            pause = quota_wait(e)
            if pause is not None and quota + pause <= timeout:
                if not quota:
                    out(f"ci-watch: GitHub's rate limit is used up; asking again in {pause // 60} min (the run goes on)")
                quota += pause
                sleep(pause)
                continue
            errors += 1
            if errors >= max_errors:
                out(f"MONITOR ERROR: gh failed {errors} times in a row for run {run} ({repo}): {e}")
                return 3, None, seen
            sleep(interval)
            continue
        for f in failed:
            if f not in seen:
                seen.append(f)
                out(f"STEP FAILED: {f[0]} / {f[1]}")
        if status == "completed":
            out(f"RUN DONE: {concl or 'unknown'}")
            return (0 if concl == "success" else 1), concl, seen
        if time.time() - t0 > timeout:
            out(f"MONITOR ERROR: timeout after {timeout} s, run {run} is still {status}")
            return 4, None, seen
        if progress is not None:
            try:
                p = progress(run, repo)
            except Exception:  # noqa: BLE001 - progress is extra; the terminal line must still come
                p = None
            if p and p["step"] == BUILD_STEP:
                est_s = p["est_min"] * 60 if p["est_min"] is not None else None
                if est_s is not None and p["step_s"] > max(STALL_FACTOR * est_s, STALL_FLOOR_S):
                    out(f"STALL: run {run} step {p['step']} at {p['step_s'] / 60:.0f} min, over {STALL_FACTOR} x "
                        f"the pre-flight estimate of {p['est_min']:.0f} min (built {p['built'] if p['built'] is not None else '?'}"
                        f" of {p['to_build'] if p['to_build'] is not None else '?'} modules). Cancel it and narrow the "
                        f"build: gh run cancel {run} -R {repo}")
                    return 5, None, seen
                if last_step != BUILD_STEP or p["step_s"] - last_said >= every:
                    out(progress_line(p) + ("" if est_s is not None else
                                            " - no pre-flight estimate found, so no STALL check; the job time "
                                            "limit is the only stop"))
                    last_said = p["step_s"]
            if p:
                last_step = p["step"]
        sleep(interval)


def fetch_log(run, repo, dest):
    """Download the build-log artifact into dest. -> (Path to build.log or None, error text)."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    rc, out, err = gh("run", "download", str(run), "-R", repo, "-n", "build-log", "-D", str(dest), timeout=300)
    log = dest / "build.log"
    if rc != 0 or not log.exists():
        return None, (err.strip() or out.strip() or "no build.log in the artifact").splitlines()[-1][:300]
    return log, ""


def log_summary(log):
    """Error/warning lines of a build log, in lk's summary format."""
    import lk
    lines = Path(log).read_text(encoding="utf-8", errors="replace").splitlines()
    return lk.summarize(lk.visible(lines), log)


def audit_tool():
    """tk/leancheck/audit.py, the script the runner runs, as a module: its `parse` is the runner's own input check."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("leancheck_audit", Path(__file__).resolve().parent / "leancheck" / "audit.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def audit_input(path, mods):
    """The audit to send with a remote build of `mods` -> (workflow input, "") or ("", why not). An input the runner
    would refuse is not sent (the runner refuses before its build, and the build would lose its verdict)."""
    try:
        text = " ".join(Path(path).read_text(encoding="utf-8").split())
        if len(text) > AUDIT_INPUT_MAX:
            return "", f"the audit input has {len(text)} characters (limit {AUDIT_INPUT_MAX})"
        audit_tool().parse(text, mods)
    except Exception as e:  # noqa: BLE001  the file / the script is unreadable, or audit.py's Refused
        return "", f"{type(e).__name__}: {e}"
    return text, ""


def audit_rows(text):
    """The runner's audit.log -> ({(module, item): (passed, detail)}, its last verdict line or ""). A FAIL row of an
    item outranks its PASS rows. No verdict line (`audit: OK|FAILED ...`) = the audit did not finish: the caller
    counts no row as passed."""
    rows, final = {}, ""
    for line in text.splitlines():
        m = AUDIT_ROW.fullmatch(line)
        if m:
            key, old = (m.group(2), m.group(3)), rows.get((m.group(2), m.group(3)))
            if old is None or (old[0] and m.group(1) == "FAIL"):
                rows[key] = (m.group(1) == "PASS", (m.group(4) or "").strip())
        elif AUDIT_END.fullmatch(line):
            final = line
    return rows, final


def audit_report(alog, dest):
    """Lines about the runner audit of a remote build (alog: audit.log beside the downloaded build.log, or None):
    every FAIL row in full, then one line with the verdict, the row counts and the log path. The path is written to
    `dest` for the caller (precheck). No audit.log = said; nothing is written, so nothing can be read as passed."""
    try:
        text = alog.read_text(encoding="utf-8", errors="replace") if alog is not None else None
    except OSError:
        text = None
    if text is None:
        return ["lk: runner audit: no audit.log in the run's artifact - the audit did not run (not passed)"]
    rows, final = audit_rows(text)
    npass = sum(1 for ok, _ in rows.values() if ok)
    lines = ["  " + l for l in text.splitlines() if l.startswith("audit: FAIL ")]
    try:
        Path(dest).write_text(str(alog), encoding="utf-8")
        handed = ""
    except OSError as e:
        handed = f"; NOT handed to the caller ({type(e).__name__}): not passed"
    lines.append(f"lk: runner audit: {final or 'no verdict line - it did not finish (not passed)'} "
                 f"[{npass} PASS row(s), {len(rows) - npass} FAIL row(s)] log={alog}{handed}")
    return lines


def tag_run(run, repo, owner):
    """A run dispatched by hand (an engineer's workflow test, a diagnostic) belongs to `owner`, not to the lead: one
    line in CI_LOG - the autopilot Stop hook asks about no run in that file. -> the line ci-watch prints (a run that
    could not be recorded is said so: the hook will ask about it)."""
    who = re.sub(r"[^A-Za-z0-9._-]", "_", owner)[:40]
    url = f"https://github.com/{repo}/actions/runs/{run}"
    try:
        known = url in CI_LOG.read_text(encoding="utf-8", errors="replace").split()
    except OSError:
        known = False
    try:
        if not known:
            CI_LOG.parent.mkdir(parents=True, exist_ok=True)
            with open(CI_LOG, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{who}\t(run dispatched by hand)\t{url}\t{OWNER_ENV}\n")
    except OSError as e:
        return (f"ci-watch: run {run} NOT recorded as {who}'s ({type(e).__name__}): the autopilot hook will ask the "
                f"lead about it; when it ends: autopilot ack {run} \"<what it was>\"")
    return f"ci-watch: run {run} is recorded as {who}'s (ci-runs.log): the autopilot hook asks nobody about it"


def watch_main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if not a or a[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if a else 2

    def opt(name, default):
        if name in a:
            i = a.index(name)
            if i + 1 >= len(a):
                print(f"MONITOR ERROR: {name} needs a value")
                sys.exit(2)
            v = a[i + 1]
            del a[i:i + 2]
            return v
        return default

    repo = opt("-R", CI_REPO)
    try:
        interval = max(POLL_S, int(opt("--interval", POLL_S)))
        timeout = int(opt("--timeout", WATCH_TIMEOUT_S))
    except ValueError:
        print("MONITOR ERROR: --interval/--timeout need whole seconds")
        return 2
    want_log = "--log" in a
    a = [x for x in a if x != "--log"]
    run = run_id_of(a[0]) if len(a) == 1 else None
    if not run:
        print("MONITOR ERROR: usage: ci-watch <run-id|run-url> [-R owner/repo] [--log] [--interval S] [--timeout S]")
        return 2
    if "/" in a[0] and "-R" not in sys.argv:
        m = re.search(r"github\.com/([^/\s]+/[^/\s]+)/actions/runs/", a[0])
        repo = m.group(1) if m else repo
    if os.environ.get(OWNER_ENV, "").strip():
        print(tag_run(run, repo, os.environ[OWNER_ENV].strip()), flush=True)
    code, concl, _ = watch(run, repo, interval=interval, timeout=timeout,
                           out=lambda s: print(s, flush=True), progress=run_progress)
    if want_log and code == 1:
        log, err = fetch_log(run, repo, LOG_DIR / f"ci-{run}")
        if log is None:
            print(f"ci-watch: no build log ({err}); the run failed before/outside the build step")
        else:
            body = log_summary(log)
            print("\n".join(body) if body else "ci-watch: the build log has no error/warning lines")
            print(f"ci-watch: log={log}")
    return code


# ---------------------------------------------------------------- remote build (used by lk build)

def workflow_inputs(est_min, rate, i_know=False):
    """Inputs lk sends to the lean-check workflow (tk/leancheck/build.yml; tk-doctor checks that CI_REPO runs that
    file): the rate the estimate was made with, the --i-know override, and the job time limit in minutes - room for
    the STALL threshold plus set-up, never under the workflow's default, never over its ceiling."""
    limit = min(JOB_LIMIT_MIN[1], max(JOB_LIMIT_MIN[0], math.ceil(STALL_FACTOR * est_min) + QUEUE_MIN))
    return [f"rate={rate:.4g}", f"i_know={'true' if i_know else 'false'}", f"timeout={limit}"]


def deployed_state(tk=None):
    """Does CI_REPO's default branch run the toolkit's own workflow and cost.py (DEPLOYED)?
    -> ("same" | "differs" | "unknown", detail). lk sends the workflow inputs of the local copy and estimates with the
    local cost.py, so a difference must be seen. A file missing there (HTTP 404) is a difference; "unknown" (GitHub
    or the local file not readable) is never reported as "same"."""
    tk = Path(__file__).resolve().parent if tk is None else Path(tk)
    diff, unknown = [], []
    for local, remote in DEPLOYED:
        try:
            data = (tk / local).read_bytes()
        except OSError as e:
            unknown.append(f"cannot read tk/{local}: {e}")
            continue
        rc, out, err = gh("api", f"repos/{CI_REPO}/contents/{remote}", "--jq", ".sha", timeout=60)
        sha = out.strip()
        if rc != 0 and "HTTP 404" in err:
            diff.append(f"{remote} is missing")
        elif rc != 0 or not re.fullmatch(r"[0-9a-f]{40}", sha):
            why = (err.strip() or out.strip() or "no answer").splitlines()[-1][:120]
            unknown.append(f"cannot read {remote} of {CI_REPO} (gh rc={rc}): {why}")
        elif sha != hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest():   # git's blob id of the local bytes
            diff.append(f"tk/{local} != {remote}")
    if diff:
        return "differs", f"{'; '.join(diff)}: deploy to {CI_REPO} (TOOLS.md, Off-PC Lean build)"
    if unknown:
        return "unknown", "; ".join(unknown)
    return "same", f"{len(DEPLOYED)} files identical"


def fork_of(root):
    """-> ('owner/name', remote_name) of the pushable PUBLIC fork of this worktree, else (None, reason)."""
    for remote in ("fork", "origin"):
        rc, url, _ = git(root, "remote", "get-url", remote)
        m = re.search(r"github\.com[:/]([^/\s]+)/([^/\s]+?)(?:\.git)?/?$", url) if rc == 0 else None
        if not m or m.group(1) != OWNER:
            continue
        slug = f"{m.group(1)}/{m.group(2)}"
        rc, out, err = gh("repo", "view", slug, "--json", "visibility", "--jq", ".visibility")
        if rc != 0:
            return None, f"cannot read {slug} ({(err.strip() or 'gh failed').splitlines()[-1][:200]})"
        if out.strip() != "PUBLIC":
            return None, f"{slug} is {out.strip() or 'not public'}; the lean-check runner can only check out public repos"
        return slug, remote
    return None, f"no `fork`/`origin` remote owned by {OWNER}"


def snapshot(root):
    """Commit object holding the worktree's current state (tracked changes + untracked *.lean), made
    with a private index: the branch, the real index, the stash stack and the files are not touched.
    -> (sha, n_changed_files). Raises RuntimeError(msg)."""
    root = Path(root)
    rc, top, err = git(root, "rev-parse", "--show-toplevel")
    if rc != 0:
        raise RuntimeError(f"not a git worktree: {err}")
    if Path(top).resolve() != root.resolve():
        raise RuntimeError(f"Lean project {root} is not the top of its git worktree ({top})")
    rc, head, err = git(root, "rev-parse", "HEAD")
    if rc != 0:
        raise RuntimeError(f"no HEAD commit: {err}")
    if git(root, "rev-parse", "-q", "--verify", "MERGE_HEAD")[0] == 0:
        raise RuntimeError("merge in progress: commit the merge first, then rerun")
    fd, idx = tempfile.mkstemp(prefix="lk-ci-index-")
    os.close(fd)
    os.unlink(idx)
    env = dict(os.environ, GIT_INDEX_FILE=idx)
    try:
        def g(*args, stdin=None):
            rc, out, err = git(root, *args, env=env, stdin=stdin)
            if rc != 0:
                raise RuntimeError(f"git {' '.join(args[:2])} failed: {err[:300]}")
            return out
        g("read-tree", "HEAD")
        g("add", "-u")
        new = [f for f in g("ls-files", "-z", "-o", "--exclude-standard", "--", "*.lean").split("\0") if f]
        if new:
            g("add", "--pathspec-from-file=-", "--pathspec-file-nul", stdin="\0".join(new) + "\0")
        changed = [f for f in g("diff", "--cached", "--name-only", "HEAD").splitlines() if f]
        if not changed:
            return head, 0
        bad = [f for f in changed if f.startswith(".lake/") or "/.lake/" in f]
        if bad:
            raise RuntimeError(f"snapshot would contain build outputs ({bad[0]} ...)")
        if len(changed) > MAX_SNAPSHOT_FILES:
            raise RuntimeError(f"snapshot would change {len(changed)} files (> {MAX_SNAPSHOT_FILES})")
        tree = g("write-tree")
        sha = g("commit-tree", tree, "-p", head, "-m", "lk remote build snapshot (throwaway)")
        return sha, len(changed)
    finally:
        try:
            os.unlink(idx)
        except OSError:
            pass


def branch_name(root, now=None):
    wt = re.sub(r"[^A-Za-z0-9_.]", "_", Path(root).name)[:40] or "wt"
    return f"ci/lk-{wt}-{time.strftime('%Y%m%d-%H%M%S', time.localtime(now))}-{os.getpid()}-{secrets.token_hex(3)}"


BRANCH_TS = re.compile(r"refs/heads/(ci/lk-.+-(\d{8}-\d{6})-\d+-[0-9a-f]{6})$")


def stale_branches(ls_remote_text, now=None, max_age=STALE_BRANCH_S):
    now = time.time() if now is None else now
    old = []
    for line in ls_remote_text.splitlines():
        m = BRANCH_TS.search(line.strip())
        if not m:
            continue
        try:
            t = time.mktime(time.strptime(m.group(2), "%Y%m%d-%H%M%S"))
        except ValueError:
            continue
        if now - t > max_age:
            old.append(m.group(1))
    return old


def sweep(root, remote):
    """Delete ci/* branches left behind by killed lk processes (older than STALE_BRANCH_S). Best effort."""
    rc, out, _ = git(root, "ls-remote", "--heads", remote, "refs/heads/ci/lk-*", timeout=60)
    old = stale_branches(out) if rc == 0 else []
    if old:
        git(root, "push", "--quiet", remote, *[f":refs/heads/{b}" for b in old], timeout=120)
    return old


def dispatch(slug, branch, modules, extra=()):
    """Start the lean-check build. extra: more workflow inputs as `name=value`. -> run id. Raises RuntimeError."""
    before = _recent_runs()
    more = [x for e in extra for x in ("-f", e)]
    rc, out, err = gh("workflow", "run", WORKFLOW, "-R", CI_REPO, "-f", f"repo={slug}", "-f", f"ref={branch}",
                      "-f", f"modules={modules}", *more)
    if rc != 0:
        raise RuntimeError(f"dispatch failed: {(err.strip() or out.strip() or 'gh failed').splitlines()[-1][:300]}")
    run = run_id_of(out + "\n" + err)
    if run:
        return run
    for _ in range(10):  # older gh prints no URL: accept the run only if exactly one new one appeared
        time.sleep(3)
        new = _recent_runs() - before
        if len(new) == 1:
            return new.pop()
        if len(new) > 1:
            break
    raise RuntimeError("dispatched, but the new run could not be identified (several or none appeared); "
                       f"see https://github.com/{CI_REPO}/actions")


def _recent_runs():
    rc, out, _ = gh("run", "list", "-R", CI_REPO, "-w", WORKFLOW, "-L", "15", "--json", "databaseId",
                    "--jq", ".[].databaseId")
    return set(out.split()) if rc == 0 else set()


def record(line):
    try:
        CI_LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(CI_LOG, "a", encoding="utf-8") as f:
            f.write(line.rstrip("\n") + "\n")
    except OSError:
        pass


def say(text):
    print(text, flush=True)  # piped stdout is block-buffered: the run URL must appear at once


def measure(log, run):
    """Update the measured runner rate (modules/min, cost.py RATE_FILE) from a finished build log. Best effort."""
    try:
        import cost
        text = Path(log).read_text(encoding="utf-8", errors="replace")
        m = re.search(r"^build seconds: (\d+)", text, re.M)
        if m:
            cost.update_rate("runner", cost.sample_built(text), int(m.group(1)), note=f"run {run}")
    except Exception:  # noqa: BLE001
        pass


def active_runs():
    """Our open lk builds on CI_REPO (run name starts with ci/lk-, status not completed). -> [run ids];
    None = GitHub could not be read."""
    rc, out, _ = gh("run", "list", "-R", CI_REPO, "-w", WORKFLOW, "-L", "50", "--json", "databaseId,status,displayTitle",
                    "--jq", '.[] | select(.status != "completed" and (.displayTitle | startswith("ci/lk-"))) | .databaseId')
    return out.split() if rc == 0 else None


def _take_lock():
    """The dispatch lock (count -> push -> dispatch is one step, so two lk's never both see a free slot).
    -> lock path or None (held by another live lk)."""
    import ram
    f = ram.REMOTE / "dispatch.lock"
    for _ in range(2):
        try:
            ram.REMOTE.mkdir(parents=True, exist_ok=True)
            fd = os.open(str(f), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return f
        except FileExistsError:
            try:
                pid = int(f.read_text(encoding="utf-8").strip() or 0)
                stale = time.time() - f.stat().st_mtime > SLOT_LOCK_S or ram.proc_start(pid) is None
            except (OSError, ValueError):
                stale = False                     # being written right now: not stale
            if not stale:
                return None
            try:
                f.unlink()
            except OSError:
                return None
        except OSError:
            return None
    return None


def _drop_lock(f):
    if f is not None:
        try:
            Path(f).unlink()
        except OSError:
            pass


def wait_slot(out=say, sleep=time.sleep, clock=time.time):
    """At most MAX_REMOTE open remote builds of ours. -> (lock, None) when this one may dispatch (release the lock
    after the dispatch), or (None, why) after SLOT_WAIT_S. Every wait is said; GitHub unreadable = wait (never a
    guessed free slot)."""
    t0, said, said_at = clock(), None, 0.0
    while True:
        lock = _take_lock()
        runs = active_runs() if lock is not None else None
        if lock is not None and runs is not None and len(runs) < MAX_REMOTE:
            if said:
                out(f"lk: remote build slot free after {clock() - t0:.0f} s")
            return lock, None
        _drop_lock(lock)
        what = ("another lk is dispatching" if lock is None else
                "the list of open runs cannot be read from GitHub" if runs is None else
                f"{len(runs)} of {MAX_REMOTE} remote builds of ours open: " +
                " ".join(f"https://github.com/{CI_REPO}/actions/runs/{r}" for r in runs))
        waited = clock() - t0
        if waited >= SLOT_WAIT_S:
            return None, (f"no free remote build slot after {waited / 60:.0f} min ({what}); nothing was dispatched - "
                          f"retry later")
        if what != said or clock() - said_at >= SLOT_SAY_S:
            out(f"lk: WAITING for a remote build slot (at most {MAX_REMOTE} of ours at once; gives up after "
                f"{SLOT_WAIT_S // 60} min): {what}")
            said, said_at = what, clock()
        sleep(SLOT_POLL_S)


def remote_build(root, lake_args, reason, timeout=REMOTE_TIMEOUT_S, out=say, extra=()):
    """remote build (below) with a marker for the watchdog: a `solve` worker waiting for it is not silent."""
    import ram
    mark = ram.remote_mark("remote-" + " ".join(lake_args)[:60])
    try:
        return _remote_build(root, lake_args, reason, timeout=timeout, out=out, extra=extra)
    finally:
        if mark is not None:
            try:
                mark.unlink()
            except OSError:
                pass


def _remote_build(root, lake_args, reason, timeout=REMOTE_TIMEOUT_S, out=say, extra=()):
    """Build `lake build <lake_args>` of this worktree's current state on a GitHub runner.
    extra: workflow inputs from lk's pre-flight gate (rate, i_know, timeout).
    -> rc: 0 OK | 1 the Build step failed (code verdict; errors printed) | RC_INFRA no verdict."""
    t0 = time.time()
    root = Path(root)
    mods = " ".join(lake_args)
    if not re.fullmatch(r"[\w.«» -]+", mods):
        out(f"lk: FAIL rc={RC_INFRA} remote: refusing unusual module arguments: {mods!r}")
        return RC_INFRA
    for e in extra:   # a job limit over the default was asked for: wait that long, plus queue and set-up time
        m = re.fullmatch(r"timeout=(\d+)", e)
        if m:
            timeout = max(timeout, (min(int(m.group(1)), JOB_LIMIT_MIN[1]) + QUEUE_MIN) * 60)
    slug, remote = fork_of(root)
    if slug is None:
        out(f"lk: FAIL rc={RC_INFRA} remote build not possible: {remote}")
        return RC_INFRA
    audit, audit_file = "", os.environ.get(AUDIT_ENV, "").strip()
    if audit_file:
        audit, why = audit_input(audit_file, mods)
        if audit:
            extra = tuple(extra) + (f"audit={audit}",)
        else:
            out(f"lk: runner audit NOT sent ({why}): the build runs without it; the audit is not passed")
    try:
        sha, nchanged = snapshot(root)
    except (RuntimeError, subprocess.TimeoutExpired) as e:
        out(f"lk: FAIL rc={RC_INFRA} remote build not possible: {e}")
        return RC_INFRA
    sweep(root, remote)
    lock, why = wait_slot(out)
    if lock is None:
        out(f"lk: FAIL rc={RC_INFRA} remote: {why}")
        return RC_INFRA
    branch = branch_name(root)
    try:
        rc, _, err = git(root, "push", "--quiet", remote, f"{sha}:refs/heads/{branch}", timeout=600)
    except BaseException:
        _drop_lock(lock)
        raise
    if rc != 0:
        _drop_lock(lock)
        out(f"lk: FAIL rc={RC_INFRA} remote: push of {branch} to {remote} failed: {err[-300:]}")
        return RC_INFRA
    run = None
    try:
        try:
            run = dispatch(slug, branch, mods, tuple(extra)) if extra else dispatch(slug, branch, mods)
        except RuntimeError as e:
            out(f"lk: FAIL rc={RC_INFRA} remote: {e}")
            return RC_INFRA
        finally:
            _drop_lock(lock)
        url = f"https://github.com/{CI_REPO}/actions/runs/{run}"
        out(f"lk: REMOTE build ({reason}): {url}  [{slug}@{branch}, {nchanged} uncommitted file(s) included]")
        record(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{root.name}\t{mods}\t{url}\t{reason}")
        try:
            code, concl, failed = watch(run, CI_REPO, timeout=timeout, progress=run_progress,
                                        out=lambda s: out("lk: " + s) if s.startswith("STALL") else None)
        except BaseException:  # Ctrl-C / exit while waiting: do not leave the run burning minutes
            gh("run", "cancel", str(run), "-R", CI_REPO)
            out(f"lk: FAIL rc={RC_INFRA} remote: interrupted, run cancelled: {url}")
            raise
        if code in (3, 4, 5):
            gh("run", "cancel", str(run), "-R", CI_REPO)
            why = {4: "timeout", 5: "STALL (the Build step ran over 1.5 x the pre-flight estimate); narrow the build"
                   }.get(code, "gh kept failing")
            out(f"lk: FAIL rc={RC_INFRA} {time.time() - t0:.0f}s remote: {why}; run cancelled: {url}")
            return RC_INFRA
        label = re.sub(r"[^A-Za-z0-9_.-]", "_", (lake_args[-1] if lake_args else "all"))[:60]
        log, lerr = fetch_log(run, CI_REPO, LOG_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-remote-{label}-{run}")
        if log is not None:
            body = log_summary(log)
            if body:
                out("\n".join(body))
            measure(log, run)
        steps = [s for _, s in failed]
        if audit:   # its own result, beside the build's
            out("\n".join(audit_report(log.parent / "audit.log" if log is not None else None, audit_file + ".out")))
        if (code == 0 or (audit and steps == [AUDIT_STEP])) and log is not None:   # only the audit failed: the Build is green
            rc = 0
        elif "Build" in steps and log is not None:
            rc = 1
        else:
            rc = RC_INFRA
            what = f"step(s) failed: {', '.join(steps)}" if steps else f"conclusion {concl}"
            out(f"lk: remote run gave no build verdict ({what}{'; no build log: ' + lerr if log is None else ''})"
                " - infrastructure, not your code")
        out(f"lk: {'OK' if rc == 0 else 'FAIL'} rc={rc} {time.time() - t0:.0f}s remote run={url} log={log}")
        return rc
    finally:
        git(root, "push", "--quiet", remote, f":refs/heads/{branch}", timeout=120)


if __name__ == "__main__":
    sys.exit(watch_main() or 0)
