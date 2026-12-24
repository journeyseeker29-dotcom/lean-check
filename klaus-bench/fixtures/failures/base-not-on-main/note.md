base not on main
Input: piece/ = new-68613 with its "base" file set to 403b9f8becff9fa25a97801cedf072212e5ae165, the head of #68613 itself, which is not on main
(checked with git merge-base --is-ancestor against origin/main when the bench was made). No waits-for file.
Expected later: klaus refuses: "is written on unmerged work: a new piece needs main only" (exit 1). Nothing is filed.
Set up later only inside bench/runs/.
