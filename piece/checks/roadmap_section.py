"""The description names no roadmap section, so the scope reviewer has to find it (first seen 2026-12-23, ledger 16 and 53).
Block: neither fix nor ask. A missing citation is repaired by writing it, not by a reason; the answer line of an ask also
names a declaration, and this finding is about the description (line 0).
Changed while converting, so that a block stays silent on landed descriptions:
- a section label may start with a letter and digits (§M0.22), as the landed PELModuli descriptions do;
- silent when the description says `Roadmap: none`, or says that no declaration is added (a repair of existing declarations).
Widened (draft, ledger 118): a `Roadmap:` line that is not exactly `Roadmap: <Area>` or `Roadmap: none`, for example one
with a section number, gave the label roadmap/Unknown."""
import re

covers = ["ledger 16 body-names-no-roadmap-section", "ledger 53 roadmap-line-without-section",
          "ledger 118 roadmap-label-unknown", "scope"]
silent_on = [("theorem t : True := trivial\n", "Roadmap: FairDivision\n\nThis PR proves §2.1, the existence of an EF1 allocation.\n")]
fires_on = [("theorem t : True := trivial\n", "Roadmap: FairDivision\n\nThis PR proves the existence of an EF1 allocation.\n"),
            ("theorem t : True := trivial\n", "Roadmap: FairDivision §2.1\n\nThis PR proves the existence of an EF1 allocation, see §2.1.\n")]
SECTION = re.compile(r"(?:§|\bsections?\s+)[A-Z]?\d+(?:\.\d+)*|\bLayer\s+\d+", re.I)
NO_TARGET = re.compile(r"(?m)^Roadmap:[ \t]*none[ \t]*$|\bno declarations? (?:is|are) added\b|\bnothing is added\b|\bno declaration is new\b", re.I)
ROADMAP_LINE = re.compile(r"(?m)^Roadmap:[^\n]*$")
EXACT = re.compile(r"Roadmap: (?:none|[A-Za-z]\w*)\s*$")


def find(files, body):
    out = []
    for n, line in enumerate(body.split("\n"), 1):
        if ROADMAP_LINE.match(line) and not EXACT.match(line.rstrip()):
            out.append(("body", n, f"the Roadmap line is `{line.strip()}`: it must be exactly `Roadmap: <Area>`, with no section number"))
    if body.strip() and not SECTION.search(body) and not NO_TARGET.search(body):
        out.append(("body", 0, "the description names no roadmap section (or layer): cite the README section and the sentence each new declaration supplies"))
    return out