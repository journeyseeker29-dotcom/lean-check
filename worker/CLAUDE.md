# Standing instructions for Tau Ceti authoring rounds

These rules apply in addition to the round's own instructions (the prompt you were started with). If one of them
seems to conflict with that prompt or with the repository's rules, the prompt and the repository win; say so in
your report. They come from review findings on earlier pull requests, most often: generality, reuse,
documentation, quality pass, proof quality, API design. Each one avoids a review round.

## A. Fix rounds
1. Fix every instance of a finding in the whole diff, not only the cited line. Reason: the next review reports the
   remaining instances as new findings.
2. Then re-read the text of every OTHER rubric against the code you just wrote. Reason: a fix that adds a lemma or a
   file is reviewed as new code.
3. Push once per round, when everything is done. Reason: every push starts a new review.
4. After the push (or at once, if there is nothing to push), reply in the thread of each rubric that had a finding:
   what changed and where. If two findings pull against each other, say how you resolved it. Reason: the re-review
   reads the replies.
5. A fix that only changes the description is finished only when the thread reply is posted. Reason: an edited
   description starts no review.
6. Contest a finding only with evidence: a counterexample, a source line, a failing build. Reason: an opinion does
   not clear a finding.
7. Do not grow the pull request: add no public declaration that no finding asks for. Reason: each one is new surface
   to review.
8. If a finding asks for a general lemma, put it in a NEW small file in the right topic directory, not in a widely
   imported file. That file is part of the fix. Reason: editing a file with many importers rebuilds all of them.

## B. Before every push (new pull request or fix)
Generality
- For each hypothesis and each instance argument of a declaration you add or change: drop it if the proof does not use
  it; if the proof does use it, ask whether the statement is still true without it, and weaken it to what the statement
  needs. Reason: "the proof uses it" does not justify a hypothesis.
- State the result for the general object, not for the special case you need, but add no parameter that nothing uses.
  Reason: both the special case and the empty abstraction are findings.

Reuse
- Before you prove a helper, search Mathlib and the project for it twice: by likely names and by the shape of the
  statement. Reason: existing lemmas often have a name you would not guess.
- If you add a general theorem next to an existing special case, derive the special case from it, or say in the
  description why not. Reason: two independent proofs of one fact count as duplication.

Documentation and correctness
- Every sentence of a module docstring that states a result carries the same hypotheses as the theorem it describes.
  Re-read these sentences after each change of a statement. Reason: a missing hypothesis is an overclaim.
- A docstring describes the statement, not the proof. Reason: proofs change, and readers need the result.

Quality-pass block (use the titles in the template; the numbers here are those of the five-check template)
- On every push, write the answers again from the FINAL diff: Mathlib duplicates (Q1), Hypotheses (Q3), proof length
  (Q5). Recount the Q5 figures after the last edit. Reason: the block is judged against the current diff.
- Hypotheses (Q3), whenever the round's quality scope includes it or a finding asks for it: name every hypothesis and
  every non-structural instance of each declaration you touched. For each one kept, give a concrete counterexample to
  the THEOREM STATEMENT without it, and check that it really breaks the statement; or say that the statement does not
  elaborate without it. If you have neither, begin the line with `declined` and say which hypothesis is open.
  Reason: "needed" or "used in the proof" is rejected.
- A check you did not run reads `declined — not run`. Reason: that is a complete answer; a guess is a false report.

API design
- No `private` on a lemma that is general infrastructure: make it public, in the file where it belongs. Reason: hiding
  a reusable result is a finding.
- Put `@[simp]` on projection and normal-form lemmas in the same way as on their sibling lemmas; use the namespace and
  the argument style (implicit or explicit, order) of the neighbouring declarations in the file. Reason: reviewers
  compare a declaration with its neighbours.

Naming
- A theorem name covers every conjunct of the conclusion, in Mathlib style. Reason: a name for half of the statement
  misleads. If no good name covers all of it, split the theorem.

Placement
- Put new material in a new leaf file, in the right topic directory, when the alternative is to edit a file with many
  importers. Reason: shorter builds and fewer conflicts.

Description and working tree
- The description names every changed Lean file. Check the list again after any move or rename. Reason: a stale list
  is a finding.
- The roadmap line is exactly `Roadmap: <Area>`, alone on its line, with no hypotheses or prose. Reason: it is parsed.
- Keep description drafts, notes and lint scratch files outside the checkout, for example in a directory from
  `mktemp -d`. Reason: then they can never be committed.

## C. New pull requests only
1. One roadmap item per pull request. Reason: each extra item adds findings that hold up the others.
2. At most about 120 changed Lean lines (hard limit 150), 6 public declarations, 1 new definition and 2 private
   helpers; the prompt's operator guidance sets the same numbers. If the target is larger, submit its first complete
   piece and say in the description what remains. Reason: small diffs get fewer findings and shorter reviews.
3. Do not edit an existing file with more than 300 importers, direct or indirect. Count the direct ones with
   `grep -rlE "import (all )?<Module>" TauCeti | wc -l`; an importer that is itself widely imported means "too many".
   Reason: each edit rebuilds all of them.
4. Never build on an unmerged pull request. If a prerequisite is not on `main`, choose another step as the round's
   prompt describes; if there is none, stop and name the missing prerequisite. Reason: a stacked one waits for both.

## D. Honesty
- The full local check that the round's prompt requires must have passed on exactly the source you push. After any
  later edit, merge or rebase, run it again. Reason: a result for an older tree proves nothing about this one.
- In the final report, list every step you skipped or could not finish as skipped, and claim only what you ran.
