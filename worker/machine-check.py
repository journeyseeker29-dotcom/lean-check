#!/usr/bin/env python3
# machine-check.py <diff file> <top folder of the checkout> [--all]: the part of the check before filing that needs no AI.
#
# fresh-check.sh runs it once on the finished change, before the second session, and gives its lines to the author and
# to the second session (which then does not look for the same things). It reads text only: the diff, the changed files
# and the sources of TauCeti and Mathlib below the top folder. It compiles nothing, starts no program, writes no file
# and changes nothing in the checkout. It always ends with exit 0; when something goes wrong it prints fewer lines.
# Time: a few seconds for the change, at most BUDGET seconds for the look through the sources (then that part is left out).
#
# What it reports (patterns the project's reviewers ask changes for, and that the project's own `lake lint` and build
# do not report). A line without "?" is a fact to act on: these are printed. A line with "?" is a place that needs
# judgement: these are printed with --all only, for study. On thirteen pull requests of 2026-12-28 the lines without "?"
# met a finding of the first review 12 times of 14; of the places with "?" most were not objected to, and given to the
# second session they made it report them (false alarms), so the check does not use them.
#   proof   a `change`, or a `show .. from rfl`, without a comment; an `rfl` that closes a goal after a rewrite, without
#           a comment; a proof of more than LONG lines (the rubric says 50; a proof of 51 lines passed a review, one
#           of 82 did not); ? CHAIN or more `congrArg`/`.trans` in one declaration; ? one `rw` with RW or more steps;
#           ? the same RUN or more lines of proof at two places
#   api     ? a private theorem whose statement names nothing declared in its folder (a general fact hidden in a
#           special file: also a question of placement); ? a new definition that no new statement mentions
#   doc     words about the roadmap, the pull request or the proof inside a docstring
#   naming  a name on `_iff` whose statement has no `↔`
#   exists  ? a new declaration whose last name is already the last name of a declaration elsewhere in TauCeti or Mathlib
import os, re, sys, time

RW, LONG, CHAIN, RUN, BUDGET, MAXLINES = 10, 60, 8, 6, 60, 40
T0 = time.time()
KINDS = "theorem|lemma|def|abbrev|instance|structure|class|inductive|opaque"
HEAD = re.compile(r"^(?:@\[[^\]]*\]\s*)*((?:(?:private|protected|noncomputable|public|nonrec|unsafe|partial|scoped|local)\s+)*)(%s)\b\s*([^\s:({\[⦃]*)" % KINDS)
STOP = re.compile(r"^(?:end\b|namespace\b|section\b|open\b|variable\b|universe\b|/--|/-!|@\[|attribute\b|set_option\b|omit\b|include\b|import\b|#|macro\b|notation\b|syntax\b|local\b|scoped\b|alias\b|export\b|mutual\b|initialize\b|public\b|meta\b)")
IDENT = re.compile(r"[^\W\d][\w'!?]*(?:\.[^\W\d][\w'!?]*)*")


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().split("\n")
    except OSError:
        return []


def added_lines(diff):
    """file -> set of added line numbers (numbering of the new file)"""
    out, cur, n = {}, None, 0
    for line in diff:
        if line.startswith("+++ "):
            p = line[4:].strip()
            cur = None if p == "/dev/null" else (p[2:] if p[:2] in ("a/", "b/") else p)
            if cur is not None:
                out.setdefault(cur, set())
        elif line.startswith("@@"):
            m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", line)
            n = int(m.group(1)) if m else 0
        elif cur is None or line.startswith("---") or line.startswith("diff ") or line.startswith("index "):
            continue
        elif line.startswith("+"):
            out[cur].add(n); n += 1
        elif line.startswith(" "):
            n += 1
    return out


def comment_mask(lines):
    """for each line: 'c' inside a block comment or docstring (or a line comment), 'd' inside a docstring, '' code"""
    mask, depth, doc = [], 0, False
    for s in lines:
        t = s.strip()
        kind = ""
        if depth:
            kind = "d" if doc else "c"
        elif t.startswith("/--") or t.startswith("/-!"):
            kind, doc = "d", True
        elif t.startswith("/-"):
            kind, doc = "c", False
        elif t.startswith("--"):
            kind = "c"
        depth += s.count("/-") - s.count("-/")
        if depth <= 0:
            depth = 0
        mask.append(kind)
        if not depth:
            doc = False
    return mask


def declarations(lines, mask):
    """list of dicts: line (1-based), end, mods, kind, name, stmt, body_start"""
    out, starts = [], []
    for i, s in enumerate(lines):
        if mask[i] or not s or s[0] in " \t":
            continue
        m = HEAD.match(s)
        if m:
            starts.append((i, m))
    for k, (i, m) in enumerate(starts):
        end = starts[k + 1][0] if k + 1 < len(starts) else len(lines)
        for j in range(i + 1, end):
            s = lines[j]
            if s and s[0] not in " \t" and not mask[j] and STOP.match(s):
                end = j; break
            if mask[j] == "d" and lines[j].lstrip().startswith("/-") and not lines[j][:1].isspace():
                end = j; break
        while end > i + 1 and (not lines[end - 1].strip() or mask[end - 1]):
            end -= 1
        stmt, depth, body = [], 0, end
        for j in range(i, end):
            s = lines[j] if not mask[j] else ""
            cut = None
            for c, ch in enumerate(s):
                if ch in "([{⦃": depth += 1
                elif ch in ")]}⦄": depth -= 1
                elif depth <= 0 and s.startswith(":=", c): cut = c; break
                elif depth <= 0 and (s.startswith(" where", c) and s[c:].strip() == "where"): cut = c; break
            if cut is None and j > i and s.lstrip().startswith("|") and depth <= 0:
                cut = 0
            if cut is not None:
                stmt.append(s[:cut]); body = j; break
            stmt.append(s)
        out.append({"line": i + 1, "end": end, "mods": m.group(1), "kind": m.group(2), "name": m.group(3) or "", "stmt": " ".join(stmt), "body": body})
    return out


def main():
    diff = read(sys.argv[1]); top = sys.argv[2]; every = "--all" in sys.argv[3:]
    add = {f: v for f, v in added_lines(diff).items() if f.endswith(".lean") and v}
    res = []          # (order, text)
    files, masks, decls = {}, {}, {}
    for f in add:
        files[f] = read(os.path.join(top, f)); masks[f] = comment_mask(files[f]); decls[f] = declarations(files[f], masks[f])
    base = lambda f: os.path.basename(f)
    isnew = lambda f, d: d["line"] in add[f]
    last = lambda name: name.split(".")[-1]

    def commented(f, i):   # line index i has a comment on it or just above it
        L = files[f]
        if "--" in L[i]:
            return True
        j = i - 1
        while j >= 0 and not L[j].strip():
            j -= 1
        return j >= 0 and (masks[f][j] != "" or "--" in L[j])

    def owner(f, n):
        for d in decls[f]:
            if d["line"] <= n <= d["end"]:
                return d["name"] or d["kind"]
        return "?"

    for f in sorted(add):
        L, M = files[f], masks[f]
        ch, rf, rws = [], [], []
        for n in sorted(add[f]):
            i = n - 1
            if i >= len(L) or M[i]:
                continue
            s = L[i]; t = s.strip()
            if (re.search(r"(?:^|[·;(]\s*|<;>\s*|by\s+)change\b", t) or re.search(r"\bshow\b.*\b(?:from|by) rfl\b", t)) and not commented(f, i):
                ch.append(n)
            j = i - 1
            while j >= 0 and not L[j].strip():
                j -= 1
            prev = L[j].strip() if j >= 0 else ""
            after_rw = False
            if prev.endswith("]"):     # the rewrite may stand on several lines: go back to the line where its bracket opens
                bal, k = 0, j
                while k >= 0 and k > j - 15:
                    bal += L[k].count("]") - L[k].count("[")
                    if bal <= 0:
                        break
                    k -= 1
                after_rw = k >= 0 and bool(re.match(r"(?:·\s*)?(?:rw|rewrite|simp only|simp_rw|simp|dsimp|erw|nth_rw|nth_rewrite)\b", L[k].strip()))
            if ((t == "rfl" and after_rw) or re.search(r"\b(?:rw|simp only|simp_rw|erw)\b[^;]*\][^;\]]*(?:;|<;>)\s*rfl\s*\)?$", t)) and not commented(f, i):
                rf.append(n)
            for m in re.finditer(r"\b(?:rw|rewrite|erw)\s*\[", s):
                depth, items, j2, c = 1, 1, i, m.end()
                while depth and j2 < len(L) and j2 < i + 40:
                    row = L[j2]
                    while c < len(row) and depth:
                        x = row[c]
                        if x in "([{": depth += 1
                        elif x in ")]}": depth -= 1
                        elif x == "," and depth == 1: items += 1
                        c += 1
                    j2 += 1; c = 0
                if items >= RW:
                    rws.append((n, items))
        if ch:
            res.append((1, "[proof] %s: `change` or `show .. from rfl` without a comment that says why the goal cannot be reached otherwise, line%s %s (in %s)" % (base(f), "s" * (len(ch) > 1), ", ".join(map(str, ch[:8])), ", ".join(sorted({owner(f, n) for n in ch[:8]})))))
        if rf:
            res.append((1, "[proof] %s: `rfl` closes the goal after a rewrite, so it rests on unfolding definitions, without a comment or a named lemma, line%s %s (in %s)" % (base(f), "s" * (len(rf) > 1), ", ".join(map(str, rf[:8])), ", ".join(sorted({owner(f, n) for n in rf[:8]})))))
        for n, k in rws[:4]:
            res.append((5, "[proof] ? %s:%d %s: one `rw` with %d steps: if it is order-sensitive and would break on a rename, reviewers ask for shorter steps, `simp only`, or a helper lemma" % (base(f), n, owner(f, n), k)))
        for d in decls[f]:
            if not isnew(f, d):
                continue
            body = L[d["body"]:d["end"]]
            n = len(body)
            if d["kind"] in ("theorem", "lemma") and n > LONG:
                com = sum(1 for j in range(d["body"], d["end"]) if M[j] or "--" in L[j])
                res.append((2, "[proof] %s:%d %s: proof of %d lines with %d comment line%s: factor steps out as lemmas, or explain the structure in comments" % (base(f), d["line"], d["name"], n, com, "s" * (com != 1))))
            k = sum(len(re.findall(r"\bcongrArg₂?\b|\bcongr_arg\b|\)\.trans\b|\bEq\.trans\b", x)) for j, x in enumerate(body) if not M[d["body"] + j])
            if k >= CHAIN:
                res.append((5, "[proof] ? %s:%d %s: %d uses of `congrArg`/`.trans` in one declaration: if it is a hand-built term chain that hides the argument, reviewers ask for tactic steps with named `have`s" % (base(f), d["line"], d["name"], k)))
            if d["name"].endswith("_iff") and d["kind"] in ("theorem", "lemma") and "↔" not in d["stmt"] and "Iff" not in d["stmt"]:
                res.append((2, "[naming] %s:%d %s: the name ends in `_iff` but the statement has no `↔`" % (base(f), d["line"], d["name"])))

    # docstrings
    for f in sorted(add):
        L, M = files[f], masks[f]
        hits = []
        for n in sorted(add[f]):
            i = n - 1
            if i >= len(L) or M[i] != "d":
                continue
            m = re.search(r"\b(roadmap|this PR|pull request|PR #?\d+|layer \d+|follow-up PR|in-flight)\b", L[i], re.I) or re.search(r"\b(the proof (?:uses|is|goes|proceeds|follows|relies)|[Pp]roof(?: sketch)?:|is proved by|we prove|proved by)\b", L[i])
            if m:
                hits.append("%d (`%s`)" % (n, m.group(1)))
        if hits:
            res.append((3, "[doc] %s: a docstring speaks of the roadmap, the pull request or the proof (it should describe the mathematics of the result only), line%s %s" % (base(f), "s" * (len(hits) > 1), ", ".join(hits[:6]))))

    # the same lines of proof at two places (added lines against added lines and against the files of the same folders)
    def norm(s):
        return " ".join(s.split())
    def windows(L, M, D):      # lines of proofs and bodies only, not of statements
        inside = set()
        for d in D:
            inside.update(range(d["body"] + 1, d["end"]))
        rows = [(i, norm(s)) for i, s in enumerate(L) if s.strip() and not M[i] and i in inside]
        for a in range(len(rows) - 2):
            w = rows[a:a + 3]
            if all(len(x[1]) >= 20 for x in w) and sum(len(x[1]) for x in w) >= 130 and not any(HEAD.match(L[x[0]]) for x in w):
                yield w[0][0], "\n".join(x[1] for x in w)
    want = {}
    for f in add:
        for i, key in windows(files[f], masks[f], decls[f]):
            if i + 1 in add[f]:
                want.setdefault(key, []).append((f, i))
    others = {}
    for f in add:
        d = os.path.dirname(os.path.join(top, f))
        try:
            names = sorted(os.listdir(d))[:400]
        except OSError:
            names = []
        for x in names:
            p = os.path.join(os.path.dirname(f), x).replace("\\", "/")
            if x.endswith(".lean") and p not in add and p not in others:
                others[p] = read(os.path.join(top, p))
    pairs = {}
    for key, locs in want.items():
        for a in range(len(locs)):
            for b in range(a + 1, len(locs)):
                (f1, i1), (f2, i2) = locs[a], locs[b]
                if f1 != f2 or abs(i1 - i2) >= 3:
                    pairs.setdefault((f1, f2, i2 - i1), []).append(i1)
    for f in add:      # unchanged parts of the changed files
        for i, key in windows(files[f], masks[f], decls[f]):
            if i + 1 not in add[f] and key in want:
                for f1, i1 in want[key]:
                    pairs.setdefault((f1, f, i - i1), []).append(i1)
    for p, L in others.items():
        Mo = comment_mask(L)
        for i, key in windows(L, Mo, declarations(L, Mo)):
            if key in want:
                for f1, i1 in want[key]:
                    pairs.setdefault((f1, p, i - i1), []).append(i1)
    runs = []
    for (f1, f2, off), starts in pairs.items():
        starts = sorted(set(starts)); a = starts[0]; prev = a
        for s in starts[1:] + [None]:
            if s is not None and s - prev <= 2:
                prev = s; continue
            runs.append((prev - a + 3, f1, a + 1, f2, a + off + 1))
            if s is not None:
                a = prev = s
    seen = set()
    for n, f1, l1, f2, l2 in sorted(runs, key=lambda r: (-r[0], r[1], r[2])):
        if n < RUN or (f1, l1 // 6) in seen or (f2, l2 // 6) in seen:
            continue
        seen.add((f1, l1 // 6)); seen.add((f2, l2 // 6))
        res.append((5, "[proof] ? the same %d or more lines of proof stand at %s:%d (%s) and %s:%d%s: if it is one argument written twice, reviewers ask for one lemma used at both places" % (n, base(f1), l1, owner(f1, l1), base(f2), l2, " (%s)" % owner(f2, l2) if f2 in add else "")))
        if len(seen) >= 12:
            break

    # private declarations whose statement names nothing of their folder; new definitions no statement mentions
    newdecls = [(f, d) for f in sorted(add) for d in decls[f] if isnew(f, d)]
    for f in sorted(add):
        local = set()
        d0 = os.path.dirname(f)
        for p, L in list(others.items()) + [(g, files[g]) for g in add]:
            if os.path.dirname(p) != d0:
                continue
            M = comment_mask(L) if p in others else masks[p]
            for d in (declarations(L, M) if p in others else decls[p]):
                if d["name"]:
                    local.add(last(d["name"])); local.add(d["name"])
                if d["kind"] in ("structure", "class"):
                    for j in range(d["line"], d["end"]):
                        m = re.match(r"\s+([^\W\d][\w']*)\s*(?::|\()", L[j]) if j < len(L) else None
                        if m: local.add(m.group(1))
        cand = []
        for d in decls[f]:
            if not isnew(f, d) or "private" not in d["mods"] or d["kind"] not in ("theorem", "lemma") or not d["name"]:
                continue
            toks = set()
            for t in IDENT.findall(d["stmt"].split(d["name"], 1)[-1]):
                toks.add(t); toks.update(t.split("."))
            if not (toks & (local - {d["name"], last(d["name"])})):
                cand.append("%s (l. %d)" % (d["name"], d["line"]))
        if cand:
            res.append((6, "[api] ? %s: private theorems whose statements name nothing declared in this folder: %s. If one is a general fact, reviewers ask for it public in the file of its subject, not hidden here" % (base(f), ", ".join(cand[:10]))))
    stmts = [(f, d) for f, d in newdecls if d["kind"] in ("theorem", "lemma", "instance")]
    lonely = []
    for f, d in newdecls:
        if d["kind"] in ("def", "abbrev") and "private" not in d["mods"] and len(last(d["name"])) >= 4:
            pat = re.compile(r"(?<![\w.])(?:[\w']+\.)*%s(?![\w'])" % re.escape(last(d["name"])))
            if not any(pat.search(e["stmt"].split(e["name"], 1)[-1] if e["name"] else e["stmt"]) or last(d["name"]) in e["name"] for g, e in stmts):
                lonely.append("%s (%s:%d)" % (d["name"], base(f), d["line"]))
    if lonely:
        res.append((6, "[api] ? new definition that no statement of this change mentions: %s. A definition needs the lemmas a user expects (unfolding, simp, ext)" % ", ".join(lonely[:8])))

    # a declaration with the same last name elsewhere in TauCeti or Mathlib
    wanted = {}
    for f, d in newdecls:
        n = last(d["name"])
        if d["kind"] in ("theorem", "lemma", "def", "abbrev") and len(n) >= 16 and (n.count("_") >= 2 or d["kind"] in ("def", "abbrev")):
            wanted.setdefault(n, []).append((f, d))
    found = {}
    if wanted and every:
        rx = re.compile(r"^(?:@\[[^\]]*\]\s*)*(?:(?:private|protected|noncomputable|public|nonrec|scoped|local)\s+)*(?:%s)\s+((?:[^\s:({\[.]+\.)*(%s))(?=[\s:({\[]|$)" % (KINDS, "|".join(re.escape(n) for n in wanted)), re.M)
        quick = re.compile("|".join(re.escape(n) for n in wanted))
        roots = [os.path.join(top, "TauCeti"), os.path.join(top, ".lake", "packages", "mathlib", "Mathlib")]
        for root in roots:
            for dp, dn, fn in os.walk(root, followlinks=True):
                dn[:] = sorted(x for x in dn if not x.startswith("."))
                if time.time() - T0 > BUDGET:
                    found = None; break
                for x in fn:
                    if not x.endswith(".lean"):
                        continue
                    p = os.path.join(dp, x)
                    try:
                        with open(p, encoding="utf-8", errors="replace") as fh:
                            text = fh.read()
                    except OSError:
                        continue
                    if not quick.search(text):
                        continue
                    rel = os.path.relpath(p, top).replace("\\", "/")
                    for m in rx.finditer(text):
                        ln = text.count("\n", 0, m.start()) + 1
                        if any(rel == f and abs(ln - d["line"]) <= 3 for f, d in wanted[m.group(2)]):
                            continue
                        found.setdefault(m.group(2), []).append("%s:%d" % (rel.replace(".lake/packages/mathlib/", ""), ln))
            if found is None:
                break
        if found is None:
            res.append((7, "[exists] ? the look through the sources for declarations of the same name took too long and was left out"))
        else:
            for n in sorted(found)[:6]:
                f, d = wanted[n][0]
                res.append((7, "[exists] ? %s:%d %s: a declaration with the same last name stands at %s. If the two say the same, keep one" % (base(f), d["line"], d["name"], ", ".join(found[n][:3]))))

    res = sorted((r for r in res if every or "] ? " not in r[1]), key=lambda r: r[0])
    for k, (_, text) in enumerate(res[:MAXLINES], 1):
        print("M%d %s" % (k, text[:900]))
    if len(res) > MAXLINES:
        print("(%d more lines of the same kinds are not shown)" % (len(res) - MAXLINES))
    if not res:
        print("NO MACHINE LINES")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        main()
    except Exception as e:      # never in the way of a filing
        print("(the machine part stopped early: %s)" % type(e).__name__)
    sys.exit(0)
