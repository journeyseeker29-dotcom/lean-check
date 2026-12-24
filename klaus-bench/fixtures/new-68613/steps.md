# Step table of #68613 (extrapolation-pair)

Source: the writer's own notes, written before filing, at
C:\Users\user\AppData\Local\Temp\claude\s\737227172152\scratchpad\ten\extrapolation-pair\notes.md
(saved 10:33 local = 08:33Z; #68613 was filed at 08:52Z). Not reconstructed. Copied as written.

# Step table: step | searched | ready lemma, or none
- int |f|^r w = |f|_{L^r(w)}^r | eLpNorm + withDensity, main and Mathlib | none; inline copy in main's private lemma (hrew) -> public lemma, copy replaced
- |f|_p^p = int |f|^p | - | lintegral_rpow_enorm_eq_eLpNorm_rpow (main)
- majorant: norm, domination, A1 bound, measurability | - | eLpNorm_rubioDeFrancia_le, le_rubioDeFrancia, apply_rubioDeFrancia_le, aemeasurable_rubioDeFrancia (main)
- u^p0 <= H^(p0-1) u | rpow_sub_one | ENNReal.rpow_le_rpow_sub_one_mul (main)
- H^(p0-1) H^(1-p0) <= 1 | rpow_add | ENNReal.le_rpow_add (main)
- u^p0 H^(1-p0) <= u for u <= H | `\^ ?\(1 - ` in Analysis, MeasureTheory | none found; inline (Pow/NNReal.lean has 15902 importers)
- Young with negative power | rpow_one_sub | ENNReal.ofReal_mul_le_rpow_mul_rpow_one_sub_add (main)
- constants out of integrals | - | lintegral_const_mul', lintegral_const_mul_le, lintegral_add_right'
- finite factor from finite product | - | ENNReal.lt_top_of_mul_ne_top_right
- |t f| = t|f|, triangle | - | eLpNorm_const_mul_ennreal, eLpNorm_add_le
- a.e. finite from finite norm | - | ae_lt_top_of_eLpNorm_ne_top (main)
- t -> 0 | - | ENNReal.le_of_forall_pos_le_add, ENNReal.exists_nnreal_pos_mul_lt
- mu << w mu | - | withDensity_absolutelyContinuous'

# Declarations: name | searches | found / reused
| TauCeti.lintegral_rpow_mul_le_of_extrapolation | extrapolation, Rubio (main, Mathlib, PRs all states, forge) | #66308 p0 = 1 (used); #64187 closed, ours / new |
| MeasureTheory.lintegral_rpow_enorm_mul_eq_eLpNorm_withDensity_rpow | eLpNorm.*withDensity | eLpNorm_smul_eq_eLpNorm_withDensity is for scalar multiples / new |
| lintegral_mul_le_of_factored_weight (private) | see step table | none / new |
