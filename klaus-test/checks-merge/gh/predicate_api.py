"""A new predicate filed without a non-degenerate instance or a congruence lemma for the data it ignores. Judgement: one question."""
import re
level = "warn"
fires_on = ("def HasOffDiagKernel (K : X → X → ℝ) : Prop := ∀ x y, x ≠ y → |K x y| ≤ 1\n", "")


def check(files, body):
    out = []
    for name, text in files.items():
        code = re.sub(r"/-.*?-/", lambda m: "\n" * m[0].count("\n"), text, flags=re.S)
        for m in re.finditer(r"(?m)^(?:@\[[^\]]*\]\s*)*(?:public\s+)?(?:structure|inductive|def|abbrev)\s+((?:\w+\.)*(?:Is|Has)[A-Z]\w*)\b", code):
            n = code.count("\n", 0, m.start()) + 1
            short = m[1].split(".")[-1]
            tail = code[m.end():]
            stop = re.search(r"(?m)^(?:@\[|namespace |end\b|(?:public |private )?(?:structure|inductive|def|abbrev) )", tail)
            block = code[m.start():m.end()] + tail[:stop.start() if stop else len(tail)]
            if ": Prop" not in block:
                continue
            out.append(f"{name}:{n}: new predicate `{short}`: is there a non-degenerate instance built from Mathlib data, "
                       "and a congruence lemma for the data it ignores? A predicate with only zero or closure lemmas was red")
    return out