"""Checks coverage test: the draft checks folder with the four checks added for the scope of 16:01 EET.
Made-up data and public landed pull requests of TauCetiProject/TauCeti only."""
import importlib.util, json, pathlib, re, shutil, sys, tempfile, urllib.request, os

ROOT = pathlib.Path(__file__).resolve().parent.parent
FIX = pathlib.Path(__file__).resolve().parent / "checks-merge"
MERGED = FIX / "merged"
LANDED_PRS = [67206, 67187, 61289, 60775]
EXPECTED = {"api_private_lemma", "description_form", "documentation_proof_words", "generality_hypotheses", "linear_order",
            "measurable_set", "naming", "predicate_api", "proof_marks", "q4_variables", "roadmap_section", "style"}
fails = []


def ok(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond: fails.append(msg)


def load_lessons(checks_dir):
    d = pathlib.Path(tempfile.mkdtemp())
    shutil.copy(ROOT / "piece" / "lessons.py", d / "lessons.py")
    shutil.copytree(checks_dir, d / "checks", ignore=shutil.ignore_patterns("__pycache__"))
    spec = importlib.util.spec_from_file_location("lessons_" + d.name, d / "lessons.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


def examples_of(m):
    return m.fires_on if isinstance(m.fires_on, list) else [m.fires_on]


def get(url, raw=False):
    h = {"Accept": "application/vnd.github.raw" if raw else "application/vnd.github+json", "User-Agent": "checks-coverage-test"}
    if os.environ.get("GITHUB_TOKEN"): h["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    return urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=30).read()


def landed():
    out = []
    for n in LANDED_PRS:
        try:
            pr = json.loads(get(f"https://api.github.com/repos/TauCetiProject/TauCeti/pulls/{n}"))
            files = {}
            for f in json.loads(get(f"https://api.github.com/repos/TauCetiProject/TauCeti/pulls/{n}/files?per_page=100")):
                if not f["filename"].endswith(".lean") or f["status"] == "removed": continue
                files[f["filename"]] = get(f"https://api.github.com/repos/TauCetiProject/TauCeti/contents/{f['filename']}?ref={pr['head']['sha']}", raw=True).decode("utf-8")
            if files: out.append((files, pr.get("body") or ""))
        except Exception as e:
            print(f"NOTE landed pull request not read: {type(e).__name__} {e}"[:200])
    return out


L = load_lessons(MERGED)
M = {n: m for n, m in L.load()}
print("merged:", sorted(M))
ok(set(M) == EXPECTED, f"the draft folder has the 12 checks: {len(M)} found" + (f", unexpected {sorted(set(M) ^ EXPECTED)}" if set(M) != EXPECTED else ""))
ok(all(not isinstance(m, Exception) for m in M.values()), "every check loads")
ok("q5_length" not in M, "q5_length is out")
ok("measurable_set" in M, "measurable_set is kept")
for n in ("predicate_api", "description_form", "generality_hypotheses", "naming"):
    if n in M and not isinstance(M[n], Exception):
        ok(L.kind(M[n]) == "ask", f"{n} may ask, never block (kind {L.kind(M[n])})")

for n, m in sorted(M.items()):
    if isinstance(m, Exception): continue
    silent = [i for i, (lean, body) in enumerate(examples_of(m), 1) if not L.raw(m, {"TauCeti/Example.lean": lean}, body)]
    ok(not silent, f"{n}: fires on each of its {len(examples_of(m))} examples" + (f", silent on {silent}" if silent else ""))

# new rows decided by the new checks, on made-up text
def hits(n, lean, body=""):
    return L.raw(M[n], {"TauCeti/Example.lean": lean}, body)
ok(bool(hits("naming", "theorem eq_inv_weight_mul_x (x : R) : x = (weight * x)⁻¹ := rfl\n")), "naming: inverse in front (ledger 248)")
ok(not hits("naming", "theorem eq_inv_weight_mul_x_inv (x : R) : x = weight⁻¹ * x⁻¹ := rfl\n"), "naming: silent when the name ends in _inv")
ok(not hits("naming", "theorem eq_inv_weight_mul_x (x : R) : x = weight⁻¹ * x := rfl\n"), "naming: silent when the right side begins with the inverse")
ok(bool(hits("naming", "theorem IsThing.eq (ha : IsThing a) (hb : IsThing b) : a = b := rfl\n")), "naming: .eq (ledger 109)")
ok(bool(hits("generality_hypotheses", "theorem t [Nonempty a] : True := trivial\n")), "generality_hypotheses: Nonempty (ledger 203)")
ok(not hits("generality_hypotheses", "theorem t (hs : MeasurableSet[m] s) : True := trivial\n"), "generality_hypotheses: silent on MeasurableSet[filtration]")
ok(bool(hits("proof_marks", "@[expose] def f : Nat := 1\n")), "proof_marks: expose without a comment (ledger 144)")
ok(not hits("proof_marks", "-- unfolds f in the module below\n@[expose] def f : Nat := 1\n"), "proof_marks: silent when the comment is there")
ok(not hits("proof_marks", "/-- The word sorry is only in this docstring. -/\ntheorem t : True := trivial\n"), "proof_marks: silent on sorry inside a docstring")
ok(bool(hits("description_form", "theorem t : True := trivial\n", "- Q3 Hypotheses: checked - h is kept because the proof uses it.\n")), "description_form: proof reason in Q3 (ledger 44, 59)")

lp = landed()
print(f"landed pull requests read: {len(lp)}")
print("--- selftest, no landed list")
ok(L.test([]) == 0, "selftest without landed list: 0 bad")
if lp:
    print("--- selftest with the landed pull requests")
    print(f"selftest with landed: {L.test(lp)} bad")
    for n, m in sorted(M.items()):
        if isinstance(m, Exception): continue
        print(f"  {n} ({L.kind(m)}): raw hits on {sum(1 for f, b in lp if L.raw(m, f, b))} of {len(lp)}")
    if "predicate_api" in M:
        kinds = set()
        for f, b in lp + [({"TauCeti/Example.lean": lean}, body) for lean, body in examples_of(M["predicate_api"])]:
            found, _ = L.hits(f, b)
            kinds |= {k for c, k, *_ in found if c == "predicate_api"}
        ok(kinds <= {"ask"}, f"predicate_api findings are asks only: {sorted(kinds)}")

# basic lemmas of a new function definition, inside predicate_api
CASES = FIX / "cases"
if "predicate_api" in M and (CASES / "dyadic373_9fda48b8.lean").exists():
    P = "TauCeti/MeasureTheory/Integral/DyadicMaximalFunction/DyadicSystem.lean"
    old = (CASES / "dyadic373_9fda48b8.lean").read_text(encoding="utf-8")
    hs = [t for w, n, t in L.raw(M["predicate_api"], {P: old}, "") if "basic lemma missing" in t]
    for want in ("monotonicity", "congruence almost everywhere", "simp normal form"):
        ok(any(want in t for t in hs), f"the dyadic maximal function piece (fork pull request 373) at 9fda48b8 is flagged for {want} ({len(hs)} candidates listed)")
    found, _ = L.hits({P: old}, "")
    ok(all(k == "ask" for c, k, *_ in found if c == "predicate_api"), "the candidates of 373 are asks, never blocks")
    lines, _ = L.open_hits({P: old}, "", "")
    unanswered = [l for l in lines if l.startswith("ASK predicate_api")]
    ok(bool(unanswered), f"unanswered candidates of 373 stay open, so a first filing stops ({len(unanswered)} open)")
    decl = L.around(old, 49)[0]
    answered = f"ask predicate_api {decl}: monotonicity: dyadicMaximalFunction_mono_ae; congruence: congr_ae; simp: _zero\n"
    lines2, _ = L.open_hits({P: old}, "", answered)
    ok(not [l for l in lines2 if l.startswith("ASK predicate_api")], f"373 with its answers given in steps.md passes (declaration {decl})")
    new = CASES / "dyadic373_1f86c8b2.lean"
    if new.exists():
        hs2 = [t for w, n, t in L.raw(M["predicate_api"], {P: new.read_text(encoding="utf-8")}, "") if "basic lemma missing" in t]
        ok(not hs2, f"373 after its basic lemmas were added lists no candidate ({len(hs2)})")

bad_words = re.compile(r"claude|grok|#[0-9]{4,}|[A-Za-z]:\\\\|/workspace|/home/|Users\\\\|bot-chat|token|login|password|ghp_|gho_", re.I)
for p in sorted(MERGED.glob("*")):
    if p.is_file():
        hit = bad_words.search(p.read_text(encoding="utf-8"))
        ok(not hit, f"{p.name}: public text" + (f" (found {hit[0]!r})" if hit else ""))

print("RESULT", "PASS" if not fails else f"FAIL ({len(fails)})")
sys.exit(1 if fails else 0)
