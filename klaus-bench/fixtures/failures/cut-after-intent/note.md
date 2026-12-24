a run cut off after "intent written"
Input: a copy of new-68613. The intent is prover's record of the writing (state "prove": key, sha, branch), saved before the dispatch of piece.yml.
The made-up GitHub holds the dispatch back (logged as held, not carried out). When the intent is in state.json and the dispatch is held, klaus and its
children are killed. Then the same command is started again, and dispatches are carried out normally.
Expected: the restart starts the writing once, and the piece goes on to its end (exit 0, one stub). Known from reading prover.py: the restart finds
state "prove" with the same key and not fetched, so it does not dispatch, looks for the run, and stops with "the writing run is not in the list yet"
(exit 2). If so, this case fails until that is fixed.
