killed run
Input: a copy of new-68613 whose .piece/lock folder is already there (klaus work() makes that folder as its lock and removes it at the end;
a killed run leaves it).
Expected later, as klaus.py is written today: the next start stops with "is being worked on (or was killed: remove ...)". Wanted: the lock carries
the run id and is taken over when that run is gone, so a restart needs no person.
Set up later only inside bench/runs/.
