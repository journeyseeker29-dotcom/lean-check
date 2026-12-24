"""A description gives the exact length of a proof or a file: it is wrong after the next edit (first seen 2026-12-14)."""
import re
level = "warn"
fires_on = ("theorem t : True := trivial\n", "- Q5 Proofs of at most 50 lines: checked — the only proof has 5 lines.\n")


def check(files, body):
    q5 = next((l for l in body.split("\n") if l.startswith("- Q5")), "").partition(": ")[2]
    return [f"Q5 gives an exact number of lines (`{m}`): say only that every proof is shorter than 50 lines"
            for m in re.findall(r"\b\d+ lines?\b", q5) if m != "50 lines"]
