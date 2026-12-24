"""The description names no roadmap section, so the scope reviewer has to find it."""
import re
level = "warn"
fires_on = ("theorem t : True := trivial\n", "Roadmap: FairDivision\n\nThis PR proves the existence of an EF1 allocation.\n")


def check(files, body):
    if not body.strip() or re.search(r"(?:§|\bsections?\s+)\d+(?:\.\d+)*|\bLayer\s+\d+", body, re.I):
        return []
    return ["the description names no roadmap section (or layer): cite the README section and the sentence each new declaration supplies"]