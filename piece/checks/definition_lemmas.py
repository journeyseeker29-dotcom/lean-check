"""A new public def or abbrev that takes a function is filed without its basic lemmas, and the reviewer of the interface asks
for them one round later (first seen 2026-12-24). Judgement: one question per definition, which lists what is missing:
one lemma per degenerate argument (the zero function, the empty set, the zero measure), then its algebra (add, sub, smul or
neg of the function argument), congruence (almost everywhere when a measure is there), monotonicity, a simp normal form.
The candidates come from the binder types; the type cannot tell whether a law is true. So each is answered by a lemma name, by
"follows by simp from <lemma>", or by "false / not useful, because ...", all in ONE line of steps.md for the definition.
A candidate that a lemma `<def>_...` of the files covers is not listed. Not asked: a private def, a predicate, a def without a
function argument (landed files have those without such lemmas). Taken out of predicate_api, which keeps the predicates.
May ask, never block."""
import re

ask = "new definition: one lemma per degenerate argument, and its algebra?"   # may ask, never block
covers = ["api-design", "new-def-without-basic-lemmas"]
ANSWER = "answer for each: a lemma name, 'follows by simp from <lemma>', or 'false / not useful, because ...'"
silent_on = [("def width (s : Finset ℕ) : ℕ := s.card\n", ""),
             ("private def aux (f : ℕ → ℝ) : ℝ := f 0\n", ""),
             ("def total (f : ℕ → ℝ) : ℝ := f 0 + f 1\n\n@[simp] theorem total_zero : total 0 = 0 := by simp [total]\n\n"
              "theorem total_add (f g : ℕ → ℝ) : total (f + g) = total f + total g := by simp [total]; ring\n\n"
              "theorem total_congr {f g : ℕ → ℝ} (h : f = g) : total f = total g := by rw [h]\n\n"
              "theorem total_mono {f g : ℕ → ℝ} (h : f ≤ g) : total f ≤ total g := add_le_add (h 0) (h 1)\n", "")]
fires_on = [("def bundle (v : α → ℝ) : Set α := {i | v i ≠ 0}\n\ntheorem mem_bundle {v : α → ℝ} {i : α} : i ∈ bundle v ↔ v i ≠ 0 := Iff.rfl\n", ""),
            ("noncomputable def maxAverage (μ : Measure X) (f : X → ℝ) (x : X) : ℝ≥0∞ :=\n  ⨆ r, ⨍⁻ y in ball x r, ‖f y‖ₑ ∂μ\n\ntheorem maxAverage_def (μ : Measure X) (f : X → ℝ) (x : X) : maxAverage μ f x = 0 := rfl\n", "")]
DECL = re.compile(r"(?m)^(?:@\[[^\]]*\]\s*)*((?:(?:public|private|protected|noncomputable|scoped)\s+)*)(def|abbrev)\s+([^\s({\[:⟨]+)")
LEMMA = re.compile(r"(?m)^(?:@\[([^\]]*)\]\s*)?(?:(?:public|private|protected|noncomputable|scoped)\s+)*(?:theorem|lemma)\s+([^\s({\[:⟨]+)")
OPEN, CLOSE = "([{⦃⟨", ")]}⦄⟩"


def signature(code, start):
    depth, i = 0, start
    while i < len(code):
        c = code[i]
        if c in OPEN: depth += 1
        elif c in CLOSE: depth -= 1
        elif depth == 0 and (code.startswith(":=", i) or code.startswith(" where", i)): return code[start:i]
        i += 1
    return code[start:start + 2000]


def binders_and_result(sig):
    m = re.match(r"\s*[^\s({\[:⟨]+", sig)
    rest = sig[m.end():] if m else sig
    out, depth, start, i = [], 0, None, 0
    while i < len(rest):
        c = rest[i]
        if c in OPEN:
            if depth == 0: start = i
            depth += 1
        elif c in CLOSE:
            depth -= 1
            if depth == 0 and start is not None: out.append(rest[start + 1:i].partition(":")[2])
        elif c == ":" and depth == 0:
            return out, rest[i + 1:]
        i += 1
    return out, ""


def missing(short, sig, lemmas):
    bs, res = binders_and_result(sig)
    if not bs or not res.strip() or res.strip().startswith("Prop"): return []
    if not any("→" in re.sub(r"→[+*ₘₗ]", "", b) for b in bs): return []   # a homomorphism arrow is not a function argument
    mine = [(n, a) for n, a in lemmas if n.split(".")[-1].startswith(short + "_")]
    has = lambda pat: any(re.search(pat, n) for n, _ in mine)
    measure = any("Measure" in b for b in bs)
    want = [("the zero function (`_zero`)", has(r"_zero\b"))]
    if any(re.search(r"\b(?:Set|Finset)\b", b) for b in bs): want.append(("the empty set (`_empty`)", has(r"_empty\b")))
    if measure: want.append(("the zero measure (`_zero_measure`)", has(r"zero_measure|measure_zero")))
    want += [("add, sub, smul or neg of the function argument", has(r"_(?:add|sub|smul|neg)")),
             ("congruence" + (" almost everywhere" if measure else ""), has("congr")),
             ("monotonicity", has("mono")),
             ("a simp normal form (a lemma tagged simp)", any("simp" in a for _, a in mine))]
    return [w for w, there in want if not there]


def find(files, body):
    out = []
    lemmas = [(m[2], m[1] or "") for text in files.values() for m in LEMMA.finditer(text)]
    for name, text in files.items():
        code = re.sub(r"/-.*?-/", lambda m: "\n" * m[0].count("\n"), text, flags=re.S)
        for m in DECL.finditer(code):
            if "private" in (m[1] or ""): continue
            short = m[3].split(".")[-1]
            miss = missing(short, signature(code, m.start(2)), lemmas)
            if miss:
                out.append((name, code.count("\n", 0, m.start()) + 1,
                            f"new {m[2]} `{short}`: basic lemma missing? " + "; ".join(miss) + ". " + ANSWER))
    return out
