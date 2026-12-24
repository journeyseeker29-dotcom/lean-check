"""stands in for klaus.py in a try of the whole workflow: uses the box as klaus does, says private things, ends as the name of the piece says"""
import json, os, pathlib, subprocess, sys, time
HERE = pathlib.Path(__file__).resolve().parent; sys.path.insert(0, str(HERE)); import box
c = json.loads(pathlib.Path(os.environ["PIECE_CONF"]).read_text()); name = os.environ["PIECE"]; d = pathlib.Path(c["work"]) / name; print("theorem secret_text", sys.argv, flush=True)
files = {p.relative_to(d / "files").as_posix(): p.read_text() for p in (d / "files").rglob("*.lean")}; t = time.time()
print(box.call("hits", piece=c["piece"], files=files, body=(d / "body.md").read_text(), steps="", old={}, memory={})); print(box.call("mend", piece=c["piece"], files=files, body="")); main = subprocess.run(["git", "-C", c["clone"], "rev-parse", "refs/remotes/origin/main"], capture_output=True, text=True).stdout.strip()
box.fill(c["clone"], main); print(box.call("near", piece=c["piece"], clone=c["clone"], mathlib=c["mathlib"], commit=main, files=files, old={}, answered=[], theirs=[]), f"{time.time() - t:.0f} s with the box", flush=True)
(d / ".piece/state.json").write_text(json.dumps({"seen": True})); r = subprocess.run([*c["store"], name], capture_output=True, text=True); print("store:", r.returncode, r.stdout, r.stderr); assert r.returncode == 0
print(f"writes: https://github.com/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}", flush=True); sys.exit(5 if name == "try-late" else 0)
