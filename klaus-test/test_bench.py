#!/usr/bin/env python3
"""test_bench - runs the Klaus bench (klaus-bench/bench_gh.py) for the installed try.yml on main:
  gh workflow run try.yml -R journeyseeker29-dotcom/lean-check --ref grok-bench -f test=test_bench.py
try.yml gives no secret, so the klaus file under test must be in klaus-bench/under-test/ (it is not kept in this public repository).
Without it the bench says so and nothing runs. BENCH_ONLY=<case> runs one case. The output is filtered to the PASS/FAIL lines,
the summary and the sha256; everything klaus prints stays in the work folder."""
import os, pathlib, re, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
B = ROOT / "klaus-bench"
klaus = B / "under-test" / "klaus.py"
if not klaus.is_file():
    print("bench: the klaus file to test is not here (klaus.py); nothing ran"); sys.exit(2)
args = [sys.executable, "-I", "-X", "utf8", str(B / "bench_gh.py"), "--klaus", str(klaus), "--engine", str(B / "under-test")]
if os.environ.get("BENCH_ONLY"): args += ["--only", os.environ["BENCH_ONLY"]]
out = pathlib.Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "klaus-bench.out"
with open(out, "wb") as f: rc = subprocess.run(args, stdout=f, stderr=subprocess.STDOUT).returncode
for l in out.read_text("utf8", "replace").splitlines():
    if re.match(r"^(PASS|FAIL|failures:|bench:)", l): print(l)
sys.exit(rc)
