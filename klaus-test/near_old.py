#!/usr/bin/env python3
"""near.py - for every declaration of a text: the landed or Mathlib declarations with the most similar statement.

Text index of the signatures (one per commit, cached): shared rare words count most. No Lean, no network.
  near.py <clone> <commit> <mathlib folder> <file.lean>...      prints up to 4 neighbours per declaration
"""
import collections, hashlib, math, pathlib, pickle, re, subprocess, sys, tempfile

DECL = re.compile(r"^(?:@\[[^\]]*\]\s*)*(?:(?:private|protected|noncomputable|nonrec|public|meta)\s+)*(theorem|lemma|def|abbrev|structure|class)\s+(\S+)")
WORD = re.compile(r"[A-Za-z_\u0370-\u03ff\u2080-\u2089][\w'\u2080-\u2089.!?₀-₉]*|[‖∫∑∏⊆∈⨆⨅∂√⟪•⁻∃∀≤<=∣∪∩∅ᶜ×]")
SKIP = set("theorem lemma def abbrev by fun the of Type Prop Sort variable where exact λ".split())


def words(sig):
    out = set()
    for w in WORD.findall(sig):
        w = w.strip(".")
        if w in SKIP or len(w) == 1 and w.isalpha() or re.fullmatch(r"h\w{0,3}|[a-zA-Zα-ω][₀-₉']*", w): continue
        out.add(w.rsplit(".", 1)[-1])
    return out


def features(name, sig):
    """conclusion (all of a definition) + the parts of the name and their neighbours in order: names here describe the statement"""
    d, cut = 0, 0
    for i, c in enumerate(sig):
        if c in "([{⦃⟨": d += 1
        elif c in ")]}⦄⟩": d -= 1
        elif c == ":" and d == 0 and sig[i:i + 2] != ":=": cut = i; break
    parts = [x for x in re.split(r"[_.]", name.rsplit(".", 1)[-1]) if x and x != "of"]
    return words(sig[cut:]) | {"n:" + a for a in parts} | {f"n:{a}_{b}" for a, b in zip(parts, parts[1:])}


def signatures(text):
    L = text.replace("\r\n", "\n").split("\n"); i = 0
    while i < len(L):
        m = DECL.match(L[i])
        if m:
            buf, j = [], i
            while j < len(L) and j < i + 30:
                buf.append(L[j].strip())
                if re.search(r":=(\s*by\b.*)?\s*$|\bwhere\s*$|:= ", L[j]) or j > i and not L[j].strip(): break
                j += 1
            sig = re.split(r"\s:=(?:\s|$)", " ".join(buf))[0]
            yield i + 1, m[2], sig
            i = j
        i += 1


def main_files(clone, commit):
    names = subprocess.run(["git", "-C", clone, "ls-tree", "-r", commit, "--", "TauCeti"], capture_output=True, check=True).stdout.decode()
    rows = [(l.split()[2], l.split("\t")[1]) for l in names.splitlines() if l.endswith(".lean")]
    p = subprocess.run(["git", "-C", clone, "cat-file", "--batch"], input="\n".join(r[0] for r in rows).encode(), capture_output=True, check=True).stdout
    at = 0
    for _, name in rows:
        end = p.index(b"\n", at); size = int(p[at:end].split()[2]); at = end + 1
        yield name, p[at:at + size].decode("utf8", "replace"); at += size + 1


def mathlib_files(folder):
    root = pathlib.Path(folder)
    for f in sorted((root / "Mathlib").rglob("*.lean")): yield f.relative_to(root).as_posix(), f.read_text("utf8", "replace")


def build(key, files):
    f = pathlib.Path(tempfile.gettempdir()) / f"near2-{key}.pkl"
    if f.exists(): return pickle.loads(f.read_bytes())
    rows = [(f"{n}:{l}", name, sig[:240], features(name, sig)) for n, t in files for l, name, sig in signatures(t)]
    for old in f.parent.glob(f"near2-{key[:2]}*.pkl"): old.unlink(missing_ok=True)      # one index per library is enough
    f.write_bytes(pickle.dumps(rows, 5)); return rows


def rows(clone, commit, mathlib):
    pin = subprocess.run(["git", "-C", mathlib, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    return build("m-" + pin[:12], mathlib_files(mathlib)) + build("t-" + commit[:12], main_files(clone, commit))


def questions(ix, files, old, answered, theirs=()):
    """for every new declaration: a statement close to it. NEAR = worth knowing, ASK = use it, or say why it does not give ours"""
    out = []
    for f, text in files.items():
        known = {n for _, n, _ in signatures(old.get(f, ""))}
        for _, name, sig in signatures(text):
            if name in known: continue
            for v, r in ix.near(name, sig, own={f}, k=2, least=0.6) + ix.score(name, sig, theirs, k=2, least=0.6):
                if ("near", r[1]) in answered: continue
                out.append(("NEAR " if v < 0.75 else "ASK near: ") + f"{name}: {r[0]} {r[2][:230]}" +
                           ("" if v < 0.75 else f" Use it, or answer in steps.md: ask near {r[1]}: <why it does not give ours>"))
    return out


class Index:
    def __init__(self, rows):
        self.rows = rows
        self.df = collections.Counter(w for r in self.rows for w in r[3]); n = len(self.rows)
        self.idf = {w: math.log(n / c) for w, c in self.df.items()}
        self.inv = collections.defaultdict(list)
        for i, r in enumerate(self.rows):
            for w in r[3]: self.inv[w].append(i)
        self.norm = [math.sqrt(sum(self.idf[w] ** 2 for w in r[3])) or 1 for r in self.rows]

    def near(self, name, sig, own=(), k=4, least=0.35):
        ws = [w for w in features(name, sig) if w in self.idf]
        ws.sort(key=lambda w: -self.idf[w]); q = math.sqrt(sum(self.idf[w] ** 2 for w in ws)) or 1
        s = collections.Counter()
        for w in ws:
            if self.df[w] > 20000: continue
            for i in self.inv[w]: s[i] += self.idf[w] ** 2
        out = [(v / q / self.norm[i], self.rows[i]) for i, v in s.items()]
        out = [(v, r) for v, r in out if v >= least and r[0].rsplit(":", 1)[0] not in own]
        return sorted(out, key=lambda x: -x[0])[:k]

    def score(self, name, sig, rows, k=4, least=0.35):
        """the same measure against rows (where, name, signature) that are in no index"""
        rare = math.log(len(self.rows)); w = lambda ws: {x: self.idf.get(x, rare) for x in ws}
        q = w(features(name, sig)); nq = math.sqrt(sum(v * v for v in q.values())) or 1; out = []
        for r in rows:
            t = features(r[1], r[2]); c = sum(q[x] ** 2 for x in t if x in q)
            if c and (v := c / nq / (math.sqrt(sum(x * x for x in w(t).values())) or 1)) >= least: out.append((v, r))
        return sorted(out, key=lambda x: -x[0])[:k]


if __name__ == "__main__":
    ix = Index(rows(*sys.argv[1:4]))
    for f in sys.argv[4:]:
        for l, name, sig in signatures(pathlib.Path(f).read_text("utf8")):
            print(f"{name}:")
            for v, r in ix.near(name, sig, least=0.3): print(f"   {v:.2f} {r[0]} {r[2][:170]}")
