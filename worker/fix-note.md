# One rule for fix rounds

It adds to the round's own instructions; if they conflict, the round's instructions win.

A helper lemma that you make public must be more than a composition of one or two existing lemmas, be stated in its
most general form, and stand in the file of its general notion. Otherwise inline it in the proof that uses it.

Long commands: in the shell call set block_until_ms (or timeout, whichever your shell tool has) to 900000 for lake build (1200000 for fresh-check.sh), so that the call waits for the command to finish. A shell call that ends early leaves the build killed or moved to the background, and a restarted build starts again from the beginning; never poll a running build, and never kill one to restart it. For the final verification of the worker (the long command that starts with set -o pipefail and runs tauceti-local-checks verify from tauceti_worker, or tauceti-verify, taking 10-30 min), set block_until_ms (or timeout, whichever your shell tool has) to 2400000; if it returned early, wait for the running one, never start a second.
