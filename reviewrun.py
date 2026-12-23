"""reviewrun: run TauCeti's own reviewer (`tauceti-review`, TauCetiProject/TauCetiReview) ONCE on a GitHub runner,
read-only, and pack its findings. Runner side of `tcreview` (workflow tk/leancheck/review.yml; the client is
tk/tcreview.py). Python 3 standard library only; deployed to the lean-check repo as reviewrun.py.

  python3 reviewrun.py --pr N --owner LOGIN --out <dir> --work <dir> --deadline <epoch seconds>
                       [--repo TauCetiProject/TauCeti | <owner>/TauCeti] [--head SHA] [--rubrics a,b]

--repo is where the pull request is: the project (default), or the owner's own fork of it, for a branch that is
reviewed before it is pushed to the project (`tcreview --fork`). Any other repository is refused.
The engine reviews the pull request AT ITS HEAD ON GITHUB (never a local tree). It is run as a dry run:
  never   --post (comments on the PR), --shadow / --sync-only (push to TauCetiData), --recover-only
  always  --no-archive (no TauCetiData record) and --no-coordinate (no claim pushed)
command() builds the command line and refuses any other shape. The job's GitHub token is read-only for another
account's repository in any case.
The reviewer is Claude Code on the subscription token of the secret CLAUDE_CODE_OAUTH_TOKEN. The engine gives its
reviewer a clean environment and reads the credential from <CLAUDE_CONFIG_DIR>/.credentials.json only, so the
token is written there (0600, private folder, removed at the end) and taken out of the environment.
Only pull requests whose author is --owner are reviewed: the reviewer reads the PR's text, and its output becomes
a public artifact.
Writes into --out: result.json (always), scoreboard.md, threads/<rubric>.md (blocking rubrics only), engine.log
(the engine's own output: secret-shaped values masked). A file that contains the token is not handed out (the
whole output is withheld, exit 3). The reviewer transcripts (--work) are never uploaded.
`status` in result.json: reviewed | diff-guard (not reviewed: the PR fails TauCeti's PR-level diff guards; they are
listed) | rubric-errors | head-changed | provider-down | reviewer-crashed | timeout | failed: ... | refused: ... |
withheld: ...
Exit: 0 reviewed or diff-guard | 1 no full review | 2 refused | 3 withheld.
"""
import argparse
import base64
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

REPO = "TauCetiProject/TauCeti"          # the default of --repo; allowed_repos() is the whole choice
ENGINE_REPO = "https://github.com/TauCetiProject/TauCetiReview"
ENGINE = ("uvx", "--from", f"git+{ENGINE_REPO}", "tauceti-review")
TOKEN_ENV = "CLAUDE_CODE_OAUTH_TOKEN"
WRITES = ("--post", "--shadow", "--sync-only", "--recover-only", "--recover-work", "--data-dir", "--submitted-by")
DRY = ("--no-archive", "--no-coordinate")
PROGRESS_S = 120
POLL_S = 5
EXITS = {3: "provider-down", 4: "reviewer-crashed", 82: "head-changed"}
META_RE = re.compile(r"<!--tauceti-meta:v1 (.*?)-->", re.S)
DONE_RE = re.compile(r"^\[[a-z][a-z-]*\] [a-z]+/\S+ rc=", re.M)
GUARD_RE = re.compile(r"not reviewed, fails the PR-level diff guards: (.*)")
MASKS = (
    (re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]"), ""),
    (re.compile(r"(?i)\b(bearer|basic)\s+[^\s\"']+"), r"\1 <hidden>"),
    (re.compile(r"(?:sk-ant-|gh[pousr]_|github_pat_|eyJ)[\w\-.]{6,}"), "<hidden>"),
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "<address>"),
)


def say(msg):
    print(f"review: {msg}", flush=True)


def allowed_repos(owner):
    """The two repositories whose pull requests are reviewed: the project and the owner's own fork of it."""
    return REPO, f"{owner}/TauCeti"


def command(pr, work, head="", rubrics="", engine=None, repo=REPO):
    """The one engine command line. Raises ValueError unless it is a dry run of one PR."""
    cmd = [*(engine or ENGINE), str(pr), "--repo", repo, "--reviewer", "claude", "--auth", "subscription",
           "--require-claude-config-file", "--mode", "manual", "--fresh", *DRY, "--workdir", str(work)]
    if head:
        cmd += ["--expect-head", head]
    if rubrics:
        cmd += ["--rubrics", rubrics]
    return checked(cmd)


def checked(cmd):
    """cmd itself, or ValueError: a flag that writes to GitHub is in it, or a dry-run flag is missing."""
    bad = [a for a in cmd if a.split("=")[0] in WRITES]
    if bad:
        raise ValueError(f"the engine command holds a flag that writes to GitHub: {' '.join(bad)}")
    missing = [f for f in DRY if f not in cmd]
    if missing:
        raise ValueError(f"the engine command lacks {' '.join(missing)} (the dry run would push records)")
    return cmd


def pr_author(pr, repo):
    """Login of the author of PR `pr` of `repo`, or "" (not readable). Tests replace this function."""
    try:
        r = subprocess.run(["gh", "api", f"repos/{repo}/pulls/{pr}", "--jq", ".user.login"], capture_output=True,
                           text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def engine_sha():
    """Commit of the engine's main branch now (what uvx installs), or "unknown". Tests replace this function."""
    try:
        r = subprocess.run(["git", "ls-remote", ENGINE_REPO, "HEAD"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    m = re.match(r"[0-9a-f]{40}", r.stdout)
    return m.group() if r.returncode == 0 and m else "unknown"


def write_credential(priv, token):
    """The token as the credential file the engine reads. -> its folder (the value of CLAUDE_CONFIG_DIR)."""
    d = Path(priv) / "claude"
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(priv, 0o700)
    os.chmod(d, 0o700)
    f = d / ".credentials.json"
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as h:
        json.dump({"claudeAiOauth": {"accessToken": token, "scopes": ["user:inference"]}}, h)
    return d


def engine_run(cmd, env, log, deadline, clock=time.time, sleep=time.sleep):
    """Run the engine with its output in `log`. -> (exit code or None = stopped at the deadline, seconds).
    Tests replace this function."""
    t0 = clock()
    with open(log, "wb") as h:
        try:
            p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=h, stderr=subprocess.STDOUT, env=env,
                                 start_new_session=True)
        except OSError as e:
            h.write(f"reviewrun: the engine could not be started: {e}\n".encode())
            return 127, 0
        said = t0
        while p.poll() is None:
            if clock() >= deadline:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except (OSError, AttributeError):      # AttributeError: no process groups (Windows, the tests)
                    p.kill()
                p.wait()
                return None, int(clock() - t0)
            if clock() - said >= PROGRESS_S:
                said = clock()
                say(f"minute {int((said - t0) / 60)}: {rubrics_done(log)} rubric(s) finished, "
                    f"{int((deadline - said) / 60)} min to the deadline")
            sleep(POLL_S)
    return p.returncode, int(clock() - t0)


def rubrics_done(log):
    try:
        return len(DONE_RE.findall(Path(log).read_text(encoding="utf-8", errors="replace")))
    except OSError:
        return 0


def masked(text, token):
    if token:
        text = text.replace(token, f"<{TOKEN_ENV}>")
    for rx, to in MASKS:
        text = rx.sub(to, text)
    return text


def board(text):
    """(overall, states) of a scoreboard, or (None, None): no readable meta line."""
    found = META_RE.findall(text)
    try:
        meta = json.loads(found[-1]) if found else None
    except ValueError:
        meta = None
    if not isinstance(meta, dict) or not isinstance(meta.get("states"), dict) or not meta["states"]:
        return None, None
    m = re.search(r"^## AI review\s+\S+\s+(.+)$", text, re.M)
    return (m.group(1).strip() if m else ""), {str(k): str(v) for k, v in meta["states"].items()}


def leaks(out, token):
    """Names of the files of `out` that hold the token (its literal value or its base64 form)."""
    if not token:
        return []
    t = token.encode("utf-8")
    forms = (t, base64.b64encode(t), base64.urlsafe_b64encode(t))
    return sorted(str(f.relative_to(out)) for f in Path(out).rglob("*")
                  if f.is_file() and any(x in f.read_bytes() for x in forms))


def run(pr, owner, out, work, deadline, head="", rubrics="", env=None, clock=time.time, sleep=time.sleep,
        repo=REPO):
    """The whole job. -> exit code. result.json is written in every case."""
    env = os.environ if env is None else env
    out, work = Path(out), Path(work)
    out.mkdir(parents=True, exist_ok=True)
    res = {"v": 1, "repo": repo, "pr": int(pr), "head": head, "rubrics": rubrics, "status": "", "exit": None,
           "seconds": 0, "engine": "unknown", "overall": "", "states": {}, "violations": []}
    token = (env.pop(TOKEN_ENV, "") or "").strip()      # the engine and everything it starts never see the variable

    def finish(code):
        (out / "result.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
        say(f"status: {res['status']}; engine exit {res['exit']}; {res['seconds']} s; engine {res['engine'][:12]}")
        if res["states"]:
            say(f"scoreboard: {res['overall'] or '?'}; " + ", ".join(f"{k} {v}" for k, v in res["states"].items()))
        for v in res["violations"]:
            say(f"diff guard: {v}")
        return code

    if not token:
        res["status"] = f"refused: the secret {TOKEN_ENV} is not set for this step (repository secret missing or empty)"
        return finish(2)
    if repo not in allowed_repos(owner):
        res["status"] = f"refused: --repo {repo[:80]!r}: only {' and '.join(allowed_repos(owner))} are reviewed here"
        return finish(2)
    author = pr_author(pr, repo)
    if not author or author.lower() != owner.lower():
        res["status"] = (f"refused: PR {pr} of {repo} is by {author or '(author not readable)'}, not by {owner}: "
                         f"only our own pull requests are reviewed here")
        return finish(2)
    if clock() >= deadline:
        res["status"] = "refused: the deadline had passed before the review could start"
        return finish(2)
    priv = work.parent / (work.name + "-private")
    home = Path(env.get("HOME") or Path.home()) / ".tauceti-rev"
    log = priv / "engine.log"
    try:
        cmd = command(pr, work, head, rubrics, repo=repo)
        conf = write_credential(priv, token)
        run_env = {k: v for k, v in env.items() if k != TOKEN_ENV}
        run_env.update(CLAUDE_CONFIG_DIR=str(conf), TAUCETI_REVIEW_RESULT_FILE=str(priv / "engine-result.json"))
        res["engine"] = engine_sha()
        say(f"engine starts: PR {pr} of {repo}{' at ' + head[:12] if head else ''}, rubrics {rubrics or 'all'}, "
            f"{int((deadline - clock()) / 60)} min to the deadline; dry run ({' '.join(DRY)}, nothing is posted)")
        code, res["seconds"] = engine_run(cmd, run_env, log, deadline, clock, sleep)
    except (ValueError, OSError) as e:
        res["status"] = f"refused: {e}"
        shutil.rmtree(priv, ignore_errors=True)
        return finish(2)
    finally:
        shutil.rmtree(priv / "claude", ignore_errors=True)
        shutil.rmtree(home, ignore_errors=True)        # the engine's copy of the credential (reviewer homes)
    res["exit"] = code
    text = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
    (out / "engine.log").write_text(masked(text, token), encoding="utf-8")
    sb = work / "scoreboard.md"
    if sb.is_file():
        shutil.copyfile(sb, out / "scoreboard.md")
        res["overall"], res["states"] = board(sb.read_text(encoding="utf-8", errors="replace"))
        res["overall"], res["states"] = res["overall"] or "", res["states"] or {}
        for t in sorted((work / "threads").glob("*.md")) if (work / "threads").is_dir() else []:
            (out / "threads").mkdir(exist_ok=True)
            shutil.copyfile(t, out / "threads" / t.name)
    try:
        own = json.loads((priv / "engine-result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        own = {}
    shutil.rmtree(priv, ignore_errors=True)
    if isinstance(own, dict) and isinstance(own.get("head_sha"), str) and own["head_sha"]:
        res["head"] = own["head_sha"]
    guard = GUARD_RE.search(text)
    if code is None:
        res["status"] = "timeout"
    elif code == 0 and res["states"]:
        res["status"] = "reviewed"
    elif code == 0 and ((isinstance(own, dict) and own.get("outcome") == "diff-guard") or guard):
        res["status"] = "diff-guard"
        v = own.get("violations") if isinstance(own, dict) else None
        res["violations"] = [str(x) for x in v] if isinstance(v, list) and v else [guard.group(1).strip()] if guard else []
    elif code == 0:
        res["status"] = "failed: the engine ended cleanly without a readable scoreboard"
    elif code == 1 and res["states"]:
        res["status"] = "rubric-errors"
    else:
        res["status"] = EXITS.get(code) or f"failed: the engine ended with exit {code} (engine.log)"
    bad = leaks(out, token)
    if bad:
        for g in list(out.iterdir()):
            shutil.rmtree(g, ignore_errors=True) if g.is_dir() else g.unlink()
        res.update(status=f"withheld: the OAuth token was found in the review output ({len(bad)} file(s)); nothing is "
                          f"handed out. Revoke the token and set a new one", overall="", states={}, violations=[])
        return finish(3)
    return finish(0 if res["status"] in ("reviewed", "diff-guard") else 1)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="reviewrun")
    ap.add_argument("--pr", required=True)
    ap.add_argument("--owner", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--deadline", required=True, type=int)
    ap.add_argument("--repo", default=REPO)
    ap.add_argument("--head", default="")
    ap.add_argument("--rubrics", default="")
    a = ap.parse_args(argv)
    if not re.fullmatch(r"[0-9]{1,9}", a.pr) or not re.fullmatch(r"([0-9a-f]{7,40})?", a.head) or \
            not re.fullmatch(r"([a-z][a-z-]*(,[a-z][a-z-]*)*)?", a.rubrics):
        say("REFUSED: malformed --pr, --head or --rubrics")
        return 2
    return run(a.pr, a.owner, a.out, a.work, a.deadline, a.head, a.rubrics, repo=a.repo)


if __name__ == "__main__":
    sys.exit(main())
