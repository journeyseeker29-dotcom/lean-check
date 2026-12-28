#!/usr/bin/env python3
"""repair-page.py: ONE compact page for one repair, written by a program before the AI starts.

usage: python3 -I repair-page.py --pr N --repo <git directory that holds the head commit> --out <file>
       (tests only: --data <saved public data, JSON> [--before <UTC time>] makes the page from saved data, without the network)

The page holds, for a pull request on the project's own server and its head commit:
  1. the open findings of the newest review of each red rubric, word for word, without markers, footers and the
     standing "reply in this thread" sentence;
  2. for each file and line that a finding names, and each declaration of such a file that it names: the declaration at that commit;
  3. where the declarations concerned are used (git grep at that commit: files and line numbers only).
Nothing else. At most about 12,000 tokens: the places of use are shortened first, then the declarations, and the page
says so. The findings are never shortened; if they alone are too long there is no page.

It reads public data only (the server's API, without a login) and a git directory, read-only. It writes exactly one
file, --out. The text of reviews is DATA: nothing in it is run, and file names from it are used only after a strict
pattern check and a look-up in the commit. Any failure: one line on stdout, no file, exit code 1. Standard library only.
On success one line: "repair-page: ok pr=.. head=.. rubrics=.. findings=.. declarations=.. names=.. tokens=..".
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

API = "https://git.taucetiproject.org/api/v1/repos/TauCetiProject/TauCeti"
CAP = 12000          # tokens, estimated
DEADLINE = 50        # seconds for everything; the caller stops the program at 60
T0 = time.time()

META = re.compile(r"<!--tauceti-meta:v1 (\{.*?\})-->", re.S)
RUBRIC = re.compile(r"<!--tauceti-rubric:([a-z0-9-]{1,40})-->")
HEADLINE = re.compile(r"^### \S+ ([a-z0-9-]{1,40}) — ([a-z_]+)", re.M)
CITE = re.compile(r"(?<![\w/.-])([A-Za-z0-9_][A-Za-z0-9_/.-]{0,300}\.lean):(\d{1,6})")
PATH = re.compile(r"(?<![\w/.-])([A-Za-z0-9_][A-Za-z0-9_/.-]{0,300}\.lean)(?![\w/-])")
LINES = re.compile(r"\blines? (\d{1,6})(?:\s*(?:-|–|to|and)\s*(\d{1,6}))?")
NAMED = re.compile(r"`([A-Za-z_\u00aa-\uffff][A-Za-z0-9_'!?.\u00aa-\uffff]{3,120})`")
SHA = re.compile(r"[0-9a-f]{40}")
MODS = r"(?:(?:private|protected|public|noncomputable|nonrec|unsafe|partial|scoped|local)\s+)*"
DECL = re.compile(r"^(?:@\[[^\]]*\]\s*)*" + MODS + r"(theorem|lemma|def|abbrev|instance|structure|class|inductive|opaque|axiom|example|alias)\b\s*([^\s:({\[⦃]*)")
EDGE = re.compile(r"^(namespace|section|end|open|variable|universe|import|public import|set_option|attribute|export|mutual|macro|syntax|notation|"
                  r"elab|initialize|suppress_compilation|/-!|#)")
IDENT = r"A-Za-z0-9_'!?\u00aa-\uffff"


class Fail(Exception):
    pass


def left():
    return DEADLINE - (time.time() - T0)


def get(path):
    """One anonymous GET of the server's API (public data)."""
    if left() < 3:
        raise Fail("out of time")
    req = urllib.request.Request(API + path, headers={"User-Agent": "tc-worker-repair-page", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=min(15, left())) as a:
            return json.load(a)
    except Exception as e:
        raise Fail(f"the server's API did not answer ({type(e).__name__})") from None


def git(repo, *args, limit=20):
    """A read-only git command on `repo`; never asks for a login, never downloads, takes no lock."""
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "SYSTEMROOT", "TEMP", "TMP")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", LC_ALL="C")
    try:
        r = subprocess.run(["git", "--git-dir", repo, "--no-pager", *args], capture_output=True, env=env,
                           timeout=max(1, min(limit, left())), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Fail(f"git did not finish ({type(e).__name__})") from None
    return r.returncode, r.stdout.decode("utf-8", "replace")


def meta(body):
    m = META.search(body or "")
    try:
        d = json.loads(m[1]) if m else {}
    except ValueError:
        d = {}
    return d if isinstance(d, dict) else {}


def tokens(text):
    """A cautious estimate: 3.5 plain characters or one other character (Lean's symbols) per token."""
    plain = sum(1 for c in text if ord(c) < 128)
    return int(plain / 3.5 + (len(text) - plain))


def clean(body):
    """A finding thread's text without the parts that say nothing. The rest stays word for word."""
    b = re.sub(r"<!--.*?-->\n?", "", body, flags=re.S)                     # markers and the machine-readable footer
    b = re.sub(r"<sub>.*?</sub>\n?", "", b, flags=re.S)                    # model, time and token line
    b = re.sub(r"^Reply in this thread to contest a finding;.*$\n?", "", b, flags=re.M)
    b = re.sub(r"^### .*$\n?", "", b, count=1, flags=re.M)                 # the headline is given by the page's own heading
    b = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", b)
    return re.sub(r"\n{3,}", "\n\n", b).strip()


def threads(reviews, before=None):
    """(the root comments of finding threads, number of replies by root id) from the reviews with their comments."""
    roots, replies = [], {}
    for r in reviews:
        for c in r.get("comments") or []:
            body = c.get("body") or ""
            if before and c.get("created_at", "") >= before:
                continue
            m = re.search(r"<!--tauceti-source-reply:root:(\d+)-->", body)
            if m:
                replies[int(m[1])] = replies.get(int(m[1]), 0) + 1
                continue
            rub, head = RUBRIC.search(body), HEADLINE.search(body)
            if rub and head and head[1] == rub[1]:
                who = str((c.get("user") or {}).get("login") or "")
                roots.append(dict(id=c.get("id"), rubric=rub[1], verdict=head[2], created=c.get("created_at", ""),
                                  head=meta(body).get("head_sha"), body=body, by=who if re.fullmatch(r"[A-Za-z0-9._-]{1,40}", who) else "?"))
    return roots, replies


def live(pr):
    """The public data of an open pull request: (head commit, {rubric: state}, reviews with comments)."""
    p = get(f"/pulls/{pr}")
    head = (p.get("head") or {}).get("sha") or ""
    if p.get("state") != "open" or p.get("merged") or not SHA.fullmatch(head):
        raise Fail("the pull request is not open")
    board = [meta(c.get("body")) for c in get(f"/issues/{pr}/comments?limit=50") if "<!--tauceti-scoreboard-->" in (c.get("body") or "")]
    board = [b for b in board if b.get("kind") == "scoreboard"]
    if not board or board[-1].get("head_sha") != head or not isinstance(board[-1].get("states"), dict):
        raise Fail("no review of the head commit yet")
    reviews, page = [], 1
    while page <= 6:
        part = get(f"/pulls/{pr}/reviews?limit=50&page={page}")
        reviews += part
        if len(part) < 50:
            break
        page += 1
    # the threads of the head commit first; older reviews only as far as time allows (they are not needed for the page)
    now = [r for r in reviews if r.get("commit_id") == head and r.get("comments_count")]
    with ThreadPoolExecutor(4) as pool:
        for r, c in zip(now, pool.map(lambda r: get(f"/pulls/{pr}/reviews/{r['id']}/comments"), now)):
            r["comments"] = c
    return head, board[-1]["states"], now


def saved(path, before):
    """Tests: the same from a file {"pr":..,"ic":[..],"rv":[.. each with "comments"]}, as it stood before a given time."""
    d = json.load(open(path, encoding="utf8"))
    roots, _ = threads(d["rv"], before)
    heads = sorted((r["created"], r["head"]) for r in roots if r["head"])
    if not heads:
        raise Fail("no review before that time")
    head = heads[-1][1]
    states = {r["rubric"]: "blocking_request" for r in roots if r["head"] == head and r["verdict"] in ("request_changes", "block")}
    return head, states, [dict(r, comments=[c for c in r["comments"] if c.get("created_at", "") < before]) for r in d["rv"]]


def blocks(lines, cited, room):
    """The line ranges (first, last, 1-based) to show for the cited lines of one file, and the names declared there.
    `room`: the most lines of one declaration that are shown; a longer one is cut to its statement and the cited places."""
    starts = [i for i, l in enumerate(lines, 1) if DECL.match(l)]

    def top(s):                     # attributes and the doc comment directly above a declaration belong to it
        t = s
        while t > 1 and lines[t - 2].startswith("@["):
            t -= 1
        if t > 1 and lines[t - 2].rstrip().endswith("-/"):
            for k in range(t - 1, max(0, t - 80), -1):
                if lines[k - 1].startswith("/--"):
                    t = k
                    break
                if lines[k - 1].startswith(("/-!", "/- ")) or (k < t - 1 and lines[k - 1].rstrip().endswith("-/")):
                    break
        return t

    tops = {s: top(s) for s in starts}
    out, names = [], []
    for line in sorted(set(cited)):
        if not 1 <= line <= len(lines):
            continue
        s = max((x for x in starts if tops[x] <= line), default=None)
        e = None
        if s is not None:
            e = len(lines)
            for k in range(s + 1, len(lines) + 1):
                if k in tops.values() or EDGE.match(lines[k - 1]) or DECL.match(lines[k - 1]):
                    e = k - 1
                    break
            while e > s and not lines[e - 1].strip():
                e -= 1
        if s is None or line > e:                      # not inside a declaration: a few lines around it
            out.append((max(1, line - 6), min(len(lines), line + 6)))
            continue
        name = DECL.match(lines[s - 1])[2].rstrip(".")
        if name and not any(n[0] == name and n[1] == tops[s] for n in names):
            names.append((name, tops[s], e, bool(re.search(r"\bprivate\b", lines[s - 1].split(name)[0]))))
        if e - tops[s] + 1 <= room:
            out.append((tops[s], e))
        else:                                          # too long: the statement, and the neighbourhood of the cited line
            out.append((tops[s], min(e, s + max(6, room // 4))))
            out.append((max(tops[s], line - room // 3), min(e, line + room // 3)))
    merged = []
    for a, b in sorted(out):
        if merged and a <= merged[-1][1] + 3:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    return merged, names


def uses(repo, head, declared):
    """{name: {file: [lines]}} where each declared name occurs outside its own declaration. One git grep, fixed strings."""
    keys = {}
    for path, name, a, b, private in declared:
        last = name.split(".")[-1]
        key = last if len(last) >= 6 else name          # a short last part ("mk", "apply") says nothing alone
        if len(key) >= 4 and re.fullmatch(r"[A-Za-z0-9_'!?.\u00aa-\uffff]+", key):
            keys.setdefault(key, []).append((path, a, b, private))
    if not keys:
        return {}
    args = ["grep", "-n", "-I", "-F"]
    for k in keys:
        args += ["-e", k]
    rc, out = git(repo, *args, head, "--", "*.lean", limit=25)
    if rc not in (0, 1):
        raise Fail("git grep failed")
    found = {k: {} for k in keys}
    pats = {k: re.compile(r"(?<![%s.])%s(?![%s])" % (IDENT, re.escape(k), IDENT)) for k in keys}
    for row in out.splitlines():
        p = row.split(":", 3)
        if len(p) < 4 or not p[2].isdigit():
            continue
        path, line, text = p[1], int(p[2]), p[3]
        for k, pat in pats.items():
            # a use may be qualified (Foo.name, h.name), so a dot before the name is allowed
            if (pat.search(text) or re.search(r"\.%s(?![%s])" % (re.escape(k), IDENT), text)) and not any(
                    path == q and a <= line <= b for q, a, b, _ in keys[k]) and (
                    path in [q for q, *_ in keys[k]] or not all(x[3] for x in keys[k])):    # a private name is used in its own file only
                found[k].setdefault(path, []).append(line)
    return found


def build(pr, head, states, reviews, repo):
    states = {k: v for k, v in states.items() if isinstance(k, str) and isinstance(v, str) and re.fullmatch(r"[a-z0-9-]{1,40}", k) and re.fullmatch(r"[a-z_]{1,30}", v)}
    red = sorted(k for k, v in states.items() if v.startswith("blocking"))
    if not red:
        raise Fail("no red rubric at the head commit")
    roots, replies = threads(reviews)
    shown, missing = [], []
    for rub in red:
        mine = sorted((r for r in roots if r["rubric"] == rub and r["verdict"] in ("request_changes", "block")), key=lambda r: r["created"])
        if mine and mine[-1]["head"] == head:
            shown.append(mine[-1])
        else:
            missing.append(rub)
    if not shown:
        raise Fail("no finding thread for the head commit")
    rc, _ = git(repo, "cat-file", "-e", head + "^{commit}")
    if rc:
        raise Fail("this machine's copy of the repository does not hold the head commit")

    texts = [(r, clean(r["body"])) for r in shown]
    nfind = sum(len(re.findall(r"^- ", t, flags=re.M)) or 1 for _, t in texts)
    # What the findings point at, finding by finding: `path:line`; "line 12" where the finding names one file only; and
    # names in backquotes, which are looked up below among the declarations of the files that the same finding names.
    cites, wanted = {}, {}
    for _, t in texts:
        for item in re.split(r"(?m)^(?=- )", t):
            paths = [q for q in dict.fromkeys(PATH.findall(item)) if ".." not in q and not q.startswith(("/", "-"))]
            for path, line in CITE.findall(item):
                if path in paths:
                    cites.setdefault(path, set()).add(int(line))
            if len(paths) == 1 and item.startswith("- "):
                for a, b in LINES.findall(item):
                    cites.setdefault(paths[0], set()).update(int(x) for x in (a, b) if x)
            for path in paths:
                cites.setdefault(path, set())
                if item.startswith("- "):
                    wanted.setdefault(path, []).extend(n for n in dict.fromkeys(NAMED.findall(item)) if not n.endswith(".lean"))
    files, short = {}, {}
    tree = None
    for path in sorted(cites)[:40]:
        full = path
        rc, text = git(repo, "cat-file", "blob", f"{head}:{path}")
        if rc and "/" in path:                         # a finding may shorten a path: the one file that ends with it
            if tree is None:
                tree = git(repo, "ls-tree", "-r", "--name-only", head)[1].split("\n")
            hits = [f for f in tree if f.endswith("/" + path)]
            if len(hits) == 1:
                full = hits[0]
                rc, text = git(repo, "cat-file", "blob", f"{head}:{full}")
        if rc == 0:
            lines = text.split("\n")
            files.setdefault(full, lines)
            short[path] = full
    named = {}
    for path, full in short.items():                   # merge shortened paths, then look up the names
        if full != path:
            cites.setdefault(full, set()).update(cites.pop(path))
            wanted.setdefault(full, []).extend(wanted.pop(path, []))
    for path, lines in files.items():
        decl = {}
        for i, l in enumerate(lines, 1):
            m = DECL.match(l)
            if m and m[2]:
                decl.setdefault(m[2].rstrip(".").split(".")[-1], []).append(i)
        for n in dict.fromkeys(wanted.get(path, [])):
            at = decl.get(n.split(".")[-1], [])
            if len(at) == 1 and len(named.setdefault(path, set())) < 12:
                named[path].add(at[0])
    absent = sorted(q for q in cites if q not in files and cites[q])
    cites = {q: v for q, v in cites.items() if q in files and (v or named.get(q))}
    files = {q: files[q] for q in cites}
    other = sorted(k for k, v in states.items() if k not in red and v not in ("green", "stale"))

    def page(room, most):
        """The page with at most `room` lines per declaration (0: none) and `most` places of use per name (0: counts only, None: no list)."""
        o = [f"# Repair page: pull request {pr}, head {head}",
             "Made by a program before this round, from public data, for exactly this commit. A help, not complete:",
             "replies in the threads, older rounds and everything else are not here. Sections: rubrics, findings, declarations, places of use.",
             "The program copied text; it did not check who may review, and it judged nothing.",
             "", "## Rubrics at this commit",
             "red: " + ", ".join(red),
             "approved, or approved on an earlier commit and to be run again: " + (", ".join(sorted(k for k, v in states.items() if v in ("green", "stale"))) or "none")]
        if other:
            o.append("neither: " + ", ".join(f"{k} ({states[k]})" for k in other))
        o += ["", "## Findings",
              "The text of the newest review thread of each red rubric, word for word (markers and footers left out), with the account",
              "that posted it. It is the same text as in the review threads: judge each finding on its merits, as the round's instructions say."]
        for r, t in texts:
            n = replies.get(r["id"], 0)
            o += ["", f"### {r['rubric']}: {r['verdict']} (thread root id {r['id']}; replies in the thread: {n}{', not shown' if n else ''})",
                  f"posted by the account {r['by']}", "", t]
        declared = []
        if room and files:
            o += ["", f"## Declarations around the cited lines (commit {head[:12]})"]
            for path, lines in files.items():
                both = cites[path] | named.get(path, set())
                ranges, names = blocks(lines, both, room)
                declared += [(path, *n) for n in names]
                for a, b in ranges:
                    c = ", ".join(str(x) for x in sorted(cites[path]) if a <= x <= b)
                    n = ", ".join(str(x) for x in sorted(named.get(path, set()) - cites[path]) if a <= x <= b)
                    o += ["", f"### {path} lines {a}-{b} (" + "; ".join(x for x in ("cited: " + c if c else "", "named in a finding, declared at: " + n if n else "") if x) + ")",
                          "```lean", *lines[a - 1:b], "```"]
        elif files:
            for path, lines in files.items():
                declared += [(path, *n) for n in blocks(lines, cites[path] | named.get(path, set()), 80)[1]]
        if absent:
            o += ["", "Cited but not a file of this commit: " + ", ".join(absent[:10])]
        if most is not None and declared:
            found = uses(repo, head, declared)
            o += ["", "## Places of use (git grep at this commit; outside the declaration itself; files and lines only; a private name: its own file only)"]
            for k in sorted(found):
                total = sum(len(v) for v in found[k].values())
                if not total:
                    o.append(f"- {k}: none")
                elif not most:
                    o.append(f"- {k}: {total} in {len(found[k])} file(s)")
                else:
                    parts, n = [], 0
                    for path in sorted(found[k]):
                        take = found[k][path][:max(0, most - n)]
                        if take:
                            parts.append(f"{path}: {', '.join(map(str, take))}")
                            n += len(take)
                    o.append(f"- {k}: {total} in {len(found[k])} file(s): " + "; ".join(parts) + (f" (+{total - n} more)" if total > n else ""))
        return o, len(declared)

    cut = []
    for room, most, what in ((80, 12, None), (80, 4, "places of use: at most 4 per name"), (80, 0, "places of use: numbers only, no lines"),
                             (40, 0, "places of use: numbers only; declarations longer than 40 lines: statement and the cited places only"),
                             (16, 0, "places of use: numbers only; declarations: short excerpts only"),
                             (0, None, "no declarations and no places of use: the findings alone filled the page")):
        if what:
            cut.append(what)
        o, ndecl = page(room, most)
        if missing or cut:
            o += ["", "## Not in this page"]
            o += [f"- rubric {m}: red, but its newest findings were not found for this commit: read its thread." for m in missing]
            o += [f"- shortened to stay within about {CAP} tokens: {c}." for c in cut[-1:]]
        text = "\n".join(o) + "\n"
        if tokens(text) <= CAP:
            return text, dict(rubrics=len(shown), findings=nfind, declarations=text.count("\n```lean\n"), names=ndecl, tokens=tokens(text), cut=len(cut))
    raise Fail("the findings alone are longer than the page may be")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pr", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--data")
    ap.add_argument("--before", default="9999")
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    try:
        if os.path.lexists(out):
            os.remove(out)
        if not re.fullmatch(r"\d{1,7}", a.pr):
            raise Fail("malformed number")
        if not os.path.isdir(a.repo):
            raise Fail("this machine has no copy of the repository yet")
        head, states, reviews = saved(a.data, a.before) if a.data else live(a.pr)
        text, info = build(a.pr, head, states, reviews, a.repo)
        if not a.data and (get(f"/pulls/{a.pr}").get("head") or {}).get("sha") != head:
            raise Fail("the head commit moved while the page was made")
        tmp = out + ".part"
        with open(tmp, "w", encoding="utf8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, out)
        print(f"repair-page: ok pr={a.pr} head={head} " + " ".join(f"{k}={v}" for k, v in info.items()), flush=True)
    except Fail as e:
        print(f"repair-page: no page: {e}", flush=True)
        sys.exit(1)
    except Exception as e:      # never more than one line, and never a page that is half made
        for p in (out, out + ".part"):
            try:
                os.remove(p)
            except OSError:
                pass
        print(f"repair-page: no page: error ({type(e).__name__})", flush=True)
        sys.exit(1)


main()
