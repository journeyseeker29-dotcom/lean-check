"""A new predicate filed without a non-degenerate instance or a congruence lemma for the data it ignores (first seen 2026-12-23). Judgement: one question.
Ask: the loader drops a hit whose line stands unchanged on main, so predicates that are already on main in a file the piece edits are not asked about.
Widened: a new predicate is also asked about the projections of its sibling predicate (ledger 108); a new public def or
structure that no lemma of the files names is asked for its _def or _iff lemma (ledger 104, 119). A def that some lemma
names (mem_..., ..._apply) and an abbrev are not asked: landed files have them without a _def lemma. The basic lemmas of
a def that takes a function are asked by definition_lemmas. May ask, never block."""
import re

level = "ask"   # may ask, never block
covers = ["ledger 73 new-predicate-without-real-instance", "ledger 86 predicate-without-built-instance",
          "ledger 127 missing-congr", "ledger 108 sibling-predicate-projection-missing",
          "ledger 104 def-without-_def-lemma", "ledger 119 def-lemma-missing", "api-design"]
ask = ("new predicate or definition: is there a non-degenerate instance built from Mathlib data, a congruence lemma for the data it ignores, "
       "the projections its sibling has, and a _def or _iff lemma? A predicate with only zero or closure lemmas was red")
silent_on = [("def bundle (v : α → ℝ) : Set α := {i | v i ≠ 0}\n\ntheorem mem_bundle {v : α → ℝ} {i : α} : i ∈ bundle v ↔ v i ≠ 0 := Iff.rfl\n", "")]
fires_on = [("def HasOffDiagKernel (K : X → X → ℝ) : Prop := ∀ x y, x ≠ y → |K x y| ≤ 1\n", ""),
            ("def bundle (v : α → ℝ) : Set α := {i | v i ≠ 0}\n", "")]
DECL = re.compile(r"(?m)^(?:@\[[^\]]*\]\s*)*((?:(?:public|private|protected|noncomputable|scoped)\s+)*)"
                  r"(structure|inductive|def|abbrev|class)\s+([^\s({\[:⟨]+)")
PRED = re.compile(r"(?:\w+\.)*(?:Is|Has)[A-Z]\w*")
LEMMA = re.compile(r"(?m)^(?:@\[([^\]]*)\]\s*)?(?:(?:public|private|protected|noncomputable|scoped)\s+)*(?:theorem|lemma)\s+([^\s({\[:⟨]+)")


def find(files, body):
    out = []
    lemmas = [m[2].lower() for text in files.values() for m in LEMMA.finditer(text)]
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
            if "private" in mods or m[2] in ("class", "abbrev"):
                continue
            if not any(short.lower() in l for l in lemmas):
                out.append((name, n, f"new {m[2]} `{short}`: no lemma names it. Is there a `{short}_def` or `{short}_iff` lemma for users who rewrite to it?"))
    return out
