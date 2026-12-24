"""A file mark that the text alone decides (first seen 2026-12-23). Block: it is repaired by editing the line.
- @[expose] without a comment saying which unfolding needs it (ledger 144).
Taken out: `sorry` left in a file. The compiler says it at each save and the writer cannot end with one; as a block here it
stopped the compiler at every save of a proof that was still open."""
import re

covers = ["proof-quality", "ledger 144 expose-without-reason"]
silent_on = [("@[expose] def f : Nat := 1  -- exposed: `decide` has to unfold it\n", ""),
             ("theorem t : True := by\n  sorry\n", "")]
fires_on = [("@[expose] def f : Nat := 1\n", "")]
EXPOSE = re.compile(r"@\[[^\]]*\bexpose\b[^\]]*\]")


def find(files, body):
    out = []
    for name, text in files.items():
        lines = text.split("\n")
        for n, l in enumerate(lines, 1):
            if EXPOSE.search(l):
                near = " ".join(lines[max(0, n - 3):n + 1])
                if "--" not in near and "/-" not in near:
                    out.append((name, n, "@[expose] without a comment saying which unfolding elsewhere needs it"))
    return out
