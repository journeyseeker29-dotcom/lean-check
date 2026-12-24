Roadmap: RealVariableHarmonicAnalysis

This PR proves abstract Rubio de Francia extrapolation for pairs of functions, from any `1 ≤ p₀ < ∞` to every `1 < p < ∞`. Let `M` be a countably subadditive, sub-homogeneous operator that is bounded on `Lᵖ(w dμ)` and on `L^q(w^(1-q) dμ)`, where `q` is the conjugate exponent of `p`. If `(f, g)` satisfies the `L^{p₀}` inequality for all weights `v₀ * v₁ ^ (1 - p₀)`, where `v₀` and `v₁` satisfy `A₁`-type bounds for `M`, then it satisfies the `Lᵖ(w dμ)` inequality.

```lean
theorem TauCeti.lintegral_rpow_mul_le_of_extrapolation
    (hsub : ∀ (u : ℕ → X → ℝ≥0∞), (∀ k, AEMeasurable (u k) μ) →
      ∀ x, M (fun y ↦ ∑' k, u k y) x ≤ ∑' k, M (u k) x)
    (hhom : ∀ (c : ℝ≥0∞) (u : X → ℝ≥0∞), c ≠ ∞ → AEMeasurable u μ →
      ∀ x, M (fun y ↦ c * u y) x ≤ c * M u x)
    {p₀ : ℝ} (hp₀ : 1 ≤ p₀) {K₁ N : ℝ≥0∞} (hK₁0 : K₁ ≠ 0) (hK₁top : K₁ ≠ ∞) (hK₂0 : K₂ ≠ 0)
    (hK₂top : K₂ ≠ ∞) (hM_primal : ∀ u, AEMeasurable u (μ.withDensity w) →
      eLpNorm (M u) (ENNReal.ofReal p) (μ.withDensity w) ≤
        K₁ * eLpNorm u (ENNReal.ofReal p) (μ.withDensity w))
    {g : X → ℝ≥0∞} (hg : AEMeasurable g μ)
    (hextrap : ∀ v₀ v₁ : X → ℝ≥0∞, AEMeasurable v₀ μ → AEMeasurable v₁ μ →
      (∀ᵐ x ∂μ, v₀ x < ∞) → (∀ᵐ x ∂μ, v₁ x < ∞) →
      (∀ x, M v₀ x ≤ (2 * K₂) * v₀ x) → (∀ x, M v₁ x ≤ (2 * K₁) * v₁ x) →
      ∫⁻ x, f x ^ p₀ * (v₀ x * v₁ x ^ (1 - p₀)) ∂μ ≠ ∞ →
      ∫⁻ x, f x ^ p₀ * (v₀ x * v₁ x ^ (1 - p₀)) ∂μ ≤
        N * ∫⁻ x, g x ^ p₀ * (v₀ x * v₁ x ^ (1 - p₀)) ∂μ)
    (hfin : ∫⁻ x, f x ^ p * w x ∂μ ≠ ∞) :
    ∫⁻ x, f x ^ p * w x ∂μ ≤ (4 * N ^ (1 / p₀)) ^ p * ∫⁻ x, g x ^ p * w x ∂μ
```

The hypotheses `hM_meas`, `hpq : p.HolderConjugate q`, `hw`, `hw_pos`, `hw_top`, `hM_dual` and `hf` come from the `variable` block that the file already has for `p₀ = 1`.

This is the abstract form of the first bullet of `RealVariableHarmonicAnalysis/README.md`, "6.3 Extrapolation", "Rubio de Francia's extrapolation theorem"; so far main has the case `p₀ = 1`. The version for `w ∈ A_p` and the maximal function, which needs the weighted strong type bound of §5.2, and the vector-valued inequalities are not part of this PR.

**Proof.** Replacing `g` by `G = N ^ (1 / p₀) * g`, one may take `N = 1`. For `t > 0` let `H` be the Rubio de Francia majorant of `G + t * f`, so that `G ≤ H`, `t * f ≤ H` and `‖H‖ ≤ 2 (‖G‖ + t ‖f‖)` in `Lᵖ(w dμ)`. Let `v` be a weight with `∫ f v < ∞` that is admissible for `p₀ = 1`. By `t * f ≤ H`, the integral of `f ^ p₀ * H ^ (1 - p₀) * v` is finite, so the hypothesis for `v₀ = v`, `v₁ = H` and `G ≤ H` bound it by `∫ H v`. Young's inequality `p₀ f ≤ f ^ p₀ * H ^ (1 - p₀) + (p₀ - 1) H` then gives `∫ f v ≤ ∫ H v`. So the theorem for `p₀ = 1` applies to the pair `(f, H)` with constant `1`: `‖f‖ ≤ 2 ‖H‖ ≤ 4 (‖G‖ + t ‖f‖)`, and `t → 0`. This differs from the proof of Cruz-Uribe, Martell and Pérez, which builds both majorants at once and uses Hölder's inequality.

**Placement.** The identity `MeasureTheory.lintegral_rpow_enorm_mul_eq_eLpNorm_withDensity_rpow`, `∫⁻ x, ‖f x‖ₑ ^ r * w x ∂μ = eLpNorm f (.ofReal r) (μ.withDensity w) ^ r`, is a public lemma in `Function/LpSeminorm/WithDensity.lean`. It also replaces the inline computation in the existing proof for `p₀ = 1`.

**References.** J. L. Rubio de Francia, *Factorization theory and `A_p` weights*, Amer. J. Math. 106 (1984), 533–547; D. V. Cruz-Uribe, J. M. Martell and C. Pérez, *Weights, Extrapolation and the Theory of Rubio de Francia*, Birkhäuser, 2011. Both are cited in the file.

Quality pass:
- Q1 Mathlib duplicates: checked — searched for extrapolation, "Rubio", and lemmas that combine `eLpNorm` with `withDensity`. Mathlib has no weighted extrapolation. Used from Mathlib: `eLpNorm_add_le`, `eLpNorm_const_mul_ennreal`, `ENNReal.exists_nnreal_pos_mul_lt`, `ENNReal.le_of_forall_pos_le_add`, `lintegral_const_mul_le`, `lintegral_withDensity_eq_lintegral_mul₀`, `lintegral_withDensity_eq_lintegral_mul₀'`.
- Q2 Tau Ceti duplicates, on main and in open PRs: checked — searched main and pull requests in every state for "extrapolation", "Rubio de Francia" and "Muckenhoupt". The merged #64586 has the iteration algorithm and the merged #66308 the case `p₀ = 1`; both are used here. The closed #64187 contained a version for `p₀ ≥ 1` with a longer proof. The open #68405 is about the `A_p` classes and not about extrapolation. The martingale extrapolation theorems on main concern transforms and not weights. For the private lemma, a search for integrals with a factor `^ (1 - p)` on main and in Mathlib found only its pointwise ingredients. Used from main: `ENNReal.ofReal_mul_le_rpow_mul_rpow_one_sub_add`, `ENNReal.rpow_le_rpow_sub_one_mul`, `ENNReal.le_rpow_add`, `ae_lt_top_of_eLpNorm_ne_top`, `lintegral_rpow_enorm_eq_eLpNorm_rpow`.
- Q3 Hypotheses: checked, with the declined ones marked — in each counterexample all the other hypotheses hold. Unless said otherwise `X` is one point of mass `1`, `p = q = p₀ = 2`, `w = 1`, `M = id`, `K₁ = K₂ = 1`, `N = 1`, `f = 1`, `g = 0`, so that the conclusion `1 ≤ 0` is false.
  - `lintegral_rpow_mul_le_of_extrapolation`: `hextrap` kept — the example itself. `hfin` kept — `f = ∞`: a finite left side of `hextrap` is `0`. `hp₀` kept — `p₀ = 0`: `hextrap` reads `∫ W ≤ ∫ W`. `hpq` kept — `p = -1`, `q = 2`, `g = 1`: the conclusion is `1 ≤ 1 / 4`. `hM_dual` kept — `M u = 2 * u`, `K₂ = 1 / 2`, `K₁ = 2`: `2 * v₀ ≤ v₀` forces `v₀ = 0`, so `hextrap` holds. `hM_primal` kept — `M u = 2 * u`, `K₁ = 1 / 2`, `K₂ = 2`: `v₁ = 0`, so the left side of `hextrap` is `0` or `∞`. `hK₂0` kept — `X = {a, b}`, `μ` the unit mass at `a`, `M u b = u a`, `M u a = 0`, `K₂ = 0`: `M v₀ ≤ 0` forces `v₀ a = 0`. `hK₁0` kept — the same `M` with `K₁ = 0`, `K₂ = 1`: `v₁ a = 0`.
  - declined for `lintegral_rpow_mul_le_of_extrapolation`: `hM_meas`, `hw`, `hf`, `hg`, `hsub`, `hhom`, `hw_pos`, `hw_top`, `hK₁top` and `hK₂top` are the hypotheses of the existing lemmas on the majorant and of the case `p₀ = 1`; no counterexample is given for them. The range `0 < p₀ < 1` is not claimed to fail; the roadmap has `1 ≤ p₀`.
  - `lintegral_rpow_enorm_mul_eq_eLpNorm_withDensity_rpow`: `hr` kept — `r = 0`, one point of mass `1`, `w = 2`: the sides are `2` and `1`. `hf` kept — two points with the trivial σ-algebra and total mass `1`, `w = 1`, `f` the indicator of one point: the sides are `0` and `∞`. declined: `hw`, the hypothesis of Mathlib's formula for integrals against `μ.withDensity w`.
  - `lintegral_mul_rubioDeFrancia_dual_le` (private, on main; one step of the proof changed, statement unchanged): `hI` kept — `f = 4`, `A = 1`, `u = 1`: the claim is `8 ≤ 2`. declined: the hypotheses that it shares with the case `p₀ = 1`.
  - `lintegral_mul_le_of_factored_weight` (private), one point of mass `1`, `v = 1`, `N = 1`, `p₀ = 2`: `hext` kept — `f = 2`, `H = 1`, `t = 1 / 2`, `g = 0`. `hgH` kept — the same with `g = 2`. `hp₀` kept — the same with `g = 0`, `p₀ = 0`. `ht0` kept — `t = 0`, `H = g = 0`, `f = 1`. `hfH` kept — `t = 1`, `H = g = 0`, `f = 1`. declined: `ht` and `hfv`, without which the claim still holds because `t * ∫ f v ≤ ∫ H v`, but the caller has both; `hH` and `hv`, measurability for the sum of two integrals.
  - All theorems of this list: `[MeasurableSpace X]` and `[MeasurableSpace α]` kept, needed to state them. `lintegral_rpow_enorm_mul_eq_eLpNorm_withDensity_rpow`: `[ContinuousENorm ε]` kept, needed to state it; `[ContinuousENorm 𝕜]`, `[ContinuousSMul 𝕜 ε]` and `[ENormSMulClass 𝕜 ε]` are not hypotheses of it, since its statement does not contain `𝕜`.
- Q4 Section variables: checked — the `variable` and `include` lines are unchanged, and the new theorem uses all of them. The private lemma stands before them and needs none; the lemma in `WithDensity.lean` does not use `𝕜`.
- Q5 Proofs of at most 50 lines: checked — the integral inequality for one admissible weight is the private lemma.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
