"""test_linux_paths: ci.py and tcreview.py take gh and their folders from the environment, Windows values by default. No network."""
import importlib, os, pathlib, shutil, subprocess, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
fails = []
def check(name, ok, info=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  ({info})" if info else ""), flush=True)
    if not ok: fails.append(name)

VARS = ("OMA_GH", "OMA_CI_LOG", "LK_LOG_DIR", "TCREVIEW_RUNS", "TCREVIEW_UP_CLONE")
def load(**env):
    for v in VARS: os.environ.pop(v, None)
    os.environ.update(env)
    for m in ("ci", "tcreview"): sys.modules.pop(m, None)
    sys.path.insert(0, str(HERE))
    return importlib.import_module("ci"), importlib.import_module("tcreview")

ci, tr = load()
check("default gh is today's Windows path", ci.GH == "C:/Program Files/GitHub CLI/gh.exe", ci.GH)
check("default ci-runs.log", str(ci.CI_LOG) == "C:/Users/user/open-math-agents/.oma/ci-runs.log", str(ci.CI_LOG))
check("default log folder", str(ci.LOG_DIR) == "C:/Users/user/.lk-logs", str(ci.LOG_DIR))
check("default review runs folder", str(tr.RUNS) == "C:/Users/user/open-math-agents/.oma/runs/_tcreview", str(tr.RUNS))
check("default upstream clone", tr.UP_CLONE == "C:/Users/user/tauceti", tr.UP_CLONE)
ci, tr = load(OMA_GH="", OMA_CI_LOG="", LK_LOG_DIR="", TCREVIEW_RUNS="", TCREVIEW_UP_CLONE="")
check("empty values count as not set", ci.GH == "C:/Program Files/GitHub CLI/gh.exe" and str(ci.LOG_DIR) == "C:/Users/user/.lk-logs" and tr.UP_CLONE == "C:/Users/user/tauceti")

d = pathlib.Path(tempfile.mkdtemp())
ci, tr = load(OMA_GH="gh", OMA_CI_LOG=str(d / "oma" / "ci-runs.log"), LK_LOG_DIR=str(d / "logs"),
              TCREVIEW_RUNS=str(d / "runs" / "_tcreview"), TCREVIEW_UP_CLONE="/work/tauceti")
check("environment sets gh", ci.GH == "gh")
check("environment sets ci-runs.log", ci.CI_LOG == d / "oma" / "ci-runs.log")
check("environment sets log folder", ci.LOG_DIR == d / "logs")
check("environment sets review runs folder", tr.RUNS == d / "runs" / "_tcreview")
check("environment sets upstream clone", tr.UP_CLONE == "/work/tauceti")
rc, out, err = ci.gh("--version")
check("gh on PATH runs on Linux", rc == 0 and out.startswith("gh version"), (out.splitlines() or [err])[0])
ci.record("a line")
check("record writes to the folder from the environment", (d / "oma" / "ci-runs.log").read_text().strip() == "a line")
print(tr._cache_path.__name__ if hasattr(tr, "_cache_path") else "", end="")
names = [n for n in dir(tr) if "cache" in n.lower()]
print("cache functions:", names)
print(f"{len(fails)} failed" + (": " + ", ".join(fails) if fails else ""))
sys.exit(1 if fails else 0)
