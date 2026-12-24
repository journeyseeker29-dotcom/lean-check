"""Checks merge test: the merged checks/ folder against the PC copies and the lean-check copies.
Made-up data and public landed pull requests of TauCetiProject/TauCeti only."""
import importlib.util, json, pathlib, re, shutil, sys, tempfile, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
FIX = pathlib.Path(__file__).resolve().parent / "checks-merge"
MERGED, PC, GH = FIX / "merged", FIX / "pc", FIX / "gh"
LANDED_PRS = [67206, 67187, 61289, 60775, 60697, 57133, 53548, 44022]
fails = []


def ok(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond: fails.append(msg)


def load_lessons(checks_dir):
    d = pathlib.Path(tempfile.mkdtemp())
    shutil.copy(ROOT / "piece" / "lessons.py", d / "lessons.py")
    shutil.copytree(checks_dir, d / "checks")
    spec = importlib.util.spec_from_file_location("lessons_" + d.name, d / "lessons.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


def mods(L):
    return {n: m for n, m in L.load()}


def examples_of(m):
    return m.fires_on if isinstance(m.fires_on, list) else [m.fires_on]


def landed():
    out = []
    for n in LANDED_PRS:
        try:
            h = {"Accept": "application/vnd.github+json", "User-Agent": "checks-merge-test"}
            import os
            if os.environ.get("GITHUB_TOKEN"): h["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
            pr = json.load(urllib.request.urlopen(urllib.request.Request(
                f"https://api.github.com/repos/TauCetiProject/TauCeti/pulls/{n}", headers=h), timeout=30))
            if not (pr.get("merged_at") or "Merged by Bors" in (pr.get("title") or "")): print(f"NOTE #{n} not merged, skipped"); continue
            sha, body = pr["head"]["sha"], pr.get("body") or ""
            fl = json.load(urllib.request.urlopen(urllib.request.Request(
                f"https://api.github.com/repos/TauCetiProject/TauCeti/pulls/{n}/files?per_page=100", headers=h), timeout=30))
            files = {}
            for f in fl:
                if not f["filename"].endswith(".lean") or f["status"] == "removed": continue
                r = urllib.request.Request(
                    f"https://api.github.com/repos/TauCetiProject/TauCeti/contents/{f['filename']}?ref={pr['head']['sha']}",
                    headers={**h, "Accept": "application/vnd.github.raw"})
                files[f["filename"]] = urllib.request.urlopen(r, timeout=30).read().decode("utf-8")
            if files: out.append((n, files, body))
            else: print(f"NOTE #{n}: no lean file read")
        except Exception as e:
            print(f"NOTE landed #{n} not read: {type(e).__name__} {e}"[:200])
    return out


LM, LP, LG = load_lessons(MERGED), load_lessons(PC), load_lessons(GH)
MM, MP, MG = mods(LM), mods(LP), mods(LG)
print("merged:", sorted(MM)); print("pc:", sorted(MP)); print("gh:", sorted(MG))

OUT = {"q5_length"}   # retired: out of the merged folder by decision
ok(set(MM) == (set(MP) | set(MG)) - OUT, "merged folder has every check of the PC folder and of lean-check piece/checks, except " + ", ".join(sorted(OUT)))
ok(not (OUT & set(MM)), "retired checks are out of the merged folder: " + ", ".join(sorted(OUT)))
ok("measurable_set" in MM, "measurable_set is kept: no retirement reason for it was found")
if "predicate_api" in MM:
    kp = LM.kind(MM["predicate_api"])
    ok(kp == "ask" and getattr(MM["predicate_api"], "level", "ask") == "ask", f"predicate_api may ask, never block (kind {kp}, level {getattr(MM['predicate_api'], 'level', None)})")
ok(all(not isinstance(m, Exception) for m in MM.values()), "every merged check loads")

corpus = []
for d in (MERGED, PC, GH):
    for p in sorted(d.glob("*.py")):
        spec = importlib.util.spec_from_file_location("ex_" + d.name + p.stem, p)
        m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        for lean, body in examples_of(m):
            corpus.append(({"TauCeti/Example.lean": lean}, body))
L = landed()
print(f"corpus: {len(corpus)} fires_on examples, {len(L)} landed pull requests read")
corpus += [(f, b) for _, f, b in L]
if "predicate_api" in MM:
    probes = [{"TauCeti/Example.lean": lean} for lean, _ in examples_of(MM["predicate_api"])] + [f for _, f, _ in L]
    probe_bodies = [body for _, body in examples_of(MM["predicate_api"])] + [b for _, _, b in L]
    kinds, shown = set(), []
    for f, b in zip(probes, probe_bodies):
        found, _ = LM.hits(f, b)
        kinds |= {k for n, k, *_ in found if n == "predicate_api"}
        lines, _ = LM.open_hits(f, b, "")
        shown += [l.split(" ")[0] for l in lines if l.split(" ")[1:2] == ["predicate_api:"]]
    ok(kinds == {"ask"} and bool(shown) and set(shown) == {"ASK"},
       f"predicate_api never blocks: its findings have kind {sorted(kinds)}, shown to the writer as {sorted(set(shown))} ({len(shown)} findings on its examples and the landed pull requests)")
for n in sorted(MM):
    src, LS, MS = ("pc", LP, MP) if n in MP else ("lean-check", LG, MG)
    if n not in MS: ok(False, f"{n}: no source"); continue
    a, b = MM[n], MS[n]
    diffs = sum(1 for files, body in corpus if LM.raw(a, files, body) != LS.raw(b, files, body))
    same_kind = LM.kind(a) == LS.kind(b)
    ok(not diffs and same_kind, f"{n}: same hits as the {src} copy on {len(corpus)} texts, same kind ({LM.kind(a)} / {LS.kind(b)})"
       + (f"; differs on {diffs}" if diffs else ""))

print("--- where the PC copy and the lean-check copy of the same check differ (kind, texts with different hits)")
for n in sorted(set(MP) & set(MG)):
    diffs = sum(1 for files, body in corpus if LP.raw(MP[n], files, body) != LG.raw(MG[n], files, body))
    print(f"  {n}: pc {LP.kind(MP[n])}, lean-check {LG.kind(MG[n])}, different hits on {diffs} of {len(corpus)} texts")

print("--- selftest, merged, no landed list")
bad = LM.test([])
ok(bad == 0, f"selftest of the merged folder without landed list: {bad} bad")
if L:
    ll = [(f, b) for _, f, b in L]
    print("--- selftest, merged, landed pull requests (files + description)")
    print(f"selftest merged with landed: {LM.test(ll)} bad")
    print("--- for comparison: lean-check piece/checks as it is")
    print(f"selftest lean-check with landed: {LG.test(ll)} bad")
    print("--- for comparison: the PC folder")
    print(f"selftest pc with landed: {LP.test(ll)} bad")
    print("--- raw hits per merged check on the landed pull requests")
    for n in sorted(MM):
        print(f"  {n} ({LM.kind(MM[n])}): raw hits on {sum(1 for _, f, b in L if LM.raw(MM[n], f, b))} of {len(L)}")

bad_words = re.compile(r"claude|grok|#[0-9]{4,}|[A-Za-z]:\\\\|/workspace|/home/|Users\\|bot-chat|token|login|password|ghp_|gho_", re.I)
for p in sorted(MERGED.glob("*.py")):
    hit = bad_words.search(p.read_text(encoding="utf-8"))
    ok(not hit, f"{p.name}: public text" + (f" (found {hit[0]!r})" if hit else ""))

print("RESULT", "PASS" if not fails else f"FAIL ({len(fails)})")
sys.exit(1 if fails else 0)
