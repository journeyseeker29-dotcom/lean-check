#!/usr/bin/env python3
"""targets.py: a short list of roadmap targets drawn AT RANDOM, for a proof worker. No AI.

  targets.py <roadmap folder> [--count N] [--seed S]

<roadmap folder> is the folder TauCetiRoadmap/ with one folder per roadmap. Drawn are layers which the project's own status record
(STATUS.md, `tauceti-coverage`) calls partial, or untouched after a layer that is done or partial (so that groundwork is there), of
roadmaps with `core = true`, each roadmap at most once, every one equally likely. The worker takes the hardest result of the
list that it can prove (owner, 31 Dec: hard proofs). Left out: roadmaps with a valid claim, with an intention assigned to somebody, those
in SKIP (other workers have parts of them), and layers whose record itself says that they are blocked. For each one it prints
what remains, the open pull requests of that roadmap on both servers and where the layer stands in the README; for the first
three also the text. A source that cannot be read is named: then the worker checks that by hand. The list replaces the
search for a target, NOT the conditions: what a target needs must be on main, and `taken.py ask` is asked before the claim.
Texts of others are only printed, never run. Standard library only.
"""
import glob, json, os, random, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import taken as T  # noqa: E402

SKIP = {"CrystallineRepresentationsAndKisinModules", "CohomologyOfFunctorsOnTestRings", "WeilRepresentationsOnBanachSpacesOfData",
        "PairsOfFramesAtOnePlace", "AbelianSchemesWithThetaStructuresAndTheirCohomology", "PadicComparisonForFunctorCohomology",
        "CompositeThetaLiftsAndShortForms", "IdelicReciprocityCountsAndCyclotomicClassGroups"}
BLOCKED = re.compile(r"\bblocked\b|\bwaits? (for|on)\b|\bneeds? the parent", re.I)
FULL, TEXT = 3, 3500


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def layers(root):
    "every open layer of every core roadmap: (folder, name, layer id, state, remaining)"
    out = []
    for meta in sorted(glob.glob(os.path.join(root, "**", "metadata.toml"), recursive=True)):
        d = os.path.dirname(meta)
        name = os.path.basename(d)
        if name in SKIP or not re.search(r"^core\s*=\s*true", read(meta), re.M):
            continue
        m = re.search(r"tauceti-coverage:v1 (\{.*\})\s*-->", read(os.path.join(d, "STATUS.md"))[:20000])
        try:
            record = json.loads(m.group(1))["layers"] if m else []
        except (ValueError, KeyError):
            record = []
        ground = False
        for x in record:
            before, ground = ground, ground or x.get("state") in ("partial", "done")
            if x.get("state") == "untouched" and not before:
                continue
            rest = T.clean(x.get("remaining"), 600)
            if x.get("state") in ("partial", "untouched") and not BLOCKED.search(rest):
                out.append((d, name, T.clean(x.get("id"), 60), x["state"], rest))
    return out


def claimed():
    "names of roadmaps that have a claim ref (valid or not), None when the store cannot be read"
    try:
        r = subprocess.run(["git", "ls-remote", f"https://github.com/{T.CLAIMS}", "refs/tauceti-claims/author/*"],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode:
        return None
    return {x.lower() for line in r.stdout.splitlines() for x in line.split("/author/", 1)[-1].split("/")[:-1]}


def intentions():
    "text of all open intentions that somebody has, None when they cannot be read"
    try:
        r = subprocess.run(["gh", "issue", "list", "--repo", "TauCetiProject/TauCetiRoadmap", "--state", "open", "--label", "intention",
                            "--limit", "1000", "--json", "title,body,assignees"], capture_output=True, text=True, timeout=60)
        return "\n".join(f"{x['title']} {x.get('body') or ''}" for x in json.loads(r.stdout) if x.get("assignees"))
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
        return None


def place(readme, layer):
    "(first line, last line) of the layer's part of the README, (0, 0) when its heading is not found"
    lines, key = readme.split("\n"), re.sub(r"^layer\s+", "", layer.strip(), flags=re.I)
    heads = [(i, len(m.group(1)), m.group(2)) for i, x in enumerate(lines) if (m := re.match(r"(#{1,5})\s+(.*)", x))]
    find = re.compile(r"(?<![\w.])" + re.escape(key) + r"(?![\w]|\.\d)")
    for named in (True, False):
        for i, depth, text in heads:
            if find.search(text) and (not named or "layer" in text.lower()):
                end = next((k for k, d, _ in heads if k > i and d <= depth), len(lines))
                return i + 1, end
    return 0, 0


def is_claimed(name, refs):
    if refs is None or name.lower() not in refs:
        return False
    try:
        lines, _ = T.claims(name, [], T.token())
    except Exception:                                   # noqa: BLE001  cannot say: leave the roadmap out
        return True
    return any(x.startswith("CLAIM") for x in lines)


def draw(items, count, refs, wanted, rng):
    items, seen, out = list(items), set(), []
    rng.shuffle(items)
    for x in items:
        name = x[1]
        if name in seen:
            continue
        seen.add(name)
        if wanted and re.search(r"\b" + re.escape(name) + r"\b", wanted):
            continue
        if is_claimed(name, refs):
            continue
        out.append(x)
        if len(out) == count:
            break
    return out


def show(k, x):
    d, name, layer, state, rest = x
    readme = read(os.path.join(d, "README.md"))
    a, b = place(readme, layer)
    print(f"\n=== {k}. {name}, {layer} ({state}); README {os.path.join(d, 'README.md')}" + (f" lines {a}-{b}" if a else " (heading not found)"))
    print("remains: " + (rest or "the whole layer"))
    hits = [h for h in T.ask(name, []) if h[0]]
    for _, r, _ in hits[:8]:
        print(f"open: {T.NAMES[r['s']]} {r['n']} [{','.join(r['sec'][:4])}] {r['t'][:110]}")
    if len(hits) > 8:
        print(f"open: and {len(hits) - 8} more (taken.py ask names them)")
    if k <= FULL and a:
        part = "\n".join(readme.split("\n")[a - 1:b])
        print(part[:TEXT] + (f"\n[... {len(part) - TEXT} more characters]" if len(part) > TEXT else ""))


def main(argv):
    if not argv or argv[0].startswith("-") or not os.path.isdir(argv[0]):
        print(__doc__)
        return 2
    count = int(argv[argv.index("--count") + 1]) if "--count" in argv else 6
    rng = random.Random(argv[argv.index("--seed") + 1]) if "--seed" in argv else random.SystemRandom()
    items = layers(argv[0])
    if not items:
        print("CANNOT SAY: no status records found in this folder; choose a target by the task's own rules")
        return 2
    status = T.refresh(quiet=True)
    refs, wanted = claimed(), intentions()
    picked = draw(items, count, refs, wanted, rng)
    print(f"targets: {len(picked)} of {len(items)} open layers, drawn at random. Take the HARDEST result among them whose needs are all on main.")
    for bad, what in ((refs is None, "the claims"), (wanted is None, "the assigned intentions")):
        if bad:
            print(f"NOT CHECKED: {what} could not be read; check your target by hand")
    for line in T.problems(status):
        print("NOT CHECKED: open pull requests: " + line)
    for k, x in enumerate(picked, 1):
        show(k, x)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
