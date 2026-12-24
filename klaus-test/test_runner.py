"""piece/runner.py: what the hooks say about a file comes from the box: learned checks, repairs, the search. Made-up Lean files, no Claude, no Lean."""
import json, os, pathlib, subprocess, sys, time

HERE = pathlib.Path(__file__).resolve().parent.parent / "piece"; T = pathlib.Path(os.environ["RUNNER_TEMP"]); R, S = T / "TauCeti-made-up", T / "state"
def sh(*a, **k): return subprocess.run([str(x) for x in a], capture_output=True, text=True, check=True, **k).stdout.strip()
sh("bash", "-c", "command -v bwrap || { sudo apt-get update -q && sudo apt-get install -y -q bubblewrap; }"); sh("sudo", "sysctl", "-q", "-w", "kernel.apparmor_restrict_unprivileged_userns=0")
SAME = "theorem {} {{α : Type*}} [MeasurableSpace α] (μ : Measure α) [IsFiniteMeasure μ] (f : α → ℝ) (hf : Integrable f μ) :\n    ‖∫ x, f x ∂μ‖ ≤ ∫ x, ‖f x‖ ∂μ := by\n  {}\n"
def put(n, t): (R / n).parent.mkdir(parents=True, exist_ok=True); (R / n).write_text(t, "utf8")
git = lambda *a: sh("git", "-C", R, "-c", "user.name=t", "-c", "user.email=t@localhost", *a)
put("TauCeti/Old.lean", "module\n\npublic import Mathlib.X\n\n" + SAME.format("norm_integral_bound", "exact foo")); put(".lake/packages/mathlib/Mathlib/X.lean", "theorem other_thing (n : ℕ) : n + 0 = n := by simp\n"); put(".gitignore", ".lake\n.piece\n")
sh("git", "init", "-q", R); git("add", "-A"); git("commit", "-q", "-m", "base"); put("TauCeti/New.lean", "module\n\npublic import Mathlib.X\n\n" + SAME.format("norm_integral_bound_le", "sorry")); git("add", "-A"); git("commit", "-q", "-m", "request")
os.environ |= {"ROOT": str(R), "STATE": str(S), "NAME": "a-piece", "LAKE_CACHE_DIR": str(T / "cache"), "CLAUDE_CODE_OAUTH_TOKEN": "not-a-token-4711"}; S.mkdir(); (T / "cache").mkdir(); sys.path.insert(0, str(HERE)); import runner, box, lessons
files = runner.changed(); assert list(files) == ["TauCeti/New.lean"]
t0 = time.time(); near = runner.close(files, {}); print(f"search: {time.time() - t0:.1f} s", near); assert len(near) == 1 and "TauCeti/Old.lean" in near[0][1] and near[0][1].startswith("ASK near")
t0 = time.time(); assert runner.close(files, {}) == near and time.time() - t0 < 0.5, "asked again without a changed statement"
put(".piece/steps.md", "ask near norm_integral_bound: the hypothesis there is stronger than ours\n"); assert runner.close(files, {}) == []
bad = next(e for n, m in lessons.load() for e in lessons.examples(m)[:1] if e[0] and lessons.open_hits({"TauCeti/New.lean": e[0]}, e[1], "", {})[0]); f = {"TauCeti/New.lean": bad[0]}
got = runner.checks(f, bad[1], {}); print("checks:", [x[0] for x in got]); a, b = lessons.open_hits(f, bad[1], runner.text(R / ".piece/steps.md"), {}); assert [x[1] for x in got] == a + b and a
real = box.call; box.call = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no box")); got = runner.checks(f, bad[1], {}); print(got); assert len(got) == 1 and got[0][1].startswith("NOTE could not run"); box.call = real
assert not any(w in (HERE / "runner.py").read_text("utf8") for w in ("lessons.open_hits", "lessons.mend", "lessons.load", "lessons.hits", "near.Index", "near.rows", "near.Library", "pickle"))
all_ = runner.static(files); print("static:", all_); assert not any("could not run" in x[1] for x in all_ if x[0] in ("checks", "near"))
print("OK")
