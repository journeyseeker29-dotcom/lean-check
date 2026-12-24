"""`[LinearOrder R]` although the proof never uses antisymmetry, min/max or a decidable order (first seen 2026-12-24). Judgement: one question."""
import re

covers = ["ledger 105 linear-order-where-total-preorder-is-enough"]
ask = ("`[LinearOrder]`: does the statement or proof use antisymmetry, min/max or a decidable order? "
       "If not, `[Preorder R]` with `[@Std.Total R (· ≤ ·)]` is enough")
silent_on = [("theorem t {R : Type*} [Preorder R] (a : R) : a ≤ a := le_rfl\n", "")]
fires_on = [("theorem t {R : Type*} [LinearOrder R] (a b : R) : a ≤ b ∨ b ≤ a := le_total a b\n", "")]


def find(files, body):
    return [(name, n, ask)
            for name, text in files.items() for n, l in enumerate(text.split("\n"), 1) if re.search(r"\[LinearOrder\b", l)]