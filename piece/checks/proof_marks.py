"""Proof and file marks that the text alone decides (first seen 2026-12-23). Block: each one is repaired by editing the line.
One check for two classes:
- @[expose] without a comment saying which unfolding needs it (ledger 144);
- sorry, admit or sorryAx left in a file."""
import re

covers = ["proof-quality", "ledger 144 expose-without-reason"]
silent_on = [("@[expose] def f : Nat := 1  -- exposed: `decide` has to unfold it\n", "")]
fires_on = [("@[expose] def f : Nat := 1\n", ""),
            ("theorem t : True := by sorry\n", "")]
EXPOSE = re.compile(r"@\[[^\]]*\bexpose\b[^\]]*\]")
BAD = re.compile(r"(?<![\w'])(sorry|admit|sorryAx)(?![\w'])")


def find(files, body):
    out = []
    for name, text in files.items():
        lines = text.split("\n")
        code = re.sub(r"--[^\n]*", "", re.sub(r"/-.*?-/", lambda m: "\n" * m[0].count("\n"), text, flags=re.S)).split("\n")
        for n, l in enumerate(lines, 1):
            if EXPOSE.search(l):
                near = " ".join(lines[max(0, n - 3):n + 1])
                if "--" not in near and "/-" not in near:
                    out.append((name, n, "@[expose] without a comment saying which unfolding elsewhere needs it"))
        for n, l in enumerate(code, 1):
            for m in BAD.finditer(l):
                out.append((name, n, f"{m[1]} left in the file"))
    return out
