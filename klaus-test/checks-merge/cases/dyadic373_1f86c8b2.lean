/-
Copyright (c) 2026 The Tau Ceti contributors. All rights reserved.
Released under Apache 2.0 license as described in the file LICENSE.
Authors: The Tau Ceti contributors
-/
module

public import TauCeti.MeasureTheory.Covering.DyadicCubes.Basic
public import TauCeti.MeasureTheory.Integral.Average
public import TauCeti.MeasureTheory.Integral.UncenteredMaximalFunction
public import TauCeti.MeasureTheory.Measure.Doubling

/-!
# The dyadic maximal function of a dyadic system and the uncentred maximal function

Let `𝒟` be a dyadic system on a pseudometric measurable space `X`. The dyadic maximal
function of `f : X → F` for a measure `ν` is the supremum of the averages of `‖f‖ₑ`
against `ν` over the cubes of `𝒟` containing `x`. It is the analogue, for a dyadic system,
of `TauCeti.dyadicMaximalFunction` (the standard dyadic cubes on `ℝⁿ` with Lebesgue measure).

When `ν` is doubling, the comparison `M_𝒟 f ≤ C M_u f` proved below carries bounds for the
uncentred maximal function `M_u` over to `M_𝒟`, as stopping-time arguments over a dyadic
system need.

## Main results

* `TauCeti.DyadicSystem.dyadicMaximalFunction`: the dyadic maximal function `M_𝒟 f`.
* `TauCeti.DyadicSystem.dyadicMaximalFunction_le_mul_uncenteredMaximalFunction`: if `ν` is
  doubling with constant `D`, then `M_𝒟 f x` is at most
  `D (C₀ / c₀) ^ (log₂ D) * M_u f x`, at every `x`.

## References

* M. Christ, *A `T(b)` theorem with remarks on analytic capacity and the Cauchy integral*,
  Colloq. Math. 60/61 (1990), 601–628.
-/

public section

open MeasureTheory Metric
open scoped ENNReal NNReal

namespace TauCeti.DyadicSystem

variable {X F : Type*} [PseudoMetricSpace X] [MeasurableSpace X] {μ ν : Measure X} [ENorm F]

/-- **Dyadic maximal function:** for `f : X → F` with an extended norm,
`M_𝒟 f x = ⨆_{Q ∈ 𝒟, x ∈ Q} ⨍⁻_Q ‖f‖ₑ`. -/
noncomputable def dyadicMaximalFunction (𝒟 : DyadicSystem X μ) (ν : Measure X) (f : X → F)
    (x : X) : ℝ≥0∞ :=
  ⨆ (k : ℤ) (z : 𝒟.centers k) (_ : x ∈ 𝒟.cube k z),
    ⨍⁻ y in 𝒟.cube k z, ‖f y‖ₑ ∂ν

/-- Definitional unfolding of `TauCeti.DyadicSystem.dyadicMaximalFunction`. -/
theorem dyadicMaximalFunction_def (𝒟 : DyadicSystem X μ) (ν : Measure X) (f : X → F) (x : X) :
    𝒟.dyadicMaximalFunction ν f x =
      ⨆ (k : ℤ) (z : 𝒟.centers k) (_ : x ∈ 𝒟.cube k z),
        ⨍⁻ y in 𝒟.cube k z, ‖f y‖ₑ ∂ν :=
  (rfl)

/-- Every dyadic average over a cube containing `x` is at most `M_𝒟 f x`. -/
theorem setLAverage_le_dyadicMaximalFunction (𝒟 : DyadicSystem X μ) (ν : Measure X)
    (f : X → F) {k : ℤ} {z : 𝒟.centers k} {x : X} (hx : x ∈ 𝒟.cube k z) :
    ⨍⁻ y in 𝒟.cube k z, ‖f y‖ₑ ∂ν ≤ 𝒟.dyadicMaximalFunction ν f x :=
  le_iSup_of_le k (le_iSup_of_le z (le_iSup_of_le hx le_rfl))

/-- Upper bound for `M_𝒟 f x`. -/
theorem dyadicMaximalFunction_le (𝒟 : DyadicSystem X μ) (ν : Measure X) {f : X → F}
    {x : X} {a : ℝ≥0∞} (h : ∀ (k : ℤ) (z : 𝒟.centers k), x ∈ 𝒟.cube k z →
      ⨍⁻ y in 𝒟.cube k z, ‖f y‖ₑ ∂ν ≤ a) :
    𝒟.dyadicMaximalFunction ν f x ≤ a :=
  iSup_le fun k ↦ iSup_le fun z ↦ iSup_le (h k z)

/-- Characterization of `t < M_𝒟 f x`. -/
theorem lt_dyadicMaximalFunction_iff (𝒟 : DyadicSystem X μ) (ν : Measure X)
    {f : X → F} {x : X} {t : ℝ≥0∞} :
    t < 𝒟.dyadicMaximalFunction ν f x ↔
      ∃ (k : ℤ) (z : 𝒟.centers k), x ∈ 𝒟.cube k z ∧
        t < ⨍⁻ y in 𝒟.cube k z, ‖f y‖ₑ ∂ν := by
  simp only [dyadicMaximalFunction, lt_iSup_iff, exists_prop]

/-- The dyadic maximal function is the supremum of the averages over the unique cube of each
level that contains `x`. -/
theorem dyadicMaximalFunction_eq_iSup_centerOf (𝒟 : DyadicSystem X μ) (ν : Measure X)
    (f : X → F) (x : X) :
    𝒟.dyadicMaximalFunction ν f x =
      ⨆ k : ℤ, ⨍⁻ y in 𝒟.cube k (𝒟.centerOf k x), ‖f y‖ₑ ∂ν := by
  refine le_antisymm (𝒟.dyadicMaximalFunction_le ν fun k z hx ↦ ?_) (iSup_le fun k ↦ ?_)
  · rw [𝒟.mem_cube_iff_eq_centerOf.1 hx]
    exact le_iSup (fun k : ℤ ↦ ⨍⁻ y in 𝒟.cube k (𝒟.centerOf k x), ‖f y‖ₑ ∂ν) k
  · exact 𝒟.setLAverage_le_dyadicMaximalFunction ν f (𝒟.mem_cube_centerOf k x)

/-- If `‖f‖ₑ ≤ ‖g‖ₑ` holds `ν`-almost everywhere, then `M_𝒟 f x ≤ M_𝒟 g x`. -/
theorem dyadicMaximalFunction_mono_ae (𝒟 : DyadicSystem X μ) (ν : Measure X) {F' : Type*}
    [ENorm F'] {f : X → F} {g : X → F'} {x : X} (h : ∀ᵐ y ∂ν, ‖f y‖ₑ ≤ ‖g y‖ₑ) :
    𝒟.dyadicMaximalFunction ν f x ≤ 𝒟.dyadicMaximalFunction ν g x :=
  𝒟.dyadicMaximalFunction_le ν fun _ _ hx =>
    (setLAverage_mono_ae _ h).trans (𝒟.setLAverage_le_dyadicMaximalFunction ν g hx)

/-- If `‖f‖ₑ = ‖g‖ₑ` holds `ν`-almost everywhere, then `M_𝒟 f x = M_𝒟 g x`. -/
theorem dyadicMaximalFunction_congr_ae (𝒟 : DyadicSystem X μ) (ν : Measure X) {F' : Type*}
    [ENorm F'] {f : X → F} {g : X → F'} {x : X} (h : ∀ᵐ y ∂ν, ‖f y‖ₑ = ‖g y‖ₑ) :
    𝒟.dyadicMaximalFunction ν f x = 𝒟.dyadicMaximalFunction ν g x :=
  le_antisymm (𝒟.dyadicMaximalFunction_mono_ae ν (h.mono fun _ hy => hy.le))
    (𝒟.dyadicMaximalFunction_mono_ae ν (h.mono fun _ hy => hy.ge))

/-- Replacing `f` by `‖f‖ₑ` leaves `M_𝒟 f` unchanged. -/
@[simp]
theorem dyadicMaximalFunction_enorm (𝒟 : DyadicSystem X μ) (ν : Measure X) (f : X → F) :
    𝒟.dyadicMaximalFunction ν (fun y => ‖f y‖ₑ) = 𝒟.dyadicMaximalFunction ν f :=
  funext fun _ => 𝒟.dyadicMaximalFunction_congr_ae ν (.of_forall fun _ => by simp)

/-- `M_𝒟` is positively homogeneous: `M_𝒟 (c • f) x = ‖c‖ₑ * M_𝒟 f x`. -/
@[simp]
theorem dyadicMaximalFunction_const_smul {𝕜 : Type*} [NNNorm 𝕜] [SMul 𝕜 F]
    [ENormSMulClass 𝕜 F] (𝒟 : DyadicSystem X μ) (ν : Measure X) (c : 𝕜) (f : X → F) (x : X) :
    𝒟.dyadicMaximalFunction ν (c • f) x = ‖c‖ₑ * 𝒟.dyadicMaximalFunction ν f x := by
  simp only [dyadicMaximalFunction, Pi.smul_apply, eNorm_smul, ENNReal.mul_iSup]
  exact iSup_congr fun k => iSup_congr fun z => iSup_congr fun _ => by
    rw [laverage_eq', laverage_eq', lintegral_const_mul' _ _ eNorm_ne_top]

/-- The dyadic maximal function of the zero function is zero. -/
@[simp]
theorem dyadicMaximalFunction_zero {G : Type*} [TopologicalSpace G] [ESeminormedAddMonoid G]
    (𝒟 : DyadicSystem X μ) (ν : Measure X) (x : X) :
    𝒟.dyadicMaximalFunction ν (0 : X → G) x = 0 := by
  simp [dyadicMaximalFunction]

/-- **Comparison with the uncentred maximal function.** Let `𝒟` be a dyadic system on a
pseudometric measurable space and `ν` a measure that is doubling with constant `D`. Then at every
`x`, the dyadic maximal function `M_𝒟 f x` is at most
`D (C₀ / c₀) ^ (log₂ D)` times the uncentred maximal function of `f`. -/
theorem dyadicMaximalFunction_le_mul_uncenteredMaximalFunction (𝒟 : DyadicSystem X μ) {D : ℝ≥0}
    (hD : IsDoubling ν D) (f : X → F) (x : X) :
    𝒟.dyadicMaximalFunction ν f x ≤
      ENNReal.ofReal ((D : ℝ) * (𝒟.C₀ / 𝒟.c₀) ^ Real.logb 2 D) *
        uncenteredMaximalFunction ν f x := by
  set K : ℝ≥0∞ := ENNReal.ofReal ((D : ℝ) * (𝒟.C₀ / 𝒟.c₀) ^ Real.logb 2 D)
  refine 𝒟.dyadicMaximalFunction_le ν fun k z hx ↦ ?_
  have hδk : 0 < 𝒟.δ ^ k := 𝒟.δ_zpow_pos k
  have hxB : x ∈ ball z.val (𝒟.C₀ * 𝒟.δ ^ k) := 𝒟.cube_subset_ball k z hx
  have hratio : (𝒟.C₀ * 𝒟.δ ^ k) / (𝒟.c₀ * 𝒟.δ ^ k) = 𝒟.C₀ / 𝒟.c₀ := by
    rw [mul_div_mul_right _ _ hδk.ne']
  have hν : ν (ball z.val (𝒟.C₀ * 𝒟.δ ^ k)) ≤ K * ν (𝒟.cube k z) := by
    calc ν (ball z.val (𝒟.C₀ * 𝒟.δ ^ k))
        ≤ K * ν (ball z.val (𝒟.c₀ * 𝒟.δ ^ k)) := by
          simpa only [K, hratio] using
            hD.measure_ball_le_mul_div_rpow_logb_mul z.val (mul_pos 𝒟.c₀_pos hδk)
              (mul_le_mul_of_nonneg_right 𝒟.c₀_le_C₀ hδk.le)
      _ ≤ K * ν (𝒟.cube k z) := by gcongr; exact 𝒟.ball_subset_cube k z
  refine le_trans ?_ (mul_le_mul_right (setLAverage_le_uncenteredMaximalFunction ν f hxB) K)
  rcases eq_or_ne (ν (𝒟.cube k z)) ∞ with htop | hfin
  · rw [setLAverage_eq, htop, ENNReal.div_top]; exact zero_le
  have hBfin : ν (ball z.val (𝒟.C₀ * 𝒟.δ ^ k)) ≠ ∞ :=
    ne_top_of_le_ne_top (ENNReal.mul_ne_top ENNReal.ofReal_ne_top hfin) hν
  exact (setLAverage_le_div_mul_setLAverage_of_subset (𝒟.cube_subset_ball k z) hBfin).trans
    (mul_le_mul_left (ENNReal.div_le_of_le_mul hν) _)

end TauCeti.DyadicSystem
