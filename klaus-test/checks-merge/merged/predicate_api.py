"""A new predicate filed without a non-degenerate instance or a congruence lemma for the data it ignores (first seen 2026-12-23). Judgement: one question.
Ask: the loader drops a hit whose line stands unchanged on main, so predicates that are already on main in a file the piece edits are not asked about.
Widened (draft): a new predicate is also asked about the projections of its sibling predicate (ledger 108); a new public def,
abbrev or structure is asked whether it has its _def or _iff lemma (ledger 104, 119).
Widened again (draft): a new public def or abbrev that is a function is asked for its basic lemmas, one candidate per line:
a simp normal form, the value at zero or on the empty set, the algebra its type allows (add, sub, smul, neg), congruence
(almost everywhere when the argument is a function), monotonicity, and the value outside the set when a binder is a set.
The candidates come from the binder types; the type cannot tell whether a law is true. Each candidate is answered by a lemma
name, by "already follows by simp from <lemma>", or by "false / not useful, because ...". A candidate that a lemma of the
files already covers is not listed. An unanswered candidate stops a first filing; a missing lemma with a reason does not.
One reading of the def covers ledger 104, 108 and the missing basic lemmas. May ask, never block."""
import re

level = "ask"   # may ask, never block
covers = ["ledger 73 new-predicate-without-real-instance", "ledger 86 predicate-without-built-instance",
          "ledger 127 missing-congr", "ledger 108 sibling-predicate-projection-missing",
          "ledger 104 def-without-_def-lemma", "ledger 119 def-lemma-missing", "new-def-without-basic-lemmas", "api-design"]
ask = ("new predicate or definition: is there a non-degenerate instance built from Mathlib data, a congruence lemma for the data it ignores, "
       "the projections its sibling has, and a _def or _iff lemma? A predicate with only zero or closure lemmas was red")
ANSWER = "answer: a lemma name, 'already follows by simp from <lemma>', or 'false / not useful, because ...'"
fires_on = [("def HasOffDiagKernel (K : X → X → ℝ) : Prop := ∀ x y, x ≠ y → |K x y| ≤ 1\n", ""),
            ("def bundle (v : α → ℝ) : Set α := {i | v i ≠ 0}\n\ntheorem mem_bundle {v : α → ℝ} {i : α} : i ∈ bundle v ↔ v i ≠ 0 := Iff.rfl\n", ""),
            ("noncomputable def maxAverage (μ : Measure X) (f : X → ℝ) (x : X) : ℝ≥0∞ :=\n  ⨆ r, ⨍⁻ y in ball x r, ‖f y‖ₑ ∂μ\n\ntheorem maxAverage_def (μ : Measure X) (f : X → ℝ) (x : X) : maxAverage μ f x = 0 := rfl\n", "")]
DECL = re.compile(r"(?m)^(?:@\[[^\]]*\]\s*)*((?:(?:public|private|protected|noncomputable|scoped)\s+)*)"
                  r"(structure|inductive|def|abbrev|class)\s+([^\s({\[:⟨]+)")
PRED = re.compile(r"(?:\w+\.)*(?:Is|Has)[A-Z]\w*")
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


def candidates(short, sig, lemmas):
    bs, res = binders_and_result(sig)
    if not bs or not res.strip() or res.strip().startswith("Prop"): return []
    plain = [re.sub(r"→[+*ₘₗ]", "", b) for b in bs]   # a homomorphism arrow is not a function argument
    fn_arg = any("→" in b for b in plain)
    if not fn_arg: return []   # basic lemmas are asked of a def that takes a function
    set_arg = any(re.search(r"\bSet\b", b) for b in bs)
    mine = [(n, a) for n, a in lemmas if n.split(".")[-1].startswith(short + "_")]
    out = [("a simp normal form (a lemma tagged simp)", any("simp" in a for _, a in mine))]
    out.append(("the value at zero" + (" or on the empty set" if set_arg else ""),
                any(re.search(r"_(?:zero|empty)\b", n) for n, _ in mine)))
    if fn_arg:
        out.append(("add, sub, smul or neg of the function argument",
                    any(re.search(r"_(?:add|sub|smul|neg)\w*", n) for n, _ in mine)))
    out.append(("congruence" + (" almost everywhere" if fn_arg else ""), any("congr" in n for n, _ in mine)))
    out.append(("monotonicity", any("mono" in n for n, _ in mine)))
    if set_arg:
        out.append(("the value outside the set", any(re.search(r"not_mem|notin|outside|_compl", n) for n, _ in mine)))
    return out


def find(files, body):
    out = []
    allt = "\n".join(files.values())
    lemmas = []
    for text in files.values():
        for m in LEMMA.finditer(text):
            lemmas.append((m[2], m[1] or ""))
    for name, text in files.items():
        code = re.sub(r"/-.*?-/", lambda m: "\n" * m[0].count("\n"), text, flags=re.S)
        for m in DECL.finditer(code):
            n = code.count("\n", 0, m.start()) + 1
            full = m[3]
            short = full.split(".")[-1]
            mods = m[1] or ""
            if PRED.fullmatch(full):
                tail = code[m.end():]
                stop = re.search(r"(?m)^(?:@\[|namespace |end\b|(?:public |private )?(?:structure|inductive|def|abbrev) )", tail)
                block = code[m.start():m.end()] + tail[:stop.start() if stop else len(tail)]
                if ": Prop" not in block:
                    continue
                out.append((name, n, f"new predicate `{short}`: " + ask[len("new predicate or definition: "):]
                            + " Does a sibling predicate have projections (sum_eq, mem_...) that this one lacks?"))
                continue
            if "private" in mods or m[2] == "class":
                continue
            if not re.search(r"\b" + re.escape(short) + r"_(?:def|iff)\b", allt):
                out.append((name, n, f"new {m[2]} `{short}`: is there a `{short}_def` or `{short}_iff` lemma for users who rewrite to it?"))
            if m[2] in ("def", "abbrev"):
                sig = signature(code, m.start(2))
                for cand, covered in candidates(short, sig, lemmas):
                    if not covered:
                        out.append((name, n, f"new {m[2]} `{short}`: basic lemma missing? {cand}. {ANSWER}"))
    return out
