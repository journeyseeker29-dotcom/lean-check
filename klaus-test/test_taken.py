"""Stand-in test of worker/taken.py on a GitHub machine: no AI, no login, reads public lists only, writes nothing anywhere else.
Fetches both servers once, prints how complete the table is, then asks for four targets that are known to be taken twice."""
import os, subprocess, sys, tempfile, time

here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
env = dict(os.environ, TAKEN_DIR=tempfile.mkdtemp(prefix="taken-"))
tk = [sys.executable, "-I", "-X", "utf8", os.path.join(here, "worker", "taken.py")]


def run(*a):
    t = time.time()
    r = subprocess.run(tk + list(a), env=env, capture_output=True, text=True, encoding="utf8", errors="replace", timeout=600)
    print(f"$ taken.py {' '.join(a)}  -> exit {r.returncode}, {time.time() - t:.1f} s\n{r.stdout}{r.stderr}", flush=True)
    return r


r = run("refresh")
complete = r.returncode == 0
size = os.path.getsize(os.path.join(env["TAKEN_DIR"], "taken.tsv"))
print(f"table {size} bytes, complete: {complete}", flush=True)
bad = []
for roadmap, terms, want in (("OneStepMethodsForODEs", ["5.4", "not_hasOrder_of_isExplicit"], ["#70382", "#70496"]),
                             ("StirlingLahAndBellNumbers", ["3.5", "twelvefold way relabelling"], ["#70452"]),
                             ("ShortGRH/CrystallineRepresentationsAndKisinModules", ["5.2", "period matrices chart"], ["#74093"]),
                             ("RegularSturmLiouvilleProblems", ["1.1", "1.2", "Prüfer variables"], ["#23053"]),   # our own account: a HIT too
                             ("NoSuchRoadmapAtAll", ["9.9", "no_such_declaration_name_here"], [])):
    r = run("ask", roadmap, *terms)
    hits = [l for l in r.stdout.splitlines() if l.startswith("HIT")]
    if "CANNOT SAY which claims" in r.stdout:
        bad.append("the claim store was not read")
    if complete:
        for w in want:
            if not any(w + " " in l for l in hits):
                print(f"NOTE: {w} is not among the hits (closed or merged since 28 Dec?)"); bad.append(w)
        if not want and (hits or r.returncode != 0):
            bad.append("a hit for a target that does not exist")
    elif r.returncode != 2:
        bad.append("an incomplete table must end ask with 2")
r = run("ask", "OneStepMethodsForODEs", "5.4")       # second ask within ten minutes: must not fetch again
print("RESULT:", "table complete" if complete else "table INCOMPLETE (said so, ask ends with 2)", "| problems:", bad or "none")
sys.exit(1 if bad else 0)
