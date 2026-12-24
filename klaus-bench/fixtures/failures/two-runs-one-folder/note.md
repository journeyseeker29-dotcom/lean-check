two runs on one folder
Input: one copy of new-68613 in bench/runs/. Later, start the bench run twice on it at the same moment.
Expected later: one run takes the .piece/lock folder and works; the other stops and says the piece is being worked on. No two writers in one folder,
and no two filings.
Set up later only inside bench/runs/.
