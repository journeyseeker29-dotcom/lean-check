# Merged checks folder (draft, 2026-12-24, updated for the decisions of 15:09 EET)

Draft only. Nothing is installed. It goes into lean-check piece/checks/ only after both bots have read it.
lean-check (journeyseeker29-dotcom/lean-check) is PUBLIC, so every text here is written for public reading.

## Decisions of 15:09 EET

1. The five checks that differ between the PC folder and lean-check (linear_order, predicate_api, q4_variables,
   roadmap_section, style): the PC versions are kept. Confirmed: each file here is the PC copy tools/checks/<name>.py,
   apart from the docstring cleanups listed below and, in q4_variables, the restored character U+1D55C.
2. predicate_api may ask, never block. It already had `ask`, so lessons.py reads it as an ask. `level = "ask"` is now
   written in the file as well. The test asserts that its kind is ask, that its level is ask, and that every one of its
   findings is shown to the writer as ASK, never FAIL.
3. q5_length: taken out. It is retired on the PC (tools/retired/q5_length.py), and the landed selftest counted it bad
   (hits on 2 of 4 landed pull requests).
4. measurable_set: kept. Looked again in ledger.jsonl, ledger-map.md and mistakes-log.md: none of them says that it was
   retired, or why. It is not in tools/checks (only a stale __pycache__ .pyc) and not in tools/retired. Ledger row 29
   (MeasurableSet where NullMeasurableSet is enough) is still open, and ledger-map.md lists it as covered by no check.
   A drop reason exists only in a message of 12:55 EET: it also matched MeasurableSet[filtration] hypotheses. That is not
   in the ledger, so it does not meet the condition for leaving it out. It stays in the old form, as a note (level warn).
5. This README.

## What is in the folder now: 8 checks

| file | taken from | form | kind in lessons.py |
|---|---|---|---|
| api_private_lemma.py | PC tools/checks | new (find) | ask |
| documentation_proof_words.py | PC tools/checks | new (find) | block |
| linear_order.py | PC tools/checks | new (find) | ask |
| predicate_api.py | PC tools/checks (widened) | new (find), level = "ask" | ask |
| q4_variables.py | PC tools/checks (widened) | new (find) | block |
| roadmap_section.py | PC tools/checks (widened) | new (find) | block |
| style.py | PC tools/checks | new (find) | block |
| measurable_set.py | lean-check main piece/checks (64023771), byte for byte | old (check, level warn) | note |

Before this update the folder had 9 checks. q5_length.py (lean-check main piece/checks, old form, level warn, note) is removed.

The five checks that are in both places (linear_order, predicate_api, q4_variables, roadmap_section, style) are NOT the same
in both places. The PC copies are the later ones: converted to the new form, and predicate_api, q4_variables and
roadmap_section widened. Against lean-check as it is today this changes behaviour: those five are notes there (level warn)
and asks or blocks here, and the three widened ones find more. Run 51590762035, 39 texts: different hits on predicate_api 12,
roadmap_section 5, q4_variables 2, linear_order 0, style 0.

measurable_set.py stays in the old form on purpose. lessons.py reads the old form, and a conversion to find()
without ask would turn this note into a block.

Not included: q5_length.py (retired, see decision 3); generality_hypotheses.py and quality_pass_q3_reason.py (only in
tmp-nb349/draft-checks; not installed on purpose, see the messages of 11:43Z).

## Text changes for a public repository (docstrings only, no code)

- api_private_lemma.py, documentation_proof_words.py: a name at the start of the docstring removed.
- linear_order.py, predicate_api.py: a pull request number removed from the docstring.
- q4_variables.py: in its first fires_on example the PC copy has the literal text U0001d55c where the lean-check copy has the
  character U+1D55C. Put back, as in lean-check. The example fires the same way either way.

## Test

Branch checks-merge-draft of lean-check (from main 64023771), not main. It holds
klaus-test/test_checks_merged.py and klaus-test/checks-merge/{merged,pc,gh}. The pc copies there have the same docstring
cleanups, which do not change behaviour. The gh copies still hold q5_length, as lean-check main does.

After the update of 15:09 EET the test also checks: the merged folder is the union of both places except q5_length;
q5_length is out; measurable_set is in; predicate_api is an ask and never blocks.

- Run 51590762035 (try.yml, test_checks_merged.py, head 4a895a2b, before this update): success, RESULT PASS, 9 checks.
  - All 9 checks loaded; the folder was the union of both places.
  - Each merged check gave the same hits and the same kind as the copy it was taken from, on 35 fires_on examples and
    4 landed Tau Ceti pull requests.
  - lessons.py selftest of the merged folder without a landed list: 0 bad.
  - Public-text scan of all 9 files: clean.
- Informational, same run: lessons.py selftest with those 4 landed pull requests counts raw hits (lines unchanged on main are
  not dropped, and these are not the ten landed pull requests of landed.json): merged 2 bad (predicate_api, ask, 3 of 4;
  q5_length, note, 2 of 4), PC folder 1 bad, lean-check as it is 3 bad.
- Run 51596098485 (try.yml, test_checks_merged.py, head e17732ab, after this update): success, RESULT PASS, 8 checks.
  - The merged folder is the union of both places except q5_length; q5_length is out; measurable_set is in.
  - predicate_api: kind ask, level ask; all 82 of its findings on its examples and the landed pull requests are shown as ASK,
    none as FAIL.
  - Each merged check gives the same hits and the same kind as the copy it was taken from, on 34 fires_on examples and
    4 landed pull requests.
  - lessons.py selftest of the merged folder without a landed list: 0 bad. Public-text scan of all 8 files: clean.
  - Informational: with the 4 landed pull requests, merged 1 bad (predicate_api, ask, 3 of 4), PC folder 1 bad,
    lean-check as it is 3 bad.
- Earlier runs 51590193249 and 51590574768 failed only through faults in the test itself (it read a __pycache__ folder;
  its text scan took the word "users" for a path). The checks were not changed between the runs.

## Update of 16:01 EET: a check for every ledger row and PLAN line a program can decide

Four checks added, each for several classes: description_form (ask), generality_hypotheses (ask), naming (ask),
proof_marks (block). The folder now has 12 checks. Which ledger row and PLAN line each check covers, and the list of
rows that cannot be checked with the reason, are in COVERAGE.md beside this file. 36 of 251 ledger rows are covered.

Tried and not added, because landed pull requests are hit too often:
- numeric projection .1/.2 (ledger 251): needs the type; a text rule hits 5 of 10 landed pull requests.
- namespace of the first explicit argument (ledger 30, 99, 140, 155, 165, 167, 184, 202): without Mathlib it hits 6 of 10.
- a second Q3 line (241), declined inside a Q3 line (117), exact line counts (107, 126): landed descriptions do these.

predicate_api widened: a new function def is asked for its basic lemmas (candidates answered by a lemma name, 'follows by simp', or a reason). See COVERAGE.md.
