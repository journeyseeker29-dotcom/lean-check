"""piece/runner.py, the writing with the checks inside. A save is answered by the checks within seconds, before a slow compiler has answered; the
writer corrects; then the compiler answers. Nothing is said twice. What a search finds comes with a later tool call and stops nobody.
Made-up Lean files, a made-up check, a made-up `lake` (`-- slow N` = N seconds, BAD = an error); no Claude, no Lean."""
import json, os, pathlib, subprocess, sys, time

HERE = pathlib.Path(__file__).resolve().parent.parent / "piece"; T = pathlib.Path(os.environ["RUNNER_TEMP"]); R, S, B = T / "TauCeti-made-up", T / "state", T / "bin"
def sh(*a, **k): return subprocess.run([str(x) for x in a], capture_output=True, text=True, check=True, **k).stdout.strip()
sh("bash", "-c", "command -v bwrap || { sudo apt-get update -q && sudo apt-get install -y -q bubblewrap; }"); sh("sudo", "sysctl", "-q", "-w", "kernel.apparmor_restrict_unprivileged_userns=0")
SAME = "theorem {} {{α : Type*}} [MeasurableSpace α] (μ : Measure α) [IsFiniteMeasure μ] (f : α → ℝ) (hf : Integrable f μ) :\n    ‖∫ x, f x ∂μ‖ ≤ ∫ x, ‖f x‖ ∂μ := by\n  {}\n"
OWN = "module\n\npublic import Mathlib.X\n\n/-- A made-up bound. -/\ntheorem made_up_bound (k : ℤ) (h : 0 ≤ k) : k ≤ k * k + k := by\n  {}\n"
def put(n, t): (R / n).parent.mkdir(parents=True, exist_ok=True); (R / n).write_text(t, "utf8")
git = lambda *a: sh("git", "-C", R, "-c", "user.name=t", "-c", "user.email=t@localhost", *a)
put("TauCeti/Old.lean", "module\n\npublic import Mathlib.X\n\n" + SAME.format("norm_integral_bound", "exact foo")); put(".lake/packages/mathlib/Mathlib/X.lean", "theorem other_thing (n : ℕ) : n + 0 = n := by simp\n"); put(".gitignore", ".lake\n.piece\n")
sh("git", "init", "-q", R); git("add", "-A"); git("commit", "-q", "-m", "base"); put("TauCeti/New.lean", OWN.format("sorry")); git("add", "-A"); git("commit", "-q", "-m", "request")
B.mkdir(); (B / "lake").write_text('''#!/usr/bin/env python3
import json, re, sys, time
a = sys.argv[1:]
if a[0] == "build": sys.exit(0)
t = open(a[1], encoding="utf8").read(); m = re.search(r"-- slow (\\d+)", t); time.sleep(int(m[1]) if m else 0); bad = 0
for i, l in enumerate(t.split("\\n"), 1):
    if "BAD" in l: print(json.dumps({"severity": "error", "pos": {"line": i, "column": 0}, "data": "unknown identifier 'BAD'"})); bad = 1
    if "sorry" in l: print(json.dumps({"severity": "warning", "pos": {"line": i, "column": 0}, "data": "declaration uses 'sorry'"}))
sys.exit(bad)
''', "utf8"); (B / "lake").chmod(0o755)
(HERE / "checks" / "zz_made_up.py").write_text('"""made up for test_write.py"""\nfires_on = [("theorem t : True := by\\n  FORBIDDEN\\n", "")]\n'
    'def find(files, body): return [(n, i, "the word FORBIDDEN") for n, t in files.items() for i, l in enumerate(t.split("\\n"), 1) if "FORBIDDEN" in l]\n', "utf8")
os.environ |= {"ROOT": str(R), "STATE": str(S), "NAME": "a-piece", "LAKE_CACHE_DIR": str(T / "cache"), "PATH": f"{B}:{os.environ['PATH']}"}; S.mkdir(); (T / "cache").mkdir()
def me(what, tool="Edit", path="", limit=200):
    """the hook as Claude Code calls it -> (seconds, what the writer is told)"""
    t0 = time.time(); ask = {"tool_name": tool, "tool_input": {"file_path": str(R / path)} if path else {"pattern": "x"}}
    p = subprocess.run([sys.executable, "-I", "-X", "utf8", str(HERE / "runner.py"), what], input=json.dumps(ask), capture_output=True, text=True, timeout=limit)
    assert p.returncode == 0, p.stdout[-800:] + p.stderr[-3000:]
    d = json.loads(p.stdout) if p.stdout.strip().startswith("{") else {}; said = d.get("hookSpecificOutput", {}).get("additionalContext", "") or d.get("reason", ""); secs = time.time() - t0
    print(f"--- {what} {tool} {path}: {secs:.1f} s" + "".join("\n    " + l[:300] for l in (said or p.stdout).split("\n") if l), flush=True); return secs, said
N = "TauCeti/New.lean"

print("== before Claude"); me("warm"); assert json.loads((S / "said.json").read_text())["near"] == [l for l in json.loads((S / "hints.json").read_text()) if "near" in l.lower()]
print("== the main path: save, the checks answer, the writer corrects, the compiler answers")
put(N, OWN.format("FORBIDDEN\n  sorry -- slow 40")); s, t = me("edited", path=N)
assert s < 15 and "FAIL zz_made_up" in t and "compiler was stopped" in t and "compiles" not in t, "the checks did not answer before the slow compiler"
put(N, OWN.format("nlinarith [h] -- slow 4")); s, t = me("edited", path=N)
assert 4 <= s < 20 and t.startswith(N + ": compiles (") and "FORBIDDEN" not in t and "sorry" not in t, "the corrected file was not compiled"
print("== nothing twice")
put(N, OWN.format("FORBIDDEN\n  exact BAD")); s, t = me("edited", path=N)
if "compiler was stopped" in t: t += me("edited", path=N)[1]                 # the made-up compiler is quick, the checks may still be quicker
assert N + ": 1 error(s)" in t and "unknown identifier" in t and "FAIL zz_made_up" in t
s, t = me("edited", path=N); assert "unknown identifier" not in t and "FAIL zz_made_up" not in t and "still there, line 8" in t, "an old message was said again"
put(".piece/scratch/Try.lean", "example : True := by\n  exact BAD\n"); s, t = me("edited", path=".piece/scratch/Try.lean"); assert ".piece/scratch/Try.lean: 1 error(s)" in t
s, t = me("edited", path=N); assert "FAIL zz_made_up" not in t and any("FAIL zz_made_up" in x[1] for x in json.loads((S / "said.json").read_text())[""]), "a scratch file made the findings new again"
print("== the compiler is owed: a FAIL stops it, an answer in steps.md (no .lean saved) brings it")
put(N, OWN.format("nlinarith [h]")); me("edited", path=N)
put(N, OWN.format("FORBIDDEN\n  sorry -- slow 20")); s, t = me("edited", path=N); assert s < 15 and "FAIL zz_made_up" in t and "compiler was stopped" in t
put(".piece/steps.md", "1. `nlinarith` does it.\n"); s, t = me("edited", path=".piece/steps.md")
assert s >= 20 and t.startswith(N + ": compiles, 1 declaration(s) with sorry") and "FAIL zz_made_up" not in t, "the stopped compile never came"
print("== a search stops nobody: its letter comes with the next tool call, once")
(S / "late-near.json").unlink(missing_ok=True); put(N, "module\n\npublic import Mathlib.X\n\n" + SAME.format("norm_integral_bound_le", "exact foo")); s, t = me("edited", path=N); assert "ASK near" not in t, "the save waited for the search"
for _ in range(120):
    if (S / "late-near.json").exists(): break
    time.sleep(0.5)
s, t = me("edited", "Grep"); assert s < 5 and t.startswith("ASK near") and "TauCeti/Old.lean" in t, "the search's letter did not come"
s, t = me("edited", "Read", "TauCeti/Old.lean"); assert t == ""
s, t = me("edited", path=N); assert "ASK near" not in t, "the search's finding was said twice"
print("== the end: refused while something is open, with the search's question; a deleted file; a compiler without an answer")
(S / "deadline.json").write_text(str(time.time() + 3600)); s, t = me("ending"); assert ".piece/body.md is missing" in t and "ASK near" in t
sys.path.insert(0, str(HERE)); import runner
put(N, OWN.format("trivial -- slow 60")); t0 = time.time(); m, _, _ = runner.compile(R / N, 3); assert time.time() - t0 < 15 and "no answer in 3 s" in m[-1][2]
(R / N).unlink(); s, t = me("edited", path=N); assert t == "" and runner.changed() == {} and runner.verdict()["errors"] == ["no Lean file"]
put("README.md", "x\n"); s, t = me("edited", path="README.md"); assert t == ""
put("Other/X.lean", "example : True := trivial\n"); s, t = me("edited", path="Other/X.lean"); assert t.startswith("Other/X.lean: compiles") and runner.changed() == {}, "a file that is not the writer's"
print("OK")
