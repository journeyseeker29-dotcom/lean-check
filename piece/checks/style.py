"""The style faults that the project's own lint or a reviewer always finds: long line, blanks at the end, tab, `have _x` (first seen 2026-12-12)."""
import re
level = "warn"
fires_on = ("theorem t : True := by\n  have _h : 0 = 0 := rfl\n  trivial\n", "")
LIMIT = 100                                              # as limits.line_length in gate-rules.json
ALONE = re.compile(r"(?:(?:[*+-]|\d+[.)])\s+)?[(\[]*(?:\{[^{}`]*\}|\$\$?)?(`+)(?:(?!\1).)+\1[\])}.,;:!?]*(?:\s*-/)?|\|.*\|")


def check(files, body):
    out = []
    for name, text in files.items():
        for n, l in enumerate(text.split("\n"), 1):
            at = f"{name}:{n}: "
            if len(l) > LIMIT and "http" not in l and not re.match(r"(public )?import ", l) and not ALONE.fullmatch(l.strip()):
                out.append(f"{at}{len(l)} characters, over {LIMIT}")
            if l != l.rstrip(): out.append(at + "blanks at the end of the line")
            if "\t" in l: out.append(at + "a tab")
            if re.match(r"\s*(?:·\s*)?have _\w", l): out.append(at + "`have _name`: delete it, or give it a real name and say in a comment what uses it")
    return out
