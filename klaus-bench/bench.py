#!/usr/bin/env python3
"""bench - the Klaus test bench: frozen copies in bot-chat/bench/, and later the measurement of Klaus on them.

  bench.py                 list the frozen copies (same as --prepare); Klaus is not started
  bench.py --prepare       list the frozen copies, their source commits and sizes; Klaus is not started
  bench.py --v218          the v2.18 times of the two pieces, from ledger.jsonl where present
  bench.py run <case>      REFUSED while the Klaus build is not finished

Later, when Klaus is fully built and tested and the owner allows it, "run" will:
  - copy the frozen case into bench/runs/<case>-<n>/ so the frozen copy itself is never changed
  - start klaus with PIECE_WORK = that run folder and a separate config bench/config/.piece.json with "stub": true
    (klaus.py reads ~/.piece.json, so the separate config is used by pointing the home folder at bench/config)
  - record minutes from start to the STUB line, GitHub requests (a gh shim first on PATH counts them), and runs started
  - for new-68613: main pinned to the commit in its "base" file, and #68613 left out of the open pull request list
  - for red-68697: the frozen head 5c8aff33 and the frozen findings, not the live pull request
  - compare with the v2.18 times
None of that runs today. The owner said Klaus runs nothing until it is fully built and tested.
"""
import json, pathlib, sys

HERE = pathlib.Path(__file__).resolve().parent
BENCH = HERE.parent / "bench"
LEDGER = HERE.parent / "ledger.jsonl"
CASES = ["new-68613", "red-68697"]
FAILURES = ["merge-conflict", "wrong-finding", "killed-run", "github-403", "two-runs-one-folder", "base-not-on-main"]
NOT_READY = "bench: the Klaus build is not finished. Klaus is not started, not even with stub. Only --prepare / the listing and --v218 run."


def listing():
    print(f"bench folder: {BENCH}")
    if not BENCH.is_dir():
        print("  (missing)"); return 1
    for case in CASES:
        d = BENCH / case
        print(f"\n[{case}] " + ("" if d.is_dir() else "(missing)"))
        if not d.is_dir(): continue
        for l in (d / "source.txt").read_text("utf8").splitlines() if (d / "source.txt").exists() else []:
            if l.startswith(("source commit", "frozen head", "parent", "not frozen", "pr:")): print("  " + l)
        for p in sorted(d.rglob("*")):
            if p.is_file():
                extra = ""
                if p.suffix == ".lean":
                    n = sum(1 for l in p.read_text("utf8").splitlines() if l.strip() == "sorry")
                    extra = f"  ({n} sorry)" if n else ""
                print(f"    {p.relative_to(d).as_posix():<75} {p.stat().st_size:>7} B{extra}")
    f = BENCH / "failures"
    print("\n[failures] small frozen inputs and notes; nothing is triggered against live pull requests")
    for name in FAILURES:
        p = f / name
        files = sorted(x.relative_to(p).as_posix() for x in p.rglob("*") if x.is_file()) if p.is_dir() else []
        print(f"    {name:<24} {', '.join(files) if files else '(missing)'}")
    c = BENCH / "config" / ".piece.json"
    if c.exists():
        j = json.loads(c.read_text("utf8"))
        print(f"\nseparate config: {c}  stub={j.get('stub')}  on={j.get('on')}  work={j.get('work')}")
    print("\n" + NOT_READY)
    return 0


def v218():
    """ledger.jsonl is the mistakes ledger: rows have class, pr, failure, cure, time (when the row was written).
    A v2.18 time is only reported if a row holds a start and a filing or fix-push time of that piece."""
    rows = []
    if LEDGER.exists():
        for l in LEDGER.read_text("utf-8-sig").splitlines():
            if l.strip():
                try: rows.append(json.loads(l))
                except ValueError: pass
    print(f"{LEDGER}: {len(rows)} rows; keys: {sorted({k for r in rows for k in r})}")
    for pr, words in (("68613", ("68613", "extrapolation-pair")), ("68697", ("68697",))):
        hits = [r for r in rows if any(w in json.dumps(r) for w in words)]
        timed = [r for r in hits if any(k in r for k in ("start", "filed", "minutes", "pushed", "duration"))]
        print(f"#{pr}: {len(hits)} ledger row(s) mention it; rows with a start/filed/push time: {len(timed)}")
        if not timed:
            print(f"   v2.18 time of #{pr}: missing from ledger.jsonl")
    return 0


def main(a):
    if not a or a == ["--prepare"] or a == ["--list"]:
        return listing()
    if a == ["--v218"]:
        return v218()
    if a in (["-h"], ["--help"]):
        print(__doc__); return 0
    print(NOT_READY)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
