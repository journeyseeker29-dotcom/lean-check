"""near.py against the way it was before (near_old.py: one process, an index of everything): the same closest statements, and the time.
Public data only: main, Mathlib, and as rivals the last statements of main under another name."""
import json, os, pathlib, random, subprocess, sys, tempfile, time

HERE = pathlib.Path(__file__).resolve().parent; T = pathlib.Path(os.environ["RUNNER_TEMP"])
sys.path[:0] = [str(HERE.parent / "piece"), str(HERE)]
subprocess.run(["bash", HERE.parent / "piece/setup.sh", T / "clones"], check=True)
env = dict(l.split("=", 1) for l in (T / "clones/env").read_text().splitlines()); clone, lib = env["DUPCHECK_REPO"], env["BODYNAMES_MATHLIB"]
main = subprocess.run(["git", "-C", clone, "rev-parse", "refs/remotes/origin/main"], capture_output=True, text=True, check=True).stdout.strip()
import near, near_old

random.seed(7); files = list(near.files(clone, main, lib, 0, 40)); picked = random.sample([f for f in files if f[0].startswith("TauCeti/")], 12)
asked = [("ours.lean", n, s) for _, t in picked for _, n, s in list(near.signatures(t))[:5]][:48]
theirs = [(f"#{i} x", n + "_x", s[:400]) for i, (n, s) in enumerate((n, s) for _, t in files[-60:] for _, n, s in near.signatures(t))][:6000]
print(f"{len(asked)} statements asked, {len(theirs)} rivals", flush=True)

t = time.time(); L = near.Library(clone, main, lib); new = L.near(asked, theirs, k=2, least=0.6); a = time.time() - t; print(f"new: {L.size} statements, {a:.0f} s", flush=True)
t = time.time(); again = L.near(asked[:3], theirs[:50], k=2, least=0.6); print(f"new, a second question: {time.time() - t:.1f} s", flush=True); L.close()
t = time.time(); ix = near_old.Index(near_old.rows(clone, main, lib)); b = time.time() - t; print(f"old: {len(ix.rows)} statements, index after {b:.0f} s", flush=True)
old = [ix.near(n, s, own={o}, k=2, least=0.6) + ix.score(n, s, theirs, k=2, least=0.6) for o, n, s in asked]; print(f"old: all {time.time() - t:.0f} s", flush=True)

assert L.size == len(ix.rows), "another number of statements"
bad = 0
for (_, n, s), x, y in zip(asked, new, old):
    va, vb = [round(v, 9) for v, _ in x], [round(v, 9) for v, _ in y]
    if va != vb: bad += 1; print("DIFFERENT", n, va, vb, [r[0] for _, r in x], [r[0] for _, r in y])
assert not bad, f"{bad} of {len(asked)} differ"
assert [[v for v, _ in x][:1] for x in again] == [[v for v, _ in x][:1] for x in new[:3]], "a second question is answered differently"
found = sum(len(x) for x in new); assert found > len(asked) // 2, f"only {found} neighbours: the sample proves nothing"
print(f"OK: {found} neighbours, all with the same closeness; new {a:.0f} s, old {time.time() - t:.0f} s")
