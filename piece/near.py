#!/usr/bin/env python3
"""near.py - for every declaration of a text: the landed, Mathlib or proposed declarations with the most similar statement.

A signature is a set of words; rare words that both have count most (cosine of the inverse frequencies). No Lean, no network.
Library starts one process per processor (`part`): each reads its share of main and Mathlib and keeps it, says how often every word occurs,
is told what the words of a question weigh, and answers with the statements that share enough of them.
  near.py <clone> <commit> <mathlib folder> <file.lean>...      prints up to 4 neighbours per declaration
"""
import collections, functools, gc, json, math, os, pathlib, re, subprocess, sys

DECL = re.compile(r"^(?:@\[[^\]]*\]\s*)*(?:(?:private|protected|noncomputable|nonrec|public|meta)\s+)*(theorem|lemma|def|abbrev|structure|class)\s+(\S+)")
WORD = re.compile(r"[A-Za-z_\u0370-\u03ff\u2080-\u2089][\w'\u2080-\u2089.!?₀-₉]*|[‖∫∑∏⊆∈⨆⨅∂√⟪•⁻∃∀≤<=∣∪∩∅ᶜ×]")
SKIP = set("theorem lemma def abbrev by fun the of Type Prop Sort variable where exact λ".split())
PLAIN = re.compile(r"h\w{0,3}|[a-zA-Zα-ω][₀-₉']*"); EDGE = re.compile(r"[(\[{⦃⟨]|[)\]}⦄⟩]|:(?!=)"); END = re.compile(r":=(\s*by\b.*)?\s*$|\bwhere\s*$|:= ")
COMMON = 20000                                                                  # a word in more landed statements than this is no evidence


@functools.lru_cache(None)
def word(w):
    """the word as it is compared, "" when it says nothing"""
    w = w.strip(".")
    return "" if w in SKIP or len(w) == 1 and w.isalpha() or PLAIN.fullmatch(w) else w.rsplit(".", 1)[-1]


def features(name, sig):
    """conclusion (all of a definition) + the parts of the name and their neighbours in order: names here describe the statement"""
    d, cut = 0, 0
    for m in EDGE.finditer(sig):
        c = m[0]
        if c == ":":
            if d == 0: cut = m.start(); break
        else: d += 1 if c in "([{⦃⟨" else -1
    parts = [x for x in re.split(r"[_.]", name.rsplit(".", 1)[-1]) if x and x != "of"]
    out = set(map(word, WORD.findall(sig[cut:]))); out.discard("")
    out.update(["n:" + a for a in parts], [f"n:{a}_{b}" for a, b in zip(parts, parts[1:])]); return out


def signatures(text):
    L = text.replace("\r\n", "\n").split("\n"); i = 0
    while i < len(L):
        m = DECL.match(L[i])
        if m:
            buf, j = [], i
            while j < len(L) and j < i + 30:
                buf.append(L[j].strip())
                if END.search(L[j]) or j > i and not L[j].strip(): break
                j += 1
            sig = re.split(r"\s:=(?:\s|$)", " ".join(buf))[0]
            yield i + 1, m[2], sig
            i = j
        i += 1


def added(files, old):
    """[(file, name, signature)] of the declarations that the texts `old` do not have"""
    known = {f: {n for _, n, _ in signatures(old.get(f, ""))} for f in files}
    return [(f, n, s) for f, text in files.items() for _, n, s in signatures(text) if n not in known[f]]


def files(clone, commit, mathlib, k, n):
    """every n-th Lean file of main and of Mathlib, from the k-th on: (path, text)"""
    names = subprocess.run(["git", "-C", clone, "ls-tree", "-r", commit, "--", "TauCeti"], capture_output=True, check=True).stdout.decode()
    rows = [(l.split()[2], l.split("\t")[1]) for l in names.splitlines() if l.endswith(".lean")][k::n]
    p = subprocess.run(["git", "-C", clone, "cat-file", "--batch"], input="\n".join(r[0] for r in rows).encode(), capture_output=True, check=True).stdout
    at = 0
    for _, name in rows:
        end = p.index(b"\n", at); size = int(p[at:end].split()[2]); at = end + 1
        yield name, p[at:at + size].decode("utf8", "replace"); at += size + 1
    root = pathlib.Path(mathlib)
    for f in sorted((root / "Mathlib").rglob("*.lean"))[k::n]: yield f.relative_to(root).as_posix(), f.read_text("utf8", "replace")


def part(clone, commit, mathlib, k, n):
    gc.disable()                                                                # nothing here is freed before the end; a collection walks through all of it
    rows = [(f"{f}:{l}", name, sig[:240], features(name, sig)) for f, t in files(clone, commit, mathlib, int(k), int(n)) for l, name, sig in signatures(t)]
    print(json.dumps([len(rows), collections.Counter(w for r in rows for w in r[3])]), flush=True)
    for line in sys.stdin:
        ask = [(set(q), q, need) for q, need in json.loads(line)]; every = set().union(*(s for s, _, _ in ask)); out = []
        for r in rows:
            if (s := r[3] & every) and any(sum(map(q.__getitem__, s & names)) >= need for names, q, need in ask): out.append([*r[:3], sorted(r[3])])
        print(json.dumps(out), flush=True)


class Library:
    def __init__(self, clone, commit, mathlib):
        """starts the reading and returns at once"""
        if os.name == "nt": raise SystemExit("near: the libraries need 3 GB of memory, they are read on a GitHub runner only")
        n = os.cpu_count() or 4
        self.parts = [subprocess.Popen([sys.executable, "-I", "-X", "utf8", __file__, "part", clone, commit, mathlib, str(k), str(n)], stdin=subprocess.PIPE, stdout=subprocess.PIPE) for k in range(n)]
        self.df = None

    def said(self):
        """one line of every part; a part that is gone is an error, never a smaller library"""
        out = [p.stdout.readline() for p in self.parts]
        if not all(out): raise RuntimeError(f"near: {sum(not l for l in out)} of {len(out)} parts ended without an answer")
        return [json.loads(l) for l in out]

    def near(self, asked, theirs=(), k=4, least=0.35):
        """asked: [(own file, name, signature)] -> for each the up to k closest landed statements, then the up to k closest of `theirs`, as
        (closeness, (where, name, signature))"""
        F, T = [features(n, s) for _, n, s in asked], [(r, features(r[1], r[2])) for r in theirs]
        if self.df is None:
            self.df, self.size = collections.Counter(), 0
            for n, df in self.said(): self.size += n; self.df.update(df)
        w2 = functools.lru_cache(None)(lambda w: math.log(self.size / self.df.get(w, 1)) ** 2)       # a word that is nowhere yet weighs as one that is there once
        norm = lambda ws: math.sqrt(sum(map(w2, ws))) or 1
        Q = [({w: w2(w) for w in f if 0 < self.df.get(w, 0) <= COMMON}, norm(w for w in f if w in self.df)) for f in F]
        for p in self.parts: p.stdin.write((json.dumps([[q, 0.999 * (least * n) ** 2] for q, n in Q]) + "\n").encode()); p.stdin.flush()
        landed = [(r[:3], set(r[3]), norm(r[3])) for rows in self.said() for r in rows]; T = [(r, t, norm(t)) for r, t in T]
        best = lambda L: sorted((x for x in L if x[0] >= least), key=lambda x: (-x[0], x[1][0]))[:k]
        out = []
        for (own, _, _), f, (q, n) in zip(asked, F, Q):
            m = norm(f)
            out.append(best((sum(map(q.__getitem__, t & q.keys())) / n / nt, r) for r, t, nt in landed if r[0].rsplit(":", 1)[0] != own) +
                       best((sum(map(w2, t & f)) / m / nt, r) for r, t, nt in T))
        return out

    def questions(self, files, old, answered, theirs=()):
        """for every new declaration: a statement close to it. NEAR = worth knowing, ASK = use it, or say why it does not give ours"""
        out, asked = [], added(files, old)
        for (_, name, _), rows in zip(asked, self.near(asked, theirs, k=2, least=0.6)):
            for v, r in rows:
                if ("near", r[1]) in answered: continue
                out.append(("NEAR " if v < 0.75 else "ASK near: ") + f"{name}: {r[0]} {r[2][:230]}" +
                           ("" if v < 0.75 else f" Use it, or answer in steps.md: ask near {r[1]}: <why it does not give ours>"))
        return out

    def close(self):
        for p in self.parts: p.stdin.close(); p.wait(60)


if __name__ == "__main__":
    if sys.argv[1] == "part": part(*sys.argv[2:])
    else:
        lib = Library(*sys.argv[1:4]); asked = [(f, n, s) for f in sys.argv[4:] for _, n, s in signatures(pathlib.Path(f).read_text("utf8"))]
        for (_, name, _), rows in zip(asked, lib.near(asked, least=0.3)):
            print(f"{name}:")
            for v, r in rows: print(f"   {v:.2f} {r[0]} {r[2][:170]}")
        lib.close()
