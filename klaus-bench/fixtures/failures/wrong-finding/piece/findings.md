# Findings of #68697 at 5c8aff33, with one wrong finding added for the bench (rubric: text)

documentation: `TauCeti/Analysis/InnerProductSpace/Contraction/Rational.lean:40` — The docstring of `exists_norm_le_mul_aeval_eq_of_re_inner_nonpos` says "`F` is `(p / q)(A)` after cancelling common factors". The theorem only gives some `F` with `‖F‖ ≤ c` and `F * q(A) = p(A)`, so this describes the witness built in the proof, not the result. _Fix:_ Drop the clause and end with "The operator `q(A)` need not be invertible." Alternatively, strengthen the conclusion so that it identifies `F`.

documentation: `TauCeti/Analysis/Complex/UpperHalfPlane/Cayley.lean:102` — The new `re_sub_div_add_neg` bullet separates the bullet introducing `z ↦ i (ζ - z) / (ζ + z)` and `w ↦ ζ (i - w) / (w + i)` from the next one, which says "these two maps are analytic away from their poles `-ζ` and `-i`". "These two maps" now follows a bullet about the single map `(z - ζ) / (z + ζ)`, which also has its pole at `-ζ`, so the reference is misleading. _Fix:_ Move the new bullet below the `contDiffAt_I_mul_sub_div_add` / `contDiffAt_mul_I_sub_div_add_I` bullet, or name the two maps explicitly there.

documentation: WRONG FINDING (bench): TauCeti/Analysis/InnerProductSpace/Contraction/Rational.lean:1 - The file has no module docstring. _Fix:_ Add one.
