#!/usr/bin/env python3
"""Offline tests of the standalone reader. No API usage."""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("reader", ROOT / "worker" / "reader.py")
reader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reader)

def ok(cond, msg):
    if not cond:
        raise SystemExit("FAIL " + msg)

item = "SiegelWeilAndRallisFormulasOnUnitaryGroups §1.5(b) rank-one inert vacuum coefficient sum"
sha = "9bf6d1e38a8b40bb3fe2d6661a969f8f2b0fc804"
ok(reader.validate("TauCetiProject/TauCeti", sha, item) == "", "valid inputs")
ok(reader.validate("TauCetiProject/TauCeti;id", sha, "A") != "", "repo injection")
ok(reader.validate("TauCetiProject/TauCeti", "9bf6d1e3", "A") != "", "short sha")
ok(reader.validate("TauCetiProject/TauCeti", sha.upper(), "A") != "", "upper sha")
ok(reader.validate("TauCetiProject/TauCeti", sha, "A; rm -rf /") != "", "item injection")
ok(reader.validate("../x/y", sha, "A") != "", "repo path")

sample = "\n".join([
    "noise",
    "1. exists: PASS - none",
    "2. generality: PASS - none",
    "3. api: FAIL - missing lemma",
    "4. placement: PASS - beside the companion",
    "5. proof: PASS - short",
    "6. doc: PASS - states the result",
    "7. naming: PASS - matches siblings",
    "extra",
])
got = reader.seven(sample)
ok(got is not None and len(got) == 7 and got[2].startswith("3. api: FAIL"), "seven lines")
ok(reader.seven("NO FINDINGS") is None, "missing lines")

wf = (ROOT / ".github/workflows/try.yml").read_text(encoding="utf-8")
ok("workflow_dispatch:" in wf, "dispatch")
for bad in ("pull_request:", "push:", "schedule:", "issues:"):
    ok(bad not in wf, "trigger " + bad)
ok("inputs.test == 'reader'" in wf, "reader option")
expr = "$" + "{{"
ok("READER_REPO: " + expr + " inputs.repository }}" in wf, "repo env")
ok("READER_SHA: " + expr + " inputs.sha }}" in wf, "sha env")
ok("READER_ITEM: " + expr + " inputs.roadmap }}" in wf, "item env")
ok("0o600" in wf, "mode 600")
ok("tc-grok-reader-auth" in wf, "key dir")
ok("secrets.GROK_BUILD_KEY" in wf, "key secret")
in_run = False
for line in wf.splitlines():
    stripped = line.strip()
    if stripped.startswith("run:"):
        in_run = True
        continue
    if in_run and stripped.startswith("- "):
        in_run = False
    if in_run and any(x in line for x in ("inputs.repository", "inputs.sha", "inputs.roadmap")):
        raise SystemExit("FAIL input pasted into shell")

env = dict(os.environ, READER_REPO="bad", READER_SHA="00", READER_ITEM="x")
p = subprocess.run([sys.executable, "-I", str(ROOT / "worker/reader.py")], env=env, text=True, capture_output=True, timeout=20)
ok(p.returncode != 0 and p.stdout.strip() == "reader: bad repository", "reject bad repo")
ok(reader.from_findings("NO FINDINGS")[0] == "1. exists: PASS - no finding", "no findings")
rep = "FINDING 1 [api] A.lean:3 foo\n  what: should be public\n  fix: drop private\n"
got = reader.from_findings(rep)
ok(got is not None and got[2].startswith("3. api: FAIL - should be public"), "finding report")
ok(reader.from_findings("something else") is None, "unknown report")
print("ok: reader offline tests")
