# GRH, one section
<!-- tauceti-targets:v1 -->
<!-- fingerprint-rule: 1 -->

Goal: the generalized Riemann hypothesis for Dirichlet L-functions along the roadmap family ShortGRH (goal GRH of the roadmap repository). The item below is a section of ShortGRH/HolomorphicDiscreteSeriesOfUnitaryGroups/README.md whose results rest only on Mathlib and on what is on main. Prove all its parts (a) to (d) at their full strength, in one pull request. Follow the roadmap; results may be generalised and proved by other routes, and the formal Lean proof is not to be copied.

The definitions of §4.1 (`flenstedJensenIntegral`, `flenstedJensen`, `lowestKType`, `casimirValue`) and the results of §4.2, §4.3 (c), §4.5 (a) and §5.1 (c) that the method uses are on main, and so are the helper files for the analyticity of the integral and for the Casimir operator by right derivatives. A general lemma that is needed on the way belongs in the general file of its subject, public, not private in the file of this section.

## ShortGRH
- [ ] `HolomorphicDiscreteSeriesOfUnitaryGroups.5.2` — §5.2 Independence of the splitting, analyticity and the Casimir eigenvalue (fp: b8854a50626e; needs: none)
