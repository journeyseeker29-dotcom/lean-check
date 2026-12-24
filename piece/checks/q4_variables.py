"""Q4 names an instance as declared by a theorem itself although it comes from a `variable` line (first seen 2026-12-24)."""
import re
level = "warn"
fires_on = ("section S\nend S\nvariable [NormedAlgebra ℝ 𝕜] {d : ℝ}\n\ntheorem t (h : 0 ≤ d) : True := trivial\n",
            "- Q4 Section variables: checked — the third theorem declares `NormedAlgebra ℝ 𝕜` itself.\n")


def check(files, body):
    q4 = next((l for l in body.split("\n") if l.startswith("- Q4")), "")
    vars_ = " ".join(l for t in files.values() for l in re.findall(r"(?m)^variable.*(?:\n  .*)*", t))
    out = []
    for part in re.split(r"[;.] ", q4):
        if re.search(r"\b(itself|themselves)\b", part):
            out += [f"Q4 says a theorem declares `{n}` itself, but a `variable` line has it" for n in re.findall(r"`\[?([^`\]]+)\]?`", part) if n in vars_]
    return out
