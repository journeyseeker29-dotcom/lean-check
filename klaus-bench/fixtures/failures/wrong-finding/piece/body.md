Roadmap: RealVariableHarmonicAnalysis

This PR proves von Neumann's inequality for rational functions. Let `A` be a bounded operator on a complex inner product space with `re ⟪A x, x⟫ ≤ 0` for all `x`. If `|p / q| ≤ c` on the open left half-plane, then `‖p(A) q(A)⁻¹‖ ≤ c`.

```lean
theorem ContinuousLinearMap.norm_aeval_mul_ringInverse_le_of_re_inner_nonpos {H : Type*}
    [SeminormedAddCommGroup H] [InnerProductSpace ℂ H] {A : H →L[ℂ] H}
    (hA : ∀ x : H, (⟪A x, x⟫_ℂ).re ≤ 0) (p q : ℂ[X]) {c : ℝ}
    (hc : ∀ z : ℂ, z.re < 0 → ‖p.eval z / q.eval z‖ ≤ c) :
    ‖aeval A p * Ring.inverse (aeval A q)‖ ≤ c
```

This is the item "Rational functions of operators with nonpositive numerical range" of section 11.3 "Von Neumann's inequality and accretive operators" of [`RealVariableHarmonicAnalysis/README.md`](https://github.com/TauCetiProject/TauCetiRoadmap/blob/5006ff29e22442f49d854e50ca3fb4b2616c5bf1/TauCetiRoadmap/RealVariableHarmonicAnalysis/README.md). It is stated for general polynomials `p` and `q`, and builds on the disc-algebra calculus of a contraction from #65907.

It is read off from a statement that does not need `q(A)` to be invertible: on a Hilbert space and for `q ≠ 0`, `ContinuousLinearMap.exists_norm_le_mul_aeval_eq_of_re_inner_nonpos` gives an operator `F` with `‖F‖ ≤ c` and `F * q(A) = p(A)`. For `p = q = X` and `A = 0` this is `F = 1`, where the inequality above only says `0 ≤ c`.

**Form of the statement.**

- The bound is needed on the open half-plane only, and `q` may have zeros: common factors of `p` and `q` cancel, and if `q(A)` is not invertible, then `Ring.inverse q(A) = 0`.
- The space need not be complete. The proof passes to the completion, as `ContinuousLinearMap.norm_aeval_le_of_forall_norm_eq_one` does.

**Proof.** On a Hilbert space the Cayley transform `V = (1 + A)(1 - A)⁻¹` is a contraction. Substituting `(ζ - 1) / (ζ + 1)` in `p` and `q` and clearing denominators gives polynomials `P`, `Q` with `P(V) = (V + 1)ⁿ p(A)` and `Q(V) = (V + 1)ⁿ q(A)`, and `|P / Q| ≤ c` on the unit disc. So `P / Q` is an element `f` of the disc algebra with `‖f‖ ≤ c`, and `f(V) q(A) = p(A)` with `‖f(V)‖ ≤ c`.

`TauCeti.re_sub_div_add_neg`, that `(z - ζ) / (z + ζ)` lies in the open left half-plane for `‖z‖ < ‖ζ‖`, goes into the file on the Cayley transform; it is used with `ζ = 1`.

**The statement on the disc algebra** used here goes into the file of `TauCeti.discAlgebra`. `TauCeti.DiscAlgebra.exists_norm_le_mul_aeval_coord_eq` says that a rational function `p / q` with `q ≠ 0`, bounded by `C` on an open disc of positive radius, is given by an element of the disc algebra of norm at most `C`. The bound forces every zero of `q` on the closed disc to cancel.

Reference: J. von Neumann, *Eine Spektraltheorie für allgemeine Operatoren eines unitären Raumes*, Math. Nachr. 4 (1951), 258–281.

Quality pass:
- Q1 Mathlib duplicates: checked — Mathlib has neither von Neumann's inequality nor the disc algebra (searched for "von Neumann", "disc algebra", "disk algebra" and "numerical range").
- Q2 Tau Ceti duplicates, on main and in open PRs: checked — `holomorphicCalculus_div_polynomial` on main identifies `p(a) q(a)⁻¹` for a holomorphic calculus and gives no norm bound. `norm_aeval_le_of_norm_le_one` and `norm_discAlgebraCalculus_le` bound polynomials and disc-algebra functions of a contraction, and the latter is used here. `exists_norm_le_mul_aeval_eq_of_re_inner_nonpos` was also searched by shape, as a norm bound for `aeval` at an operator or for a quotient of polynomials: main has such bounds for polynomials only. `re_sub_div_add_neg` is read off from `TauCeti.im_I_mul_sub_div_add` on main and stands beside `TauCeti.im_I_mul_sub_div_add_nonneg`, the non-strict bound for the upper half-plane. No statement about rational functions in the disc algebra or of an operator with a norm bound was found on main (searched for `Ring.inverse` with `aeval`, and for `discAlgebra`) or in the titles of open PRs ("von Neumann", "numerical range", "disc algebra", "rational").
- Q3 Hypotheses: declined — one instance, `[NormedAddCommGroup H]` in `exists_norm_le_mul_aeval_eq_of_re_inner_nonpos`, is kept without a counterexample: the disc-algebra calculus on main assumes it, and the lemma is applied only to a completion, which is normed. Everything else is dropped, needed to state the result, or has a counterexample in which all other hypotheses hold. **`norm_aeval_mul_ringInverse_le_of_re_inner_nonpos`**: completeness of `H`, separation of the norm, `q ≠ 0`, the absence of zeros of `q` and the bound on the imaginary axis were dropped. `hA` kept — `H = ℂ`, `A = 1`, `p = 1`, `q = X - 2`, `c = 1 / 2`: the left side is `1`. `hc` kept — `H = ℂ`, `A = 0`, `p = q = 1`, `c = 0`. `[SeminormedAddCommGroup H]` and `[InnerProductSpace ℂ H]` are needed to state it. **`exists_norm_le_mul_aeval_eq_of_re_inner_nonpos`**: `hA` and `hc` kept — the same two examples. `hq` kept — `H = ℂ`, `A = 0`, `p = 1`, `q = 0`, `c = 0`. `[CompleteSpace H]` kept — finitely supported sequences with the `ℓ²` norm, `A = S - 1` with the shift `S`, `p = 1`, `q = X - 1`, `c = 1`: a bounded `F` with `F (S - 2) = 1` would send the first basis vector to `-∑ Sᵏ e₀ / 2ᵏ⁺¹`, which is not finitely supported. `[InnerProductSpace ℂ H]` is needed to state it. **`re_sub_div_add_neg`**: `hz` kept — `ζ = z = 1`: the real part is `0`. **`DiscAlgebra.exists_norm_le_mul_aeval_coord_eq`**: `hR` kept — `c = 0`, `R = 0`, `p = 1`, `q = X`: the open disc is empty and `f(0) * 0 = 1` has no solution. `hq` kept — `c = 0`, `R = 1`, `p = 1`, `q = 0`, `C = 0`. `hC` kept — `c = 0`, `R = 1`, `p = 1`, `q = X`, `C = 1`.
- Q4 Section variables: checked — the new file has no `variable` line, and the statement on the disc algebra uses the centre and the radius, the only variables of its section.
- Q5 Proofs of at most 50 lines: checked — the longest proof, of the statement on a Hilbert space, has under 40 lines.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
