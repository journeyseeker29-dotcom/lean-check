"""Checks folder test: piece/checks of this branch against its own examples, the landed pull requests of piece/landed.json
and a few cases. Public or made-up data only. Prints every hit on a landed pull request with its line, so that one run shows
what must change."""
import json, pathlib, sys, time

ROOT = pathlib.Path(__file__).resolve().parent.parent
PIECE, CASES = ROOT / "piece", pathlib.Path(__file__).resolve().parent / "checks-cases"
sys.path.insert(0, str(PIECE))
import lessons, learnrun

fails = []


def ok(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond: fails.append(msg)


def case(name):
    p = CASES / name
    return p.read_text("utf8") if p.is_file() else None


landed = json.loads((PIECE / "landed.json").read_text("utf8"))
M = dict(lessons.load())
print(f"checks: {len(M)}: {', '.join(sorted(M))}; landed pull requests: {len(landed)}")
ok(len(landed) >= 8, "landed.json has at least 8 pull requests")
ok(all(not isinstance(m, Exception) for m in M.values()), "every check loads: " + "; ".join(f"{n}: {m}" for n, m in M.items() if isinstance(m, Exception)))

print("--- each check: form, public text, plain code, examples, time")
for n, m in sorted(M.items()):
    if isinstance(m, Exception): continue
    src = (PIECE / "checks" / f"{n}.py").read_text("utf8")
    lit = learnrun.literals(src)
    ex = lessons.examples(m)
    quiet = getattr(m, "silent_on", None) or []
    t0 = time.perf_counter()
    for f, b, old in landed: lessons.raw(m, f, b)
    ms = (time.perf_counter() - t0) * 1000 / len(landed)
    ok(learnrun.plain_code(src), f"{n}: plain code (only re, no file or process)")
    ok(not learnrun.word_hit(src), f"{n}: public text (no account name, path, pull request number)")
    ok(lit["fires_on"] is not None and bool(lit["fires_on"]) and bool(lit["silent_on"]), f"{n}: examples are plain literals, {len(ex)} fires_on, {len(quiet)} silent_on")
    ok(bool(getattr(m, "covers", None)) and bool(m.__doc__), f"{n}: has covers and a docstring")
    ok(ms < 50, f"{n}: {ms:.2f} ms for one landed pull request ({lessons.kind(m)})")

print("--- hits on the landed pull requests (lines that stand on main unchanged are dropped, as the loader does)")
count = {n: 0 for n in M}
for i, (f, b, old) in enumerate(landed, 1):
    found, broken = lessons.hits(f, b, old)
    for n, e in broken: ok(False, f"landed {i}: {n} broke: {e}")
    seen = set()
    for n, k, where, name, text, t in found:
        seen.add(n)
        w, _, line = where.rpartition(":") if where.rsplit(":", 1)[-1].isdigit() else (where, "", "0")
        src = f[w].split("\n")[int(line) - 1].strip()[:150] if w in f and int(line) else next((l for l in b.split("\n") if l.startswith(("- Q4", "Roadmap"))), "")[:150]
        print(f"  landed {i} | {n} ({k}) | {where} | {name} | {t[:170]} | LINE: {src}")
    for n in seen: count[n] += 1
for n in sorted(M):
    if isinstance(M[n], Exception): continue
    ok(count[n] == 0, f"{n} ({lessons.kind(M[n])}): silent on all {len(landed)} landed pull requests (hits {count[n]})")

print("--- selftest of the folder with landed.json (what the learn job runs)")
bad = lessons.test(landed)
ok(bad == 0, f"selftest: {bad} bad")

print("--- repairs: a second repair changes nothing, on the examples and on the landed pull requests")
for i, (f, b, old) in enumerate(landed, 1):
    f2, b2, done = lessons.mend(dict(f), b)
    ok(not done, f"landed {i}: no repair touches a landed pull request" + (f" (touched by {done})" if done else ""))


def raw(n, files, body=""):
    return lessons.raw(M[n], files, body) if n in M and not isinstance(M[n], Exception) else None


print("--- case: a new definition without its basic lemmas")
P = "TauCeti/MeasureTheory/Integral/DyadicMaximalFunction/DyadicSystem.lean"
first, later = case("maximal_first.lean"), case("maximal_later.lean")
for n in ("definition_lemmas", "predicate_api"):
    if n not in M or first is None: continue
    hs = raw(n, {P: first})
    for w, line, t in hs: print(f"  first | {n} | {line} | {t[:260]}")
    lines, _ = lessons.open_hits({P: first}, "", "")
    for l in lines:
        if l.split(" ")[1:2] == [n + ":"]: print("  shown: " + l[:330])
    if later is not None:
        for w, line, t in raw(n, {P: later}): print(f"  later | {n} | {line} | {t[:260]}")
if "definition_lemmas" in M and first is not None:
    hs = raw("definition_lemmas", {P: first})
    ok(bool(hs), f"the maximal function piece at its first head is asked for its basic lemmas ({len(hs)} questions)")
    for want in ("monoton", "congruence", "zero"):
        ok(any(want in t for _, _, t in hs), f"  one of the questions is about: {want}")
    found, _ = lessons.hits({P: first}, "")
    ok(all(k == "ask" for c, k, *_ in found if c == "definition_lemmas"), "the questions are asks")
    lines, _ = lessons.open_hits({P: first}, "", "")
    mine = [l for l in lines if l.startswith("ASK definition_lemmas")]
    ok(bool(mine), f"unanswered, they stay open and stop a first filing ({len(mine)} open)")
    names = sorted({l.split("ask definition_lemmas ")[1].split(":")[0] for l in mine if "ask definition_lemmas " in l})
    steps = "".join(f"ask definition_lemmas {d}: zero: by simp from lintegral_zero; mono: the _mono lemma; congr: false, not useful because the family is countable\n" for d in names)
    lines2, _ = lessons.open_hits({P: first}, "", steps)
    ok(not [l for l in lines2 if l.startswith("ASK definition_lemmas")], f"with an answer line for each definition ({', '.join(names)}) nothing stays open")
    if later is not None:
        hs2 = raw("definition_lemmas", {P: later})
        print(f"  at the later head, after lemmas were added: {len(hs2)} questions left")
esc = case("escape_first.lean")
if esc is not None:
    for n in ("definition_lemmas", "predicate_api"):
        if n in M: print(f"  the escape piece at its first head (it adds theorems only, no definition): {n} gives {len(raw(n, {'TauCeti/Combinatorics/ElectricalNetwork/Infinite/Escape.lean': esc}))} hits")

print("--- case: a source in the description that is not in the file")
src_new, src_old = case("source_file.lean"), case("source_file_before.lean")
if "source_in_file" in M and src_new is not None:
    Q = "TauCeti/Analysis/Distribution/TemperedDistribution/Regularization.lean"
    body = "Roadmap: RealVariableHarmonicAnalysis\n\nThis PR passes a tempered distribution under a convolution.\n\nReference: E. M. Stein, *Harmonic Analysis*, Princeton University Press, 1993, Ch. VII, §3.\n\nQuality pass:\n- Q1 Mathlib duplicates: checked — none.\n"
    hs = raw("source_in_file", {Q: src_new}, body)
    for w, line, t in hs: print(f"  {w}:{line} | {t[:260]}")
    ok(bool(hs), "the description names a book by its author, the file's References section does not: found")
    found, _ = lessons.hits({Q: src_new}, body, {Q: src_old})
    ok(any(c == "source_in_file" for c, *_ in found), "it is still found when the lines that stand on main are dropped")
    f2, b2, done = lessons.mend({Q: src_new}, body)
    ok("source_in_file" in done and b2 == body, f"the repair runs and leaves the description alone (repaired by {done})")
    ok(not raw("source_in_file", f2, b2), "after the repair the check is silent")
    added = [l for l in f2[Q].split("\n") if l not in src_new.split("\n")]
    print("  lines added by the repair: " + " / ".join(added))
    ok(1 <= len(added) <= 3 and all(len(l) <= 100 for l in added) and "Stein" in " ".join(added), "the repair adds the source to the References section, lines of at most 100 characters")
    ok(len(f2[Q].split("\n")) - len(src_new.split("\n")) == len(added), "nothing else in the file changed")
    f3, b3, done3 = lessons.mend(dict(f2), b2)
    ok("source_in_file" not in done3, "a second repair changes nothing")
    ok(not raw("source_in_file", {Q: src_new}, body.replace("E. M. Stein", "L. Hörmander")), "silent when the author stands in the References section")

print("--- case: a purpose in the description that no file names")
if "source_in_file" in M and src_new is not None:
    body = "Roadmap: RealVariableHarmonicAnalysis\n\nThis PR is the first step towards the Whitney decomposition.\n"
    lines, _ = lessons.open_hits({Q: src_new}, body, "")
    ok(any(l.startswith("ASK source_in_file: body:3") for l in lines), "asked: " + " / ".join(l[:160] for l in lines if "source_in_file" in l))
    lines, _ = lessons.open_hits({Q: src_new}, body, "ask source_in_file description: the decomposition is a later piece, the header names only what is here\n")
    ok(not [l for l in lines if "source_in_file" in l], "with an answer line for the description nothing stays open")
    ok(not raw("source_in_file", {Q: src_new}, body.replace("the Whitney decomposition", "`SchwartzMap`")), "silent when the file names the target")
ok(len(M) == 13 and "measurable_set" not in M, f"13 checks, the doubled MeasurableSet question is one check ({len(M)})")
print("RESULT", "PASS" if not fails else f"FAIL ({len(fails)})")
sys.exit(1 if fails else 0)
