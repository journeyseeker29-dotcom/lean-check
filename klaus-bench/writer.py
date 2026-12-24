"""writer - plays the GitHub writer (piece.yml) inside the made-up GitHub: reads the request branch
wip/prove-<name>-<sha8> from the local fork and writes the result branch wip/proved-<name>-<sha8>.
The play depends on the bench case, so that each failure path has a definite expected end."""
import json, os, pathlib, re, subprocess

def git(repo, *a, data=None, env=None):
    r = subprocess.run(["git", "--git-dir", str(repo), *a], input=data, capture_output=True, env={**os.environ, **(env or {})})
    if r.returncode: raise RuntimeError(f"git {a[0]}: " + r.stderr.decode("utf8", "replace")[-300:])
    return r.stdout

def resolve(text, keep):
    """drop conflict blocks, keeping the 'ours' side or the 'main' side"""
    out, side = [], None
    for l in text.split("\n"):
        if l.startswith("<<<<<<<"): side = "ours"; continue
        if side and l.startswith("======="): side = "main"; continue
        if side and l.startswith(">>>>>>>"): side = None; continue
        if side is None or side == keep: out.append(l)
    return "\n".join(out)

def play(fork, name, sha, case, state):
    fork = pathlib.Path(fork)
    req = f"refs/heads/wip/prove-{name}-{sha[:8]}"
    files = {}
    for l in git(fork, "ls-tree", "-r", sha).decode().splitlines():
        meta, path = l.split("\t", 1)
        files[path] = git(fork, "cat-file", "blob", meta.split()[2])
    findings = files.get(".piece/findings.md", b"").decode("utf8")
    notes = []
    for path in list(files):
        if not path.endswith(".lean"): continue
        t = files[path].decode("utf8")
        if "<<<<<<<" in t:
            t = resolve(t, "main" if case == "merge-conflict" else "ours")
        t = re.sub(r"(?m)^(\s*)sorry\s*$", r"\1trivial", t)
        files[path] = t.encode("utf8")
    if case == "wrong-finding":
        # the false finding says Rational.lean has no module docstring; the file starts with one: answer, do not edit
        notes.append("documentation Rational.lean:1 WRONG FINDING: the file begins with the module docstring '/- Copyright ... -/', so nothing is changed for it.")
        p = "TauCeti/Analysis/InnerProductSpace/Contraction/Rational.lean"
        if p in files:
            files[p] = files[p].replace(b" invertible: `F` is `(p / q)(A)` after cancelling common factors. -/", b" invertible. -/")
        p = "TauCeti/Analysis/Complex/UpperHalfPlane/Cayley.lean"
        if p in files:
            files[p] = files[p].replace(b"`TauCeti.contDiffAt_I_mul_sub_div_add` and `TauCeti.contDiffAt_mul_I_sub_div_add_I`: these\n",
                                        b"`TauCeti.contDiffAt_I_mul_sub_div_add` and `TauCeti.contDiffAt_mul_I_sub_div_add_I`: the maps\n")
    sorries = sum(len(re.findall(rb"\bsorry\b", v)) for k, v in files.items() if k.endswith(".lean"))
    files[".piece/result.json"] = json.dumps({"finished": True, "compiled": True, "sorries": sorries, "claude": "bench writer",
                                              "minutes": 0, "errors": [], "questions": [], "statements_changed": []}).encode()
    if notes: files[".piece/notes.md"] = ("\n".join(notes) + "\n").encode()
    env = {"GIT_INDEX_FILE": str(pathlib.Path(state) / f"index-{name}-{sha[:8]}"), "GIT_AUTHOR_NAME": "bench", "GIT_AUTHOR_EMAIL": "bench@example.invalid",
           "GIT_COMMITTER_NAME": "bench", "GIT_COMMITTER_EMAIL": "bench@example.invalid"}
    pathlib.Path(env["GIT_INDEX_FILE"]).unlink(missing_ok=True)
    git(fork, "read-tree", "--empty", env=env)
    for path, data in sorted(files.items()):
        b = git(fork, "hash-object", "-w", "--stdin", data=data).decode().strip()
        git(fork, "update-index", "--add", "--cacheinfo", f"100644,{b},{path}", env=env)
    tree = git(fork, "write-tree", env=env).decode().strip()
    new = git(fork, "commit-tree", tree, "-p", sha, data=f"wip {name}: result\n".encode(), env=env).decode().strip()
    git(fork, "update-ref", f"refs/heads/wip/proved-{name}-{sha[:8]}", new)
    (pathlib.Path(state) / f"request-{name}-{sha[:8]}.findings.md").write_text(findings, "utf8")
