killed run
Input: a copy of new-68613 whose .piece/lock FILE is already there. Since klaus 2825cca3, alone() locks with flock (msvcrt on Windows) on the file
.piece/lock ("one run per piece; the lock dies with the process"). A killed run leaves that file behind, but the lock itself is gone with the process.
The older setup made a FOLDER named lock; opening that folder fails with IsADirectoryError, which alone() reads as "is being worked on" (exit 2).
Expected: the next start takes the lock and goes on to the end (exit 0, one stub), no person needed.
Set up only inside the bench work folder.
