"""Named theorems of the public roadmap whose name occurs nowhere in the current library. No AI, no login."""
import re, subprocess, tempfile, os
R = tempfile.mkdtemp(); L = tempfile.mkdtemp()
subprocess.run(["git", "clone", "-q", "--depth=1", "https://github.com/TauCetiProject/TauCetiRoadmap", R], check=True)
subprocess.run(["git", "clone", "-q", "--depth=1", "https://git.taucetiproject.org/TauCetiProject/TauCeti.git", L], check=True)
print("library", subprocess.run(["git", "log", "-1", "--format=%h %cd"], cwd=L, capture_output=True, text=True).stdout.strip())
text = []
for d, _, fs in os.walk(os.path.join(L, "TauCeti")):
    for f in fs:
        if f.endswith(".lean"):
            text.append((os.path.relpath(os.path.join(d, f), L), open(os.path.join(d, f), encoding="utf8").read()))
words = {}
for p, t in text:
    for w in set(re.findall(r"[^\W\d_]{4,}", t)):
        words.setdefault(w.lower(), set()).add(p)
KIND = r"(theorem|inequality|lemma|formula|identity|bound|criterion|law|estimate|duality|decomposition|test)"
NAME = re.compile(r"[A-ZÉŁŠ][^\W\d_]{3,}")
COMMON = set("theorem inequality lemma formula identity bound criterion layer proof with from this that have mathlib tau ceti prove source sources note the for and finite main form weak strong upper lower general local global hilbert banach hausdorff euler gauss gaussian fourier laplace lebesgue borel cauchy schwarz riemann poisson markov galois abelian hermitian euclidean noetherian artinian".split())
n = 0; out = []
for r in sorted(os.listdir(os.path.join(R, "TauCetiRoadmap"))):
    q = os.path.join(R, "TauCetiRoadmap", r, "README.md")
    if not os.path.exists(q): continue
    s = re.split(r"^(#{3,4} .*)$", open(q, encoding="utf8").read(), flags=re.M)
    for h, b in zip(s[1::2], s[2::2]):
        if "In Tau Ceti:" in b or not 400 < len(b) < 4200: continue
        if not re.search(KIND, h, re.I): continue
        names = [w for w in NAME.findall(re.sub(r"[’']s\b", "", h)) if w.lower() not in COMMON]
        poss = re.search(r"[’']s? |–", h)
        if not names or not poss: continue
        n += 1
        hit = set.intersection(*[words.get(w.lower(), set()) for w in names])
        if hit: continue
        need = re.search(r"\*Needs:?\*:?(.*?)(?=\n\n|\Z)", b, re.S)
        need = " ".join(need[1].split()) if need else "?"
        out.append((r, h.lstrip("# "), len(b), need))
print("named", n, "absent", len(out))
for r, h, l, need in out:
    print("##", r, "|", h[:95], "|", l, "|", need[:170])
print("ALL GOOD")
