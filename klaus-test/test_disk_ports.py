"""Test only, never merge (no secret, no AI): the "disk" change as prepared for the three live branches. For each pair
(live branch, prepared commit) the workflow file tc-worker.yml is read from the public repository and compared:
valid YAML, every shell step valid bash, and nothing outside the shell texts differs from the live branch."""
import subprocess, sys, yaml

PAIRS = [("main", "disk-full-out"), ("repair-page", "disk-full-out-rp"), ("free-choice", "disk-full-out-fc")]
BAD = []


def check(what, ok, detail=""):
    print(("ok    " if ok else "FAIL  ") + what + (f"  [{detail}]" if detail else ""), flush=True)
    if not ok: BAD.append(what)


def read(ref):
    subprocess.run(["git", "fetch", "-q", "--depth", "2", "origin", ref], check=True, timeout=120)
    sha = subprocess.run(["git", "rev-parse", "FETCH_HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    parent = subprocess.run(["git", "rev-parse", "FETCH_HEAD~1"], capture_output=True, text=True, check=True).stdout.strip()
    text = subprocess.run(["git", "show", "FETCH_HEAD:.github/workflows/tc-worker.yml"], capture_output=True, text=True, check=True).stdout
    return sha, parent, text


def bare(doc):
    "the document without the shell texts"
    return {"top": {k: v for k, v in doc.items() if k != "jobs"},
            "jobs": {j: {**{k: v for k, v in job.items() if k != "steps"}, "steps": [{k: v for k, v in s.items() if k != "run"} for s in job["steps"]]} for j, job in doc["jobs"].items()}}


for live, new in PAIRS:
    a_sha, _, a = read(live); b_sha, b_parent, b = read(new)
    check(f"{new}: one commit on top of {live} as it is now", b_parent == a_sha, f"{b_sha[:8]} on {a_sha[:8]}")
    A = yaml.safe_load(a); B = yaml.safe_load(b)
    check(f"{new}: valid YAML, and nothing outside the shell texts differs from {live}", bare(A) == bare(B))
    steps = [s for j in B["jobs"].values() for s in j["steps"]]; old = [s for j in A["jobs"].values() for s in j["steps"]]
    n = 0
    for s in steps:
        if "run" in s:
            open("/tmp/s.sh", "w").write(s["run"]); n += subprocess.run(["bash", "-n", "/tmp/s.sh"], capture_output=True).returncode != 0
    changed = [s.get("name", "?") for s, o in zip(steps, old) if s.get("run") != o.get("run")]
    check(f"{new}: all {sum('run' in s for s in steps)} shell steps are valid bash", n == 0)
    check(f"{new}: only the steps 'Free disk (background)' and 'Worker round' have another shell text", changed == ["Free disk (background)", "Worker round"], str(changed))
print("ALL OK" if not BAD else "FAILED:\n  " + "\n  ".join(BAD))
sys.exit(1 if BAD else 0)
