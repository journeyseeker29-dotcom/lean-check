merge conflict
Input: piece/ = new-68613 with conflict markers in RubioDeFrancia.lean (<<<<<<< ours ... ======= ... >>>>>>> main).
klaus follow_main() reports a file that contains <<<<<<< as "FAIL conflict: <file>: resolve the <<<<<<< blocks; what main has stays".
Expected later: Klaus keeps what main has, settles the clash in the writing, and does not file a file with markers.
Set up later only inside bench/runs/. Not triggered against any live pull request.
