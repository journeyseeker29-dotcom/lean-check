"""stands in for the program that keeps a piece: the folder <work>/<piece> on a branch of a made-up repository on this machine"""
import json, os, pathlib, subprocess, sys
how, name = sys.argv[1:]; d = pathlib.Path(json.loads(pathlib.Path(os.environ["PIECE_CONF"]).read_text())["work"]) / name; print("theorem secret_text:", how, name, flush=True)
url, ref, kept = "https://github.com/" + os.environ["KLAUS_STORE"], "refs/heads/klaus/" + name, str(d) + ".kept"


def git(*a): return subprocess.run(["git", "--git-dir", kept, "--work-tree", str(d), *a], cwd=d, stderr=subprocess.STDOUT).returncode


if how == "load":
    rc = subprocess.run(["git", "ls-remote", "--exit-code", url, ref], stderr=subprocess.STDOUT).returncode
    if rc: sys.exit(4 if rc == 2 else 2)
    d.mkdir(); subprocess.run(["git", "init", "-q", "--bare", kept], check=True)
    sys.exit(git("fetch", "-q", url, ref) or git("update-ref", "HEAD", "FETCH_HEAD") or git("checkout", "-q", "-f", "HEAD", "--", "."))
sys.exit(git("add", "-A", "-f", ".") or git("commit", "-q", "--allow-empty", "-m", "stored") or git("push", "-q", url, "HEAD:" + ref))
