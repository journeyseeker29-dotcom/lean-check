"""Q4 names an instance as declared by a theorem itself although it comes from a `variable` line (first seen 2026-12-24).
Converted to the new form (draft). Note before (old level warn); now neither fix nor ask, so it blocks.
Widened (draft, ledger 123): Q4 still named a class that a later generality change had removed. Every capitalised name in
backticks in the Q4 line must occur in the files."""
import re

covers = ["ledger 214 q4-stale-after-restructure", "ledger 123 stale-q4", "quality-pass"]
silent_on = [("theorem t : True := trivial\n", "- Q4 Generality: checked - the file has no variable line.\n")]
fires_on = [("section S\nend S\nvariable [NormedAlgebra ℝ 𝕜] {d : ℝ}\n\ntheorem t (h : 0 ≤ d) : True := trivial\n",
             "- Q4 Section variables: checked — the third theorem declares `NormedAlgebra ℝ 𝕜` itself.\n"),
            ("variable {R : Type*} [CommRing R]\n\ntheorem t (h : (0 : R) ≤ 0) : True := trivial\n",
             "- Q4 Section variables: checked — the theorem uses `[CommRing R]` from the variable line; `NormedAddCommGroup E` is not used.\n")]


def find(files, body):
    q4 = next((l for l in body.split("\n") if l.startswith("- Q4")), "")
    allt = "\n".join(files.values())
    vars_ = " ".join(l for t in files.values() for l in re.findall(r"(?m)^variable.*(?:\n  .*)*", t))
    out = []
    for part in re.split(r"[;.] ", q4):
        if re.search(r"\b(itself|themselves)\b", part):
            out += [("body", 0, f"Q4 says a theorem declares `{n}` itself, but a `variable` line has it")
                    for n in re.findall(r"`\[?([^`\]]+)\]?`", part) if n in vars_]
    seen = set()
    for span in re.findall(r"`([^`]+)`", q4):
        for x in re.findall(r"[A-Za-z_][\w'.]*", span):
            base = x.split(".")[-1].rstrip("'")
            if len(base) > 2 and base[0].isupper() and base not in seen and not re.search(r"\b" + re.escape(base) + r"\b", allt):
                seen.add(base)
                out.append(("body", 0, f"Q4 names `{x}`, which is not in the files: Q4 may be stale after a binder change"))
    return out