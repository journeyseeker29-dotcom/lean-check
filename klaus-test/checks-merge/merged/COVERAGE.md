# Checks coverage: ledger rows and PLAN lines (draft, 2026-12-24, scope of 16:01 EET)

Draft only. Nothing is installed, Klaus stays off.
Sources: ledger.jsonl, 251 rows (last row 251, numeric-projection), and PLAN.md v2.19.

A check here sees only the files of the piece and its description (find(files, body)). It does not see the diff, main,
Mathlib, the roadmap, open pull requests or GitHub. So a row is "decidable" below only when the text of the files or the
description decides it. A row that a program can decide only with the repository or with GitHub is listed as
"needs more than the text", with the tool that already does it when there is one.

## Checks in the draft folder: 12

| check | kind | ledger rows | PLAN lines |
|---|---|---|---|
| api_private_lemma | ask | 56, 114, 162, 163, 222, 225 | 1.5 (private lemma about general notions public) |
| description_form (new) | ask | 44, 59, 126 (line numbers in a roadmap citation), 217 (contested) | writer check 4 (Q3 reasons) |
| documentation_proof_words | block | 215, 221 | writer check 5 (docstring says what the statement gives) |
| generality_hypotheses (new) | ask | 18, 29, 83, 198, 203 | writer check 6 (weakest hypothesis) |
| linear_order | ask | 105 | writer check 6 |
| measurable_set | note | 29 | writer check 6 |
| naming (new) | ask | 109, 248 | - |
| predicate_api | ask | 73, 86, 104, 108, 119, 127, 218 (partly: a new predicate with only its unfolding lacks its _def/_iff lemma); new function def without its basic lemmas | N (a new definition comes with an instance or a use), writer check 2, writer check 10 |
| proof_marks (new) | block | 144; also sorry, admit or sorryAx left in a file | - |
| q4_variables | block | 123, 214 | writer check 7 (Q4 from the final file) |
| roadmap_section | block | 16, 53, 118 | - |
| style | block | 68, 153, 201 | N (line length 100) |

Earlier decisions kept: the PC versions of linear_order, predicate_api, q4_variables, roadmap_section, style;
predicate_api asks, never blocks; q5_length out; measurable_set kept, because the ledger gives no retirement reason.

Rows covered: 36 of 251, plus the proposed check 'new function def without its basic lemmas', merged into predicate_api (some only partly: 126, 217, 218).

## Ledger rows that cannot be checked from the text, with the reason

### Needs judgement, a library search or the meaning of the text (not decidable by a program from the text)
- reuse of existing lemmas, inline re-proofs, copies: 10, 13, 19, 20, 31, 35, 49, 52, 54, 74, 80, 84, 96, 106, 111, 112, 115, 125, 152, 161, 164, 166, 169, 171, 174, 189, 205, 230, 235
- generality that needs the proof: 24, 41, 110, 116, 145, 147, 159, 160, 232
- placement of a lemma: 21, 100, 139, 150, 154, 168, 187, 194
- docstring, header and summary meaning: 9, 14, 40, 94, 101, 131, 134, 135, 136, 137, 141, 156, 158, 176, 188, 190, 216, 226
- Q3 content, whether a counterexample refutes: 15, 38, 58, 117 (see below), 209, 219, 227
- names that need the meaning: 120, 133, 207, 210 (_of_ suffix: a text rule hits 6 of 10 landed pull requests)
- scope and roadmap meaning: 206, 212, 223, 243
- attribution: 92, 170, 175
- API design needing meaning: 12, 47, 98, 149, 178, 183, 195
- long rw chains, tried and dropped as noisy earlier: 51, 151
- exact line count in Q5, check retired: 107
- correctness of a proof step: 46, 50, 93, 97, 148, 179, 233, 247 (a general fact proved inline by a case split: needs to see that the fact stands alone)
- other: 23 (description against an older diff; bodynames partly), 45, 70, 78, 79, 122, 196

### Needs more than the text: repository, diff, roadmap or GitHub (a program can decide some of these, but not a check of files and body)
- namespace of the first explicit argument: 30, 99, 140, 155, 165, 167, 184, 202. nscheck does it with the diff and Mathlib. A text copy without Mathlib asked about 6 of 10 landed pull requests, so it is not added.
- numeric projection x.1 or x.2 on a Subtype (251): needs the type. A text rule hits 5 of 10 landed pull requests (projections of iff lemmas, products). The compiler and its style linter decide it.
- redundant imports, stale imports, public import: 48, 77, 138, 234. redundant_imports.py does it; only public import passes a change on.
- size, dependants, hot files: 2, 3, 11, 36, 65, 130, 231. The size check does it; dependant counts should use rebuilt.py logic (only public import passes a change on).
- module deleted or renamed, file placement by name: 27, 85, 88, 146, 199
- Q3 coverage of names and instances: 39, 43, 57, 81, 87, 121. q3cover does it with the diff.
- description names not on main: 62. bodynames.
- deprecated names: 172. The build reports them.

### Process, dispatch, status, tools, resources: not about a piece's files or description
1, 4, 5, 6, 7, 8, 17, 22, 25, 26, 28, 32, 33, 34, 37, 42, 55, 60, 61, 63, 64, 66, 67, 69, 71, 72, 75, 76, 82, 89, 90, 91, 95, 102, 103, 113, 124, 128, 129, 132, 142, 143, 157, 173, 177, 180, 181, 182, 185, 186, 191, 192, 193, 197, 200, 204, 208, 211, 213, 220, 224, 228, 229, 236, 237, 238, 239, 240, 242, 244, 245, 246, 249, 250.
These belong to the conductor, the sender and the watchers, not to checks/.

Also not covered: 117 (declined inside a Q3 line) and 241 (second Q3 line): landed descriptions do both, so a check would ask about pull requests that passed.

## PLAN lines
Decided by a check: line length 100 (style); writer checks 2, 4, 5, 6, 7, 10 as in the table; 1.5 private general lemmas (api_private_lemma).
Needs the diff or repository: size caps 120/150/160, at most 3 public theorems and 0 new definitions (size check); placement limit 3,600 modules (rebuilt.py logic); never delete or rename a module; imports (redundant_imports).
Process, not a check of a piece: all of section 0, 1.1-1.4, 1.6-1.8, section F, section 3.

## New function definition without its basic lemmas (proposed 16:13 EET, agreed 16:14 EET)
Merged into predicate_api, with ledger 104 and 108: one reading of a new public def that takes a function lists the
candidates: a simp normal form, the value at zero or on the empty set, add/sub/smul/neg of the function argument,
congruence (almost everywhere), monotonicity, and the value outside the set when a binder is a set.
Each candidate is answered by a lemma name, by "already follows by simp from <lemma>", or by "false / not useful, because ...".
A candidate covered by a lemma of the files is not listed. The candidates are asks, so predicate_api still never blocks;
an unanswered ask stays open, which stops a first filing. One answer line in steps.md answers all candidates of one def,
because the loader keys answers by check and declaration.
Test: the dyadic maximal function piece at 9fda48b8 is flagged for monotonicity, a.e. congruence and simp normal forms
(5 candidates); with an answer line it passes; at its later head, after the lemmas were added, no candidate is listed.
