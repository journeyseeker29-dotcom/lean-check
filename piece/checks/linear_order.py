"""`[LinearOrder R]` although the proof never uses antisymmetry, min/max or a decidable order. Judgement: one question."""
import re
level = "warn"
fires_on = ("theorem t {R : Type*} [LinearOrder R] (a b : R) : a ≤ b ∨ b ≤ a := le_total a b\n", "")


def check(files, body):
    return [f"{name}:{n}: `[LinearOrder]`: does the statement or proof use antisymmetry, min/max or a decidable order? "
            "If not, `[Preorder R]` with `[@Std.Total R (· ≤ ·)]` is enough"
            for name, text in files.items() for n, l in enumerate(text.split("\n"), 1) if re.search(r"\[LinearOrder\b", l)]