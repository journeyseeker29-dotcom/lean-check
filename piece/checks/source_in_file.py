"""The description names a source (a `Reference:` line, an arXiv number) or says what the piece is for, and no file of the
piece says it: header and description then tell two stories, and the attribution and documentation reviewers find it
(first seen 2026-12-24). One check for both:
- a source of the description whose first author (or arXiv number) stands in no file is added to the `## References` section
  of the first file's header, as the description gives it, in lines of at most 100 characters. That is the repair; it
  never touches a statement or the description. Without a module header the hit stays;
- a purpose ("towards ...", "needed for ...", "used in ...") whose named target stands in no file is a question: say it in
  the header, or answer in steps.md (the answer line names `description`).
- a model: "follows `X`", "generalises `X`", "modelled on `X`", "adapted from `X`" in the description, and no file names X
  (ledger 92, 170): the same question, the credit belongs into the docstring.
A target is a name in backticks, or a capitalised word of five letters or more after the purpose word. May ask, never block."""
import re

ask = "description and header: is the purpose of the piece said in the file's header?"   # may ask, never block
covers = ["attribution", "documentation", "ledger 260 source-not-in-references", "ledger 261 purpose-missing",
          "ledger 92 generalised-proof-source-theorem-not-credited", "ledger 170 model-proof-unnamed"]
silent_on = [("/-!\n# Regularisation\n\n## References\n\n* L. Hörmander, *The Analysis of Linear Partial Differential Operators I*, §7.1.\n-/\n\ntheorem t : True := trivial\n",
             "Roadmap: Area\n\nReference: L. Hörmander, *The Analysis of Linear Partial Differential Operators I*, §7.1.\n"),
             ("/-!\n# Dyadic cubes\n\nCovering lemmas for dyadic cubes, as the Whitney decomposition needs them.\n-/\n\ntheorem t : True := trivial\n",
              "Roadmap: Area\n\nThis is the first step towards the Whitney decomposition.\n"),
             ("theorem t : True := trivial\n", "Roadmap: Area\n\nThis PR proves §2.1.\n"),
             ("/-- Follows `Foo.bar_of_baz`. -/\ntheorem t : True := trivial\n", "Roadmap: Area\n\nThe proof follows `Foo.bar_of_baz` with the measure restricted.\n")]
fires_on = [("/-!\n# Regularisation\n\n## References\n\n* L. Hörmander, *The Analysis of Linear Partial Differential Operators I*, §7.1.\n-/\n\ntheorem t : True := trivial\n",
             "Roadmap: Area\n\nReference: E. M. Stein, *Harmonic Analysis*, Princeton University Press, 1993, Ch. VII.\n"),
            ("/-!\n# Dyadic cubes\n\nCovering lemmas for dyadic cubes.\n-/\n\ntheorem t : True := trivial\n",
             "Roadmap: Area\n\nThis is the first step towards the Whitney decomposition.\n"),
            ("theorem t : True := trivial\n", "Roadmap: Area\n\nThe proof follows `Foo.bar_of_baz` with the measure restricted.\n")]
SOURCE = re.compile(r"(?i)^[ \t]*(?:[-*][ \t]*)?(?:\*\*)?(?:references?|sources?)(?:\*\*)?[ \t]*:[ \t]*(?:\*\*)?[ \t]*(\S.*)$")
ARXIV = re.compile(r"(?i)arxiv[: ]{0,2}(\d{4}\.\d{4,5})")
NAME = re.compile(r"\b[A-Z\u00c0-\u00de][^\W\d_]{2,}")
SKIP = {"The", "See", "Chapter", "Section", "Theorem", "Lemma", "Proposition", "Mathlib", "None", "Roadmap", "Layer", "Reference"}
PURPOSE = re.compile(r"(?i)\b(?:towards|needed for|needed by|used in|used by|a step to|in preparation for|prerequisite for)\b([^.\n]*)")
MODEL = re.compile(r"(?i)\b(?:follows(?: the (?:proof|construction|argument) of)?|generali[sz]es|modelled on|adapted from) `([^`]+)`")


def names(text): return [x for x in NAME.findall(text) if x not in SKIP and not x.isupper()]


def sources(body):
    out = []
    for l in body.split("\n"):
        m = SOURCE.match(l)
        if m and not re.match(r"(?i)(?:none|n/a|no )", m[1]):
            a = ARXIV.search(m[1])
            key = a[1] if a else (names(m[1]) or [""])[0]
            if key: out.append((key, m[1].strip()))
    return out


def wrap(s, width=100):
    out, line = [], ""
    for w in s.split(" "):
        if line and len(line) + 1 + len(w) > width: out.append(line); line = "  " + w
        else: line = (line + " " + w) if line else w
    return "\n".join(out + [line])


def find(files, body):
    out, allt, first = [], "\n".join(files.values()), next(iter(files), "body")
    for key, text in sources(body):
        if key not in allt:
            out.append((first, 0, f"the description names the source '{text[:90]}' and no file of the piece names {key}: "
                        "add it to the `## References` section of the header"))
    low = allt.lower()
    for n, l in enumerate(body.split("\n"), 1):
        for m in PURPOSE.finditer(l):
            targets = re.findall(r"`([^`]+)`", m[1]) or [x for x in names(m[1]) if len(x) >= 5]
            if targets and not any(t.lower() in low for t in targets):
                out.append(("body", n, f"the description says what the piece is for ('{m[0].strip()[:90]}') and no file says it: "
                            f"name {targets[0]} in the module header"))
        for m in MODEL.finditer(l):
            if m[1].lower() not in low:
                out.append(("body", n, f"the description says the piece {m[0]} and no file names it: credit it in the docstring of what follows it"))
    return out


def fix(files, body):
    first = next(iter(files), None)
    for key, text in sources(body):
        if first is None or key in "\n".join(files.values()): continue
        t = files[first]; h = re.search(r"(?s)/-!.*?-/", t)
        if not h: continue
        head, item = h[0], wrap("* " + text)
        r = re.search(r"(?m)^#+ References[ \t]*$", head)
        if r:
            rest = head[r.end():]; stop = re.search(r"(?m)^(?:#|-/)", rest)   # the next section, or the end of the header
            if not stop: continue
            sec = rest[:stop.start()].rstrip("\n")
            new = head[:r.end()] + sec + "\n" + item + rest[len(sec):]
        else:
            new = head[:-2].rstrip() + "\n\n## References\n\n" + item + "\n-/"
        files[first] = t[:h.start()] + new + t[h.end():]
    return files, body
