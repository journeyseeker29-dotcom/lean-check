#!/usr/bin/env python3
"""look.py - one look at a commit of a pull request inside our fork: the static checks (s0.sh) and, at the same time, a search for
statements that exist already: on main, in Mathlib and in every open pull request (near.py, open_prs.py).

It reads git objects and the text of the pull request; nothing of the commit is run. Env: PR and HEAD (of <owner>/TauCeti), SELF (the
project pull request that this commit updates, or empty), OUT (folder of the results), GH_TOKEN (read only), and what setup.sh names.
OUT: report.txt, s0.log (every check in full), body.md (the text that was checked), result.json {"exit", "static", "head", "main"}.
Exit as s0.sh: 1 = a check fails | 2 = none fails, but something could not be checked | 0 = neither. A statement close to ours is a
question, it never changes the exit code.
"""
import concurrent.futures as cf, json, os, pathlib, re, shutil, subprocess, sys, tempfile, time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))                                                       # python -I leaves it out
import near, open_prs
FORK, CLONE, MATHLIB = os.environ["GITHUB_REPOSITORY_OWNER"] + "/TauCeti", os.environ["DUPCHECK_REPO"], os.environ["BODYNAMES_MATHLIB"]
OUT, T0 = pathlib.Path(os.environ["OUT"]), time.time()


class Stop(Exception):
    """nothing can be judged"""


def run(cmd, timeout=5400, **kw):
    p = subprocess.run([str(c) for c in cmd], capture_output=True, timeout=timeout, **kw)
    return p.returncode, p.stdout.decode("utf8", "replace"), p.stderr.decode("utf8", "replace")


def git(*a):
    rc, out, err = run(["git", "-C", CLONE, "-c", "core.quotepath=off", *a])
    if rc: raise Stop(f"git {a[0]} failed: {err.strip()[-300:]}")
    return out


def request(pr, head):
    """the description, when the pull request is open at exactly this commit"""
    try: d = json.loads(open_prs.gh("api", f"repos/{FORK}/pulls/{pr}"))
    except RuntimeError as e: raise Stop(f"pull request {pr} of the fork could not be read: {e}")
    if d["state"] != "open" or d["head"]["sha"] != head: raise Stop(f"pull request {pr} of the fork is {d['state']} at {d['head']['sha']}, not open at {head}")
    return (d["body"] or "").replace("\r\n", "\n")


def static(pr, head, body):
    """-> (exit code of s0.sh, its lines). dupcheck finds the list of all open pull requests where it would keep its own"""
    try:
        L = sorted(open_prs.github_list(), key=lambda r: int(r[0])); f = pathlib.Path(tempfile.gettempdir()) / f"dupcheck-open-prs.{os.getuid()}"
        f.write_text("".join(" ".join(r) + "\n" for r in L) + f"end {len(L)}\n", "utf8")
    except RuntimeError as e: print(f"the open list for dupcheck: {e}; it asks for itself")
    rc, out, err = run(["bash", HERE / "s0.sh", head, body], env={**os.environ, "FORK_PR": pr}, cwd=CLONE)
    log = re.search(r"; log (\S+)\s*$", out)
    if log and os.path.isfile(log[1]): shutil.copy(log[1], OUT / "s0.log")
    lines = [re.sub(r"; log \S+$", "", l) for l in out.splitlines()]
    if rc not in (0, 1): lines += ["s0: " + l for l in err.strip().splitlines()[-5:]]
    return (rc if rc in (0, 1) else 2), lines + [f"(static checks: {time.time() - T0:.0f} s)"]


def search(head, own):
    """-> (True when everything was compared, lines)"""
    main = git("rev-parse", "refs/remotes/origin/main").strip(); base = git("merge-base", main, head).strip()
    names = [f for f in git("diff", "--name-only", "--no-renames", "--diff-filter=d", base, head, "--", "TauCeti/*.lean").split("\n") if f]
    there = set(git("ls-tree", "-r", "--name-only", base, "--", *names).split("\n")) if names else set()
    new, old = {f: git("show", f"{head}:{f}") for f in names}, {f: git("show", f"{base}:{f}") for f in names if f in there}
    if not names: return True, ["search: no Lean file changed"]
    with cf.ThreadPoolExecutor() as ex:
        said = ex.submit(open_prs.rows, CLONE, main)
        landed = near.rows(CLONE, main, MATHLIB); t = time.time() - T0
        try: theirs, lost = said.result()
        except Exception as e: theirs, lost = None, [f"{type(e).__name__} {e}"[:300]]
    short = lambda w: " ".join(w.split()[:2 if w.startswith("forge") else 1])                      # the number, nobody's name
    rivals = [(short(w), n, s) for w, n, s in theirs or [] if short(w) != "#" + own]
    lines = near.questions(near.Index(landed), new, old, {}, rivals)
    head_line = f"search: {len(landed)} landed statements, {len(rivals)} in open pull requests, {len(lines)} close to ours (libraries read after {t:.0f} s, all {time.time() - T0:.0f} s)"
    if theirs is None: return False, [head_line, "search: ERROR - the open pull requests could not be read, no verdict on rivals: " + lost[0], *lines]
    if lost: lines.append(f"WARN {len(lost)} open pull requests are unreadable: {', '.join(short(x) for x in lost[:8])}")
    return True, [head_line, *lines]


def main():
    pr, head, own = os.environ["PR"], os.environ["HEAD"], os.environ.get("SELF", "")
    OUT.mkdir(parents=True, exist_ok=True); report, res = [], {"exit": 2, "static": 2, "head": head}
    try:
        if not (re.fullmatch(r"[1-9]\d{0,6}", pr) and re.fullmatch(r"[0-9a-f]{40}", head) and re.fullmatch(r"([1-9]\d{0,6})?", own)):
            raise Stop("give the number of the pull request, its full 40-character head, and for an update the number of the project's pull request")
        body = OUT / "body.md"; body.write_text(request(pr, head), "utf8", newline="\n")
        git("fetch", "-q", "--no-tags", "--no-write-fetch-head", "fork", head); res["main"] = git("rev-parse", "refs/remotes/origin/main").strip()
        with cf.ThreadPoolExecutor() as ex:
            a, b = ex.submit(static, pr, head, body), ex.submit(search, head, own)
            res["static"], lines = a.result(); report += lines; print("\n".join(l[:600] for l in lines), flush=True)
            try: whole, lines = b.result()
            except Exception as e: whole, lines = False, [f"search: ERROR - {type(e).__name__}: {e}"[:500]]
            report += lines; print("\n".join(l[:600] for l in lines), flush=True)
        res["exit"] = res["static"] or (0 if whole else 2)
    except Exception as e: report.append(f"checks: ERROR - {'' if isinstance(e, Stop) else type(e).__name__ + ': '}{str(e)[:500]} (no verdict)"); print(report[-1])
    end = f"checks: exit {res['exit']}, " + ("nothing fails", "a check FAILS", "something could not be checked")[res["exit"]] + f", {time.time() - T0:.0f} s"
    print(end); (OUT / "report.txt").write_text("\n".join([*report, end]) + "\n", "utf8"); (OUT / "result.json").write_text(json.dumps(res), "utf8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        text = "\n".join(l[:600] for l in report).replace("````", "'''")
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf8") as f: f.write(f"### fork PR {pr} at {head[:10]}: {end[8:]}\n\n````text\n{text}\n````\n")
    return res["exit"]


if __name__ == "__main__": sys.exit(main())
