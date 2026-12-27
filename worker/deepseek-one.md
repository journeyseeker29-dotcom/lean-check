# Proof targets, short leftovers one
<!-- tauceti-targets:v1 -->
<!-- fingerprint-rule: 1 -->

Goal: two short, independent leftovers of roadmap sections whose groundwork is complete on the main branch. One pull request per item; never both in one. No hypothesis standing in for a step.

Item 1, SpecialFunctionsJacobiElliptic/README.md §1.3, second bullet: the derivatives of the other nine Glaisher functions (DLMF Table 22.13.1), as `HasDerivAt` statements for `jacobiGlaisherTau p q τ` at a point where the denominator `nevilleTheta q τ u` is not zero. In classical notation, k the modulus (`thetaModulus`) and k′ the complementary modulus (`thetaComplModulus`):
ns′ = −ds cs, nc′ = sc dc, nd′ = k² sd cd, cd′ = −k′² sd nd, sd′ = cd nd, sc′ = dc nc, dc′ = k′² sc nc, ds′ = −cs ns, cs′ = −ns ds.
On main already: the quotient rule `hasDerivAt_jacobiGlaisherTau` (TauCeti/Analysis/SpecialFunctions/JacobiElliptic/Neville), and in TauCeti/Analysis/SpecialFunctions/JacobiElliptic/Derivative the derivatives of sn, cn, dn and the Wronskian identities `deriv_nevilleTheta_c_mul_nevilleTheta_n_sub`, `deriv_nevilleTheta_s_mul_nevilleTheta_d_sub`, `deriv_nevilleTheta_s_mul_nevilleTheta_n_sub`, `deriv_nevilleTheta_d_mul_nevilleTheta_n_sub`. Two pairs of letters are left, (s, c) and (d, c); obtain their identities from the ones above and the quadratic relations in JacobiElliptic/Quadratic. The pair (q, p) is minus the pair (p, q). The new statements belong beside the three existing derivative theorems.

Item 2, CooperativeGames/README.md §6.1: the variance identity and Hoeffding's bounds for the permutation-sampling estimator of the Shapley value. On main already: `permutationEstimator`, its basic lemmas and unbiasedness (`sum_permutationEstimator`, `sum_permutationEstimator_div`) in TauCeti/GameTheory/Cooperative/Shapley/PermutationSampling. Left are the second, third and fourth bullets of the section: the variance; the two one-sided bounds and the two-sided bound `card_filter_le_abs_permutationEstimator_sub_div_le`; the sample size that makes the failure fraction at most δ. For the bounds use `TauCeti.Probability.ncard_setOf_sum_sub_mean_ge_le_card_mul_exp` (TauCeti/Probability/Distributions/Uniform/Finite/Hoeffding), Hoeffding's inequality in counting form on a finite product: each factor is the type of orders, and by `shapleyValue_eq_sum_marginalVector` the uniform mean of one marginal contribution is the Shapley value. The lower tail is the upper tail for the negated functions. For the variance, look first for an existing statement on the empirical mean in TauCeti/Statistics/Samples and TauCeti/Probability/Distributions/Uniform/Finite/Moments. Read the checks of the section for the cases m = 0 and a = b.

How to work: search main by statement before writing a general lemma, and use what is there. State proofs in named steps. Say in every docstring all the hypotheses that are used. Do not edit files that many modules import.

## SpecialFunctionsJacobiElliptic

- [ ] `glaisher-derivative-table` — §1.3, second bullet: the derivatives of the other nine Glaisher functions (needs: none)

## CooperativeGames

- [ ] `permutation-sampling-variance-hoeffding` — §6.1: the variance identity, Hoeffding's bounds and the sample size for permutation sampling (needs: none)
