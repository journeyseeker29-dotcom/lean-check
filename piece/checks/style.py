"""The style faults that the project's own lint or a reviewer always finds: long line, blanks at the end, tab, `have _x` (first seen 2026-12-12).
Converted to the new form (draft). Neither fix nor ask, so it blocks: `have _x` needs a choice, so the whole check cannot be a fix,
and a question would let a long line or a tab through with a reason."""
import re

covers = ["ledger 68 full-build-red-on-line-length", "ledger 201 underscore-have-unused", "ledger 153 comment-line-over-100", "proof-quality"]
silent_on = [("theorem t : True := by\n  have h : 0 = 0 := rfl\n  trivial\n", "")]
fires_on = [("theorem t : True := by\n  have _h : 0 = 0 := rfl\n  trivial\n", "")]
LIMIT = 100                                              # as limits.line_length in gate-rules.json
ALONE = re.compile(r"(?:(?:[*+-]|\d+[.)])\s+)?[(\[]*(?:\{[^{}`]*\}|\$\$?)?(`+)(?:(?!\1).)+\1[\])}.,;:!?]*(?:\s*-/)?|\|.*\|")


def find(files, body):
    out = []
    for name, text in files.items():
        for n, l in enumerate(text.split("\n"), 1):
            if len(l) > LIMIT and "http" not in l and not re.match(r"(public )?import ", l) and not ALONE.fullmatch(l.strip()):
                out.append((name, n, f"{len(l)} characters, over {LIMIT}"))
            if l != l.rstrip(): out.append((name, n, "blanks at the end of the line"))
            if "\t" in l: out.append((name, n, "a tab"))
            if re.match(r"\s*(?:·\s*)?have _\w", l):
                out.append((name, n, "`have _name`: delete it, or give it a real name and say in a comment what uses it"))
    return out