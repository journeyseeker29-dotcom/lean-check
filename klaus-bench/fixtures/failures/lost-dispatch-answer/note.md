a dispatch whose answer was lost
Input: a copy of new-68613. The made-up GitHub carries out the first dispatch of piece.yml (the writing run exists) but gh fails without the run link,
as when the connection drops after GitHub accepted the dispatch.
Expected: the writing that was started is found again by its sha (in the same run, or by the same command started again, which the bench does when
kklaus stopped), it is not dispatched a second time, and the piece goes on to its end (exit 0, one stub). Exactly one dispatch.
