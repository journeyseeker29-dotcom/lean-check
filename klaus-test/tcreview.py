"""tcreview: TauCeti's own reviewer (`tauceti-review`, the engine and rubrics of the real review bots) as a DRY RUN
on one of our TauCeti pull requests. Nothing is posted: findings come here, to be fixed before a real review round.

  tcreview <PR> [--head SHA] [--rubrics a,b] [--out DIR]
  tcreview --fork <branch> [--body FILE] [--head SHA] [--rubrics a,b] [--out DIR]      BEFORE the push to the project
  tcreview <PR> | --fork <branch>  --collect <run id> [the same options]    the result of a run that was already made
  ... --rerun "<reason>"      a new run although the result of this very request is stored

  <PR>       number in TauCetiProject/TauCeti; must be open and ours (author = the lean-check owner)
  --head     the commit the PR head must be at (prefix is fine): right after a push, so that no older head is
             reviewed. Without it the head GitHub shows now is taken; the run is pinned to that commit.
  --rubrics  only these rubrics (a cheap re-check after a fix); the verdict then says PARTIAL. Their order is no matter
  --out      folder for the findings (default .oma/runs/_tcreview/pr<PR>-<head 10>, with --fork fork-pr<PR>-<head 10>)
  --fork     review a branch of OUR FORK as a pull request INSIDE the fork (base = the fork's main). The open one of
             that branch is taken; without one it is opened, titled "[pre-review, not for merge] <branch>". Nothing is
             opened or written in TauCetiProject/TauCeti. Refused (exit 2) before anything is opened: no such branch,
             another head, or a fork main without the commit where the branch left the project's main (the PR would
             show foreign changes; the line names the command that fast-forwards it, this tool never runs it).
             The engine asks the rubrics it is phasing in by project PR number (quality-pass) only of project PRs:
             the verdict names what was not judged.
  --body     with --fork: the PR description the reviewer reads (the text meant for the real PR). An open PR with
             another description is refused, with the command that updates it.

  --collect  fetch the result of this earlier review run (its artifact is kept 3 days) instead of starting a job; no job
             and no pull request is ever started by it. NO VERDICT unless the result is for the same repository, PR,
             live head and rubrics and the PR's title and description were not edited after the run began.

ONE run per request: a verdict (exit 0 or 1, never 6) is stored in .oma/runs/_tcreview/cache/ under (repository, PR
number or fork branch, head, sha256 of the description, rubrics). The same request again prints `tcreview: cached
result of run <id> (<when>)`, the same verdict lines, copies the files to <out>/review-<run id>/ and exits with the
same code; no job. The title is not part of the key: after a changed title use --rerun. The reason of a --rerun is
written to ci-runs.log and into the stored result, which the new verdict replaces.

The engine reads the PULL REQUEST AT ITS HEAD ON GITHUB, not a worktree: push first (with --fork: to the fork), then
review (real reviews arrive hours after a push, this one in minutes). It is Linux-only, so it runs as ONE job of the
lean-check workflow review.yml (tk/leancheck/review.yml + reviewrun.py) on our Claude subscription: one model call per
rubric.
  1 check     the PR is read (head, author, state); the estimate line is printed
  2 dispatch  `gh workflow run review.yml`; the run is written to <out>/tcreview.json and to ci-runs.log. A later
              call with that file present WATCHES the open run: never a second job (run it in the background).
  3 wait      one line every 10 min; GitHub's rate limit is waited out; over the job limit + queue allowance = our run is cancelled
  4 collect   artifact review-out -> <out>/review/: result.json, scoreboard.md, threads/<rubric>.md, engine.log
  5 verdict   blocking rubrics with their findings in full, the others as counts, the paths
lean-check is PUBLIC: the job log and the artifact (3 days) can be read by anyone.
Exit: 0 reviewed, every rubric green | 1 findings (a blocking rubric, or the PR fails TauCeti's diff guards)
      2 usage / refused before anything was started | 6 no verdict (dispatch, runner, engine, download): never a pass
"""
import hashlib
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))  # python -I keeps the script folder off sys.path
import ci  # noqa: E402

UP ="TauCetiProject/TauCeti"
FORK = f"{ci.OWNER}/TauCeti"  # the only repository this tool ever writes to (one pull request inside it)
FORK_TITLE = "[pre-review, not for merge]"
FORK_BODY = "Internal pre-review of this branch inside our own fork (`tcreview --fork`); not for merge."
# Paths from the environment, today's Windows value when it is not set (empty counts as not set). gh comes from ci (OMA_GH).
UP_CLONE = os.environ.get("TCREVIEW_UP_CLONE") or "C:/Users/user/tauceti"   # only named in the printed fast-forward command
PHASED = "quality-pass"       # the rubric the engine runs unasked only on PRs of UP (its admission_policy.py)
WORKFLOW = "review.yml"
WORKFLOW_NAME = "tauceti-review"
ARTIFACT = "review-out"
STATE = "tcreview.json"
RUNS = Path(os.environ.get("TCREVIEW_RUNS") or "C:/Users/user/open-math-agents/.oma/runs/_tcreview")
JOB_MIN = 45                  # review.yml's job limit
SAY_S = 600
EST = "11 rubrics, one Claude call each on the subscription; about 15-30 min"
BLOCKING = ("blocking_request", "blocking_block")
RC_FINDINGS, RC_USAGE = 1, 2


class Refused(Exception):
    """No verdict could be had: the reason is the message."""


def say(msg):
    print(f"tcreview: {msg}", flush=True)


def pr_info(pr):
    """-> (head sha, author login, state) of the PR. Raises Refused. Tests replace this function."""
    rc, out, err = ci.gh("api", f"repos/{UP}/pulls/{pr}", "--jq", "[.head.sha, .user.login, .state] | @tsv")
    p = out.strip().split("\t")
    if rc != 0 or len(p) != 3 or not re.fullmatch(r"[0-9a-f]{40}", p[0]):
        raise Refused(f"PR {pr} of {UP} could not be read ({(err.strip() or out.strip() or 'no answer').splitlines()[-1][:200]})")
    return p[0], p[1], p[2]


def _last(out, err):
    return (err.strip() or out.strip() or "no answer").splitlines()[-1][:300]


def fork_head(branch):
    """-> the commit of `branch` on the fork. Raises Refused."""
    rc, out, err = ci.gh("api", f"repos/{FORK}/git/ref/heads/{branch}", "--jq", ".object.sha")
    if rc != 0 and "404" in out + err:
        raise Refused(f"there is no branch {branch} on {FORK}: push it to the fork first")
    if rc != 0 or not re.fullmatch(r"[0-9a-f]{40}", out.strip()):
        raise Refused(f"branch {branch} of {FORK} could not be read ({_last(out, err)})")
    return out.strip()


def merge_base(repo, head):
    """-> the commit where `head` left the main of `repo`. Raises Refused."""
    rc, out, err = ci.gh("api", f"repos/{repo}/compare/main...{head}", "--jq", ".merge_base_commit.sha")
    if rc != 0 or not re.fullmatch(r"[0-9a-f]{40}", out.strip()):
        raise Refused(f"the merge base of {head} with the main of {repo} could not be read ({_last(out, err)})")
    return out.strip()


def fork_base(branch):
    """Raises Refused unless a PR of `branch` inside the fork shows the same change as one to the project would."""
    up, own = merge_base(UP, f"{ci.OWNER}:{branch}"), merge_base(FORK, branch)
    if up != own:
        raise Refused(f"the main of {FORK} is behind: it lacks {up[:12]}, where {branch} left the project's main (the "
                      f"pull request would start at {own[:12]} and show the project's own commits as ours). "
                      f"Fast-forward it, then run this again: git -C {UP_CLONE} fetch origin main && "
                      f"git -C {UP_CLONE} push https://github.com/{FORK}.git {up}:refs/heads/main")


def fork_pr(branch, head, body="", may_open=True):
    """The open pull request of `branch` inside the fork, opened if there is none. -> its number. Raises Refused.
    body: file with the description, or ""."""
    rc, out, err = ci.gh("api", f"repos/{FORK}/pulls?state=open&base=main&head={ci.OWNER}:{branch}", "--jq",
                         ".[] | [(.number | tostring), .head.sha, .user.login] | @tsv")
    rows = [l.split("\t") for l in out.splitlines() if l.strip()]
    if rc != 0 or len(rows) > 1 or any(len(r) != 3 or not r[0].isdigit() for r in rows):
        raise Refused(f"the open pull requests of {branch} inside {FORK} could not be read ({_last(out, err)})")
    if not rows and not may_open:
        raise Refused(f"there is no open pull request of {branch} inside {FORK}: nothing to collect for it")
    if not rows:
        rc, out, err = ci.gh("api", "-X", "POST", f"repos/{FORK}/pulls", "-f", f"title={FORK_TITLE} {branch}",
                             "-f", f"head={branch}", "-f", "base=main", *(("-F", f"body=@{ci_path(body)}") if body else
                             ("-f", f"body={FORK_BODY}")), "--jq", "[(.number | tostring), .head.sha, .user.login] | @tsv")
        rows = [out.strip().split("\t")]
        if rc != 0 or len(rows[0]) != 3 or not rows[0][0].isdigit():
            raise Refused(f"no pull request could be opened inside {FORK} ({_last(out, err)})")
        say(f"opened PR {rows[0][0]} inside {FORK}: https://github.com/{FORK}/pull/{rows[0][0]}"
            f"{'' if body else ' (no --body: the reviewer sees a one-line description)'}")
    elif body:
        rc, out, err = ci.gh("api", f"repos/{FORK}/pulls/{rows[0][0]}", "--jq", '.body // ""')
        if rc != 0:
            raise Refused(f"the description of PR {rows[0][0]} of {FORK} could not be read ({_last(out, err)})")
        if out.split() != Path(body).read_text(encoding="utf-8").split():       # GitHub may change line ends
            raise Refused(f"PR {rows[0][0]} of {FORK} has another description than {ci_path(body)}: update it, then run "
                          f"this again: gh pr edit {rows[0][0]} -R {FORK} --body-file {ci_path(body)}")
    pr, now, author = rows[0]
    if author.lower() != ci.OWNER.lower():
        raise Refused(f"PR {pr} of {FORK} is by {author}: only our own pull requests are reviewed")
    if now != head:
        raise Refused(f"PR {pr} of {FORK} is at {now[:12]}, its branch at {head[:12]}: try again in a minute")
    return pr


def _runs_tagged(tag):
    rc, out, _ = ci.gh("run", "list", "-R", ci.CI_REPO, "-w", WORKFLOW, "-L", "20", "--json", "databaseId,displayTitle",
                       "--jq", '.[] | [(.databaseId | tostring), .displayTitle] | @tsv')
    return [l.split("\t")[0] for l in out.splitlines() if rc == 0 and l.rstrip().endswith("| " + tag)]


def dispatch(pr, head, rubrics, tag, sleep=time.sleep, repo=UP):
    """Start ONE review job. -> run id. Raises Refused (nothing is retried: a second dispatch could be a second job)."""
    rc, out, err = ci.gh("workflow", "run", WORKFLOW, "-R", ci.CI_REPO, "-f", f"pr={pr}", "-f", f"head={head}",
                         "-f", f"rubrics={rubrics}", "-f", f"tag={tag}", *(("-f", f"repo={repo}") if repo != UP else ()))
    if rc != 0:
        raise Refused(f"dispatch failed: {(err.strip() or out.strip() or 'gh failed').splitlines()[-1][:300]}")
    run = ci.run_id_of(out + "\n" + err)
    if run:
        return run
    for _ in range(10):               # older gh prints no URL: our run is the one whose name ends with our tag
        sleep(3)
        found = _runs_tagged(tag)
        if len(found) == 1:
            return found[0]
        if len(found) > 1:
            break
    raise Refused(f"dispatched, but the new run could not be identified: see https://github.com/{ci.CI_REPO}/actions "
                  f"(cancel it there if it runs: nothing here will collect it)")


def wait(st, sleep=time.sleep, clock=time.time):
    """-> (conclusion, [(job, step) failed ...]) of the finished run. Raises Refused: gh kept failing (the run goes
    on, the state file stays) or the time is up (our run is cancelled)."""
    limit = st["at"] + (JOB_MIN + ci.QUEUE_MIN) * 60
    errors, said, told = 0, clock(), False
    while True:
        try:
            status, concl, failed = ci.run_state(st["run"], ci.CI_REPO)
            errors = 0
            if status == "completed":
                return concl, failed
        except RuntimeError as e:
            pause = ci.quota_wait(e)
            if pause is not None and clock() < limit + ci.QUOTA_MAX_S:      # not a failure: the run goes on without us
                if not told:
                    say(f"GitHub's rate limit is used up; asking again in {pause // 60} min (the run goes on)")
                told = True
                sleep(pause)
                continue
            errors += 1
            if errors >= ci.MAX_GH_ERRORS:
                raise Refused(f"MONITOR ERROR: gh failed {errors} times in a row ({e}); the run may still be going: "
                              f"{st['url']} - the same command again watches it (no second job)")
            status = "?"
        if status != "?" and clock() >= limit:             # an unreadable state cancels nothing
            ci.gh("run", "cancel", str(st["run"]), "-R", ci.CI_REPO)
            st["over"] = True
            raise Refused(f"TIMEOUT: run {st['url']} was not finished {JOB_MIN + ci.QUEUE_MIN} min after its dispatch "
                          f"(state {status}); cancelled")
        if clock() - said >= SAY_S:
            said = clock()
            say(f"run {st['run']} {status}, minute {int((said - st['at']) / 60)} of at most {JOB_MIN + ci.QUEUE_MIN} "
                f"(its own progress lines: gh run view {st['run']} -R {ci.CI_REPO} --log)")
        sleep(ci.POLL_S)


def earlier_run(run, repo, pr):
    """-> start time (epoch) of an earlier review run that saw the PR's present title and description. Raises Refused."""
    rc, out, err = ci.gh("run", "view", run, "-R", ci.CI_REPO, "--json", "workflowName,createdAt", "--jq",
                         '[.workflowName, (.createdAt | fromdate | tostring)] | @tsv')
    row = out.strip().split("\t")
    if rc != 0 or len(row) != 2 or not row[1].isdigit():
        raise Refused(f"run {run} of {ci.CI_REPO} could not be read ({_last(out, err)})")
    if row[0] != WORKFLOW_NAME:
        raise Refused(f"run {run} is a {row[0]} run, not {WORKFLOW_NAME}")
    owner, name = repo.split("/")
    rc, out, err = ci.gh("api", "graphql", "-f", f'query={{repository(owner:"{owner}",name:"{name}")'
                         f'{{pullRequest(number:{pr}){{lastEditedAt '
                         'timelineItems(itemTypes:[RENAMED_TITLE_EVENT],last:1){nodes{... on RenamedTitleEvent{createdAt}}}}}}',
                         "--jq", ".data.repository.pullRequest | [.lastEditedAt, .timelineItems.nodes[0].createdAt] "
                                 "| map(select(.) | fromdate) | max // 0")
    if rc != 0 or not out.strip().isdigit():
        raise Refused(f"when PR {pr} was last edited could not be read ({_last(out, err)})")
    if int(out) >= int(row[1]):
        raise Refused(f"the title or description of PR {pr} was edited after run {run} began: that review read another text")
    return int(row[1])


def fetch(st, dest, sleep=time.sleep):
    """The artifact into dest. -> result dict of THIS request. Raises Refused."""
    dest = Path(dest)
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    for _ in range(3):
        rc, o, err = ci.gh("run", "download", str(st["run"]), "-R", ci.CI_REPO, "-n", ARTIFACT, "-D", str(dest), timeout=300)
        pause = ci.quota_wait(err) if rc != 0 else None
        if pause is None:
            break
        say(f"GitHub's rate limit is used up; the result is fetched in {pause // 60} min")
        sleep(pause)
    f = dest / "result.json"
    if rc != 0 or not f.is_file():
        raise Refused(f"no result artifact ({(err.strip() or o.strip() or 'no result.json in it').splitlines()[-1][:200]})")
    try:
        res = json.loads(f.read_text(encoding="utf-8"))
    except ValueError:
        res = None
    if not isinstance(res, dict) or res.get("v") != 1 or not isinstance(res.get("status"), str):
        raise Refused(f"{f} is not a version 1 result")
    if str(res.get("pr")) != str(st["pr"]) or not isinstance(res.get("head"), str) or res["head"] != st["head"]:
        raise Refused(f"{f} belongs to another request (PR {res.get('pr')} at {str(res.get('head'))[:12]}, asked: "
                      f"PR {st['pr']} at {st['head'][:12]})")
    if res.get("repo", UP) != st.get("repo", UP):
        raise Refused(f"{f} belongs to another request (a PR of {str(res.get('repo'))[:80]}, asked: {st.get('repo', UP)})")
    return res


def findings(path):
    """The lines of one thread file that a person reads (no marker comments, no blank runs)."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    return [l.rstrip() for l in text.splitlines() if l.strip()]


def verdict(res, dest, rubrics=""):
    """-> (exit code, [line]) for a result that belongs to the request."""
    dest = Path(dest)
    states = res.get("states") if isinstance(res.get("states"), dict) else {}
    want = [r for r in rubrics.split(",") if r]
    seen = {k: v for k, v in states.items() if not want or k in want}
    lines = []
    if res["status"] == "diff-guard":
        v = [str(x) for x in res.get("violations") or []]
        lines += [f"  diff guard: {x}" for x in v] or ["  diff guard: (the engine named none: see engine.log)"]
        return RC_FINDINGS, lines + ["FINDINGS: not reviewed, the PR fails TauCeti's PR-level diff guards (a real review "
                                     "would be refused on the same)"]
    blocking = [k for k, v in seen.items() if v in BLOCKING]
    for k in blocking:
        lines.append(f"  {k}: {seen[k].replace('blocking_', '')}")
        body = findings(dest / "threads" / f"{k}.md")
        lines += [f"    {l}" for l in body] or [f"    (no thread file for it: see {ci_path(dest / 'scoreboard.md')})"]
    green = [k for k, v in seen.items() if v == "green"]
    other = {k: v for k, v in seen.items() if v != "green" and v not in BLOCKING}
    if green:
        lines.append(f"  green: {len(green)} rubric(s)")
    if other:      # `absent` after a block = not run (the engine stops at the first block); `error` = no verdict
        lines.append("  no verdict: " + ", ".join(f"{k} ({'engine failure' if v == 'error' else v})" for k, v in other.items()))
    missing = [r for r in want if r not in states]
    part = f" PARTIAL (only {', '.join(want)})" if want else ""
    if blocking:
        return RC_FINDINGS, lines + [f"FINDINGS{part}: {len(blocking)} blocking rubric(s): {', '.join(blocking)}"]
    if res["status"] != "reviewed" or not seen or other or missing:
        why = res["status"] if res["status"] != "reviewed" else \
            f"{len(other) + len(missing)} rubric(s) without a verdict" if seen else "the scoreboard names no rubric"
        return ci.RC_INFRA, lines + [f"NO VERDICT{part}: {why}"]
    return 0, lines + [f"OK{part}: {len(green)} rubric(s) green, none blocking"]


def ci_path(p):
    return str(p).replace("\\", "/")


# ---------------------------------------------------------------- one run per request: the stored verdicts
def canon(rubrics):
    return ",".join(sorted({r for r in rubrics.split(",") if r}))


def description(repo, pr):
    """-> sha256 of the description the reviewer reads (GitHub's text; line ends are no difference). Raises Refused."""
    rc, out, err = ci.gh("api", f"repos/{repo}/pulls/{pr}", "--jq", '.body // ""')
    if rc != 0:
        raise Refused(f"the description of PR {pr} of {repo} could not be read ({_last(out, err)})")
    return hashlib.sha256("\n".join(l.rstrip() for l in out.splitlines()).strip().encode("utf-8")).hexdigest()


def cache_folder(key):
    return RUNS / "cache" / hashlib.sha256(json.dumps(key, sort_keys=True).encode("utf-8")).hexdigest()[:20]


def cached(key):
    """-> the stored record of exactly this request, or None. One that cannot be read is said and counts as none."""
    d = cache_folder(key)
    if not d.exists():
        return None
    try:
        rec = json.loads((d / "record.json").read_text(encoding="utf-8"))
        if rec["key"] == key and rec["code"] in (0, RC_FINDINGS) and rec["lines"] and str(rec["run"]).isdigit() and \
                rec["when"] and (d / "review" / "result.json").is_file():
            return rec
    except (OSError, ValueError, KeyError, TypeError):
        pass
    say(f"NOTE the stored result {ci_path(d)} is not usable: ignored")
    return None


def store(key, st, dest, code, lines):
    """Keep a verdict with a copy of its files. A failure is said, the verdict itself stands."""
    d = cache_folder(key)
    tmp = d.with_name(f"{d.name}.{os.getpid()}.tmp")
    try:
        shutil.copytree(dest, tmp / "review")
        (tmp / "record.json").write_text(json.dumps(dict(
            v=1, key=key, run=st["run"], when=time.strftime("%Y-%m-%d %H:%M", time.localtime(st["at"])), code=code,
            lines=lines, rerun=st.get("rerun", "")), indent=1), encoding="utf-8")
        if d.exists():
            shutil.rmtree(d)
        os.replace(tmp, d)
    except OSError as e:
        shutil.rmtree(tmp, ignore_errors=True)
        say(f"NOTE the result could not be stored ({type(e).__name__}): the same request would start a new run")


def show(lines, dest):
    for l in lines[:-1]:
        print(l, flush=True)
    say(f"files: {ci_path(dest)} (scoreboard.md, threads/, engine.log)")
    print(lines[-1], flush=True)


def main(argv=None, sleep=time.sleep, clock=time.time):
    a = list(sys.argv[1:] if argv is None else argv)
    opt = {"--head": "", "--rubrics": "", "--out": "", "--fork": "", "--body": "", "--collect": "", "--rerun": None}
    pos = []
    while a:
        x = a.pop(0)
        if x in opt and a:
            opt[x] = a.pop(0)
        elif x.startswith("-"):
            print(__doc__)
            return RC_USAGE
        else:
            pos.append(x)
    pr, head, rubrics = (pos[0] if len(pos) == 1 else ""), opt["--head"].lower(), opt["--rubrics"]
    fork, body, earlier = opt["--fork"], opt["--body"], opt["--collect"]
    rerun = opt["--rerun"] and " ".join(opt["--rerun"].split())
    if fork:
        # what GitHub takes as a branch name and what is safe in an API path; main is the base, never a head
        ok = not pos and fork != "main" and ".." not in fork and \
            re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._-]*(/[A-Za-z0-9_][A-Za-z0-9._-]*)*", fork)
    else:
        ok = re.fullmatch(r"[0-9]{1,9}", pr) and not body
    if not ok or not re.fullmatch(r"([0-9a-f]{7,40})?", head) or \
            not re.fullmatch(r"([a-z][a-z-]*(,[a-z][a-z-]*)*)?", rubrics) or not re.fullmatch(r"[0-9]{0,15}", earlier) or \
            rerun is not None and (earlier or not rerun or rerun.startswith("--")):
        say("REFUSED: usage: tcreview <PR number> | --fork <branch> [--body FILE]   [--head <commit, 7-40 hex>] "
            "[--rubrics a,b] [--out DIR] [--collect <run id> | --rerun \"<reason>\"]")
        return RC_USAGE
    rubrics = canon(rubrics)
    repo = FORK if fork else UP
    try:
        if fork:
            try:
                if body and not Path(body).read_text(encoding="utf-8").strip():
                    raise Refused(f"--body {body} is empty")
            except (OSError, ValueError) as e:
                raise Refused(f"--body {body} could not be read ({e})")
            now, author, state = fork_head(fork), ci.OWNER, "open"
            if head and not now.startswith(head):
                raise Refused(f"branch {fork} of {FORK} is at {now[:12]}, not {head[:12]} (push it to the fork first)")
            fork_base(fork)
            pr = fork_pr(fork, now, body, may_open=not earlier)
        else:
            now, author, state = pr_info(pr)
    except Refused as e:
        say(f"REFUSED: {e}")
        return RC_USAGE
    if author.lower() != ci.OWNER.lower() or state != "open":
        say(f"REFUSED: PR {pr} is {state}, by {author}: only our own open pull requests are reviewed")
        return RC_USAGE
    if head and not now.startswith(head):
        say(f"REFUSED: the head of PR {pr} on GitHub is {now[:12]}, not {head[:12]}: the reviewer reads the PR on GitHub, "
            f"not the worktree (push first; right after a push, try again in a minute)")
        return RC_USAGE
    name = f"FORK pre-review, PR {pr} of {FORK}" if fork else f"PR {pr}"
    out = Path(opt["--out"]) if opt["--out"] else RUNS / f"{'fork-' if fork else ''}pr{pr}-{now[:10]}"
    out.mkdir(parents=True, exist_ok=True)
    sf = out / STATE
    st = None
    dest = out / (f"review-{earlier}" if earlier else "review")
    if earlier:
        sf = out / f"collect-{earlier}.json"         # never written: an open run of this request keeps its own record
        try:
            st = {"v": 1, "repo": repo, "pr": pr, "head": now, "rubrics": rubrics, "run": earlier, "at": earlier_run(earlier, repo, pr),
                  "url": f"https://github.com/{ci.CI_REPO}/actions/runs/{earlier}"}
        except Refused as e:
            say(f"NO VERDICT: {e}")
            return ci.RC_INFRA
        say(f"{name} at {now[:12]}: collecting {st['url']} (no new job)")
    elif sf.is_file():
        try:
            st = json.loads(sf.read_text(encoding="utf-8"))
        except ValueError:
            st = None
        if not isinstance(st, dict) or (st.get("repo", UP), str(st.get("pr")), st.get("head"), canon(str(st.get("rubrics") or ""))) != \
                (repo, pr, now, rubrics) or \
                not str(st.get("run", "")).isdigit() or not isinstance(st.get("at"), (int, float)):
            say(f"REFUSED: {ci_path(sf)} is the record of another request (or unreadable): look at it, delete it, run again")
            return RC_USAGE
        say(f"{name} at {now[:12]}: watching the open run {st['url']} (no second job)")
    key_of = lambda text: dict(repo=repo, pr=fork or pr, head=now, description=text, rubrics=rubrics or "all")
    if st is None:
        try:
            text = description(repo, pr)
        except Refused as e:
            say(f"REFUSED: {e}")
            return RC_USAGE
        hit = None if rerun else cached(key_of(text))
        if hit:
            dest = out / f"review-{hit['run']}"
            try:
                shutil.copytree(cache_folder(key_of(text)) / "review", dest, dirs_exist_ok=True)
            except OSError:                          # the stored files themselves will do
                dest = cache_folder(key_of(text)) / "review"
            say(f"cached result of run {hit['run']} ({hit['when']})")
            show(hit["lines"], dest)
            return hit["code"]
    try:
        if st is None:
            say(f"{name} at {now[:12]}: {'rubrics ' + rubrics if rubrics else EST}; GitHub runner, job limit {JOB_MIN} min, "
                f"cancelled after {JOB_MIN + ci.QUEUE_MIN}; dry run, nothing is posted")
            tag = f"tcr-{'fork-' if fork else ''}{pr}-{now[:10]}-{time.strftime('%H%M%S')}-{os.getpid()}"
            run = dispatch(pr, now, rubrics, tag, sleep, repo)
            st = {"v": 1, "repo": repo, "pr": pr, "head": now, "rubrics": rubrics, "run": run, "at": clock(), "tag": tag,
                  "description": text, "rerun": rerun or "",
                  "url": f"https://github.com/{ci.CI_REPO}/actions/runs/{run}"}
            sf.write_text(json.dumps(st, indent=1), encoding="utf-8")
            ci.record(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{'fork-' if fork else ''}pr{pr}\ttauceti-review {now[:10]}\t{st['url']}\ttcreview"
                      + (f" --rerun: {rerun}" if rerun else ""))
            say(f"dispatched {st['url']}")
        concl, failed = wait(st, sleep, clock)
        try:
            res = fetch(st, dest, sleep)
            if earlier and canon(str(res.get("rubrics") or "")) != rubrics:
                raise Refused(f"run {earlier} belongs to another request (rubrics {str(res.get('rubrics'))[:80] or 'all'}, asked: {rubrics or 'all'})")
        except Refused as e:               # no result: say how the run ended, it is the only clue the caller gets
            steps = ", ".join(f"{j} / {s}" for j, s in failed)
            raise Refused(f"{e}; the run ended {concl or '?'}{', failed step: ' + steps if steps else ''} "
                          f"(its error lines: gh run view {st['run']} -R {ci.CI_REPO} --log-failed)")
    except Refused as e:
        if st is not None and not str(e).startswith("MONITOR ERROR"):
            sf.unlink(missing_ok=True)          # the run is over (or cancelled): the next call starts a new one
        say(f"NO VERDICT: {e}")
        return ci.RC_INFRA
    sf.unlink(missing_ok=True)
    code, lines = verdict(res, dest, rubrics)
    shown = []
    if fork:
        shown.append(f"tcreview: FORK pre-review of branch {fork} (a pull request inside {FORK}): no review of a project PR")
        if not rubrics and PHASED not in (res.get("states") or {}):
            shown.append(f"tcreview: NOT JUDGED: {PHASED}, and the roadmap-report clause of correctness (the engine asks both "
                         f"only of project PRs). For {PHASED}: tcreview --fork {fork} --rubrics {PHASED} --out <another folder>")
    shown.append(f"tcreview: PR {pr} at {now[:12]}: {res.get('overall') or res['status']} (run {st['run']} {concl or '?'}, "
                 f"{int(res.get('seconds') or 0) // 60} min of review, engine {str(res.get('engine'))[:10]})")
    shown += lines[:-1] + [f"tcreview: {lines[-1]}"]
    if code in (0, RC_FINDINGS):
        try:                    # `earlier_run` has checked that a collected run read the present text
            text = description(repo, pr)
            if earlier or st.get("description") == text:
                store(key_of(text), st, dest, code, shown)
            else:
                say("NOTE the description is not (known to be) the one this run read: the result is not stored")
        except Refused as e:
            say(f"NOTE the result is not stored: {e}")
    show(shown, dest)
    return code


if __name__ == "__main__":
    sys.exit(main())
