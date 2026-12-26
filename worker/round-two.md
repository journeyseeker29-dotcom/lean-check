# Proof targets, round two
<!-- tauceti-targets:v1 -->
<!-- fingerprint-rule: 1 -->

Goal: the Gaussian shape of the lowest coefficient of a discrete series near the identity, ShortGRH/PairsOfFramesAtOnePlace/README.md §8.3: part (c) completely, and the last clause of part (b) (Flensted-Jensen's integral `Ξ(1, ·)` has the same value at `ĝ` and at `exp Z`). One pull request, no hypothesis standing in for a step.

The rest of §8.3 is on the main branch: part (a), and part (b) apart from its last clause, in TauCeti/Analysis/Matrix/IndefiniteUnitaryGroup/ReducedExponential and TauCeti/LinearAlgebra/Matrix/Minor/Compression. Flensted-Jensen's integral, its invariance under the two triangular groups (`flenstedJensenIntegral_one_mul_mul`) and its independence of the splitting (`flenstedJensen_eq_flenstedJensenIntegral`) are in TauCeti/RepresentationTheory/DiscreteSeries/FlenstedJensen; the weights and their bounds are in LowestKType (`norm_trace_diagonal_paramAddRho_sub_lowestKType_le`, `sum_abs_sub_paramAddRho_mul_norm_sq_le`). Use them, do not prove them again.

A route (check each step; another complete route is as good). K is the group of block diagonal unitary matrices with total mass 1, m the product of principal minors for the lowest weight, n the number of indices.
1. Last clause of (b): `ĝ = exp(-u) exp(Z) exp(-v)`, and both outer factors are block diagonal and unipotent triangular; apply the invariance of the integral.
2. A lower bound for the mean of |m|² over K, needed in (c). On K the determinant of each block has absolute value 1, so after multiplication by powers of these determinants m is a polynomial of degree at most d = 2n(n + L) in the n² entries. The space of these polynomials, restricted to K, is stable under translation and has dimension at most (d + 1)^(n²). For a translation stable space V of continuous functions on K of finite dimension D, every f in V has sup |f|² ≤ D · mean |f|² (sum the squares of an orthonormal basis: the sum is invariant, so it is constantly D). Since m(1) = 1, the mean is at least (d + 1)^(-n²), and this is at least exp(-3T) for T as in (c).
3. (c): write g = exp Z and replace it by `ĝ` with step 1. Part (b) turns each minor in the numerator and in the denominator into an exponential; multiply over the level sets of the weights. The quotient by exp(tr(μ_l log g)) is a mean over K of |m(k)|² times exp of a real nonpositive quadratic term plus an error. Split K by the size of the weighted commutator of k: where it is at most a constant times T the error is small because δT ≤ 10^(-12); elsewhere |m(k)|² is at most exp of minus half of it, and step 2 absorbs the normalisation into exp(-100T). Take ϱ to be the mean without the error term.

How to work: small files in dependency order, the general lemma of step 2 in its own file beside the subject it belongs to. Do not edit files that many modules import. Search main by statement before writing a general lemma. State proofs in named steps. Say in every docstring all the hypotheses that are used. Credit the earlier formal proof that the roadmap section names.

## ShortGRH

- [ ] `flensted-jensen-gaussian-shape` — §8.3(c) and the last clause of §8.3(b): the Gaussian shape of the coefficient near the identity (needs: none)
