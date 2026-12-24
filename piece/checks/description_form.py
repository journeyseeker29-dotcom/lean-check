"""Description faults that the text alone decides (first seen 2026-12-23). Judgement: one question per line. Ask, never block.
One check for several classes:
- Q3 keeps a hypothesis "because the proof uses" it, or gives a mechanism instead of a counterexample (ledger 44, 59);
- Q3 keeps a hypothesis that the same line calls probably unneeded (ledger 232);
- a status word that the description itself contradicts: "checked" beside "declined - not run" (ledger 217, contested);
- a roadmap citation that gives only line numbers of the roadmap file and no section (ledger 126).
Not asked about, because landed descriptions do it: two Q3 lines (ledger 241), "declined" inside a Q3 line (ledger 117),
and exact line counts of proofs (ledger 107, 126; q5_length was retired for that)."""
import re

ask = "description: rewrite the line, or answer in steps.md"   # may ask, never block
covers = ["quality-pass", "ledger 44 mechanism-instead-of-counterexample",
          "ledger 59 q3-counterexample-does-not-falsify-statement",
          "ledger 126 false-counterexample", "ledger 217 refuted-status-first", "ledger 232 superfluous-hypothesis-admitted"]
silent_on = [("theorem t : True := trivial\n", "- Q3 Hypotheses: declined - not run.\n\nSee the roadmap README.md, §2.1, lines 10-12.\n")]
fires_on = [("theorem t : True := trivial\n", "- Q3 Hypotheses: checked - h is kept because the proof uses it.\n"),
            ("theorem t : True := trivial\n", "- Q3 Hypotheses: checked - `t` keeps `hb`, which is probably not needed.\n"),
            ("theorem t : True := trivial\n", "Roadmap: Area\n\nSee the roadmap README.md, lines 1066-1068.\n")]
QLINE = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*)?Q([1-5])\b")
REASON = re.compile(r"the proof uses|is needed for the proof|the approximation is proved for|because the proof|by the proof", re.I)
DOUBT = re.compile(r"probably (?:not needed|unneeded|unnecessary|superfluous)|(?:may|might|could) (?:well )?be (?:unneeded|unnecessary|superfluous|dropped)|might not be needed", re.I)
ROADMAP_LINES = re.compile(r"\bRoadmap/|\bREADME\.md\b", re.I)
LINENO = re.compile(r"\blines?\s+\d+", re.I)


def find(files, body):
    out, lines = [], body.split("\n")
    qs = [(n, QLINE.match(l)[1], l) for n, l in enumerate(lines, 1) if QLINE.match(l)]
    for n, q, l in qs:
        if q != "3": continue
        status = (l.partition(": ")[2] if ": " in l else l).lstrip(" *-").lower()
        mm = REASON.search(l)
        if mm and "declined" not in l.lower():
            out.append(("body", n, f"Q3 keeps a hypothesis because '{mm[0]}': give a counterexample to the statement without it, or begin 'declined'"))
        dd = DOUBT.search(l)
        if dd:
            out.append(("body", n, f"Q3 itself says '{dd[0]}': drop the hypothesis and compile, or give the counterexample that needs it"))
        if status.startswith("checked") and re.search(r"declined\s*[-\u2014]?\s*not run", l, re.I):
            out.append(("body", n, "Q3 says 'checked' and 'declined - not run': a check that was not run is 'declined - not run'"))
    for n, l in enumerate(lines, 1):
        if ROADMAP_LINES.search(l) and "§" not in body:   # landed descriptions give lines beside the section
            for mm in LINENO.finditer(l):
                out.append(("body", n, f"the roadmap citation gives '{mm[0]}': cite the section, not line numbers, which move"))
    return out
