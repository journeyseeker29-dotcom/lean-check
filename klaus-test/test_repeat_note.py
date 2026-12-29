#!/usr/bin/env python3
"""Test of the repair note (tc-worker.yml: repeatnote, worker/repeat-note.txt). No AI, no secret, made-up data.

Run on a GitHub runner by the workflow try (test=test_repeat_note.py), or on a PC from the root of a clone
(`python -I -X utf8 klaus-test/test_repeat_note.py`). It takes the new shell lines out of .github/workflows/tc-worker.yml,
word for word, together with the lines of the round around them (the page trial's `make` and `check`, kept repairs' `begin`
and `end`), and runs them with the real worker/keepfix.sh and worker/repair-page.sh. Stand-ins: the official worker (a
line that copies what its agent would find as standing instructions), curl and gh (a made-up head commit, a made-up
archive), the two python programs (a made-up page, a made-up count). On a runner everything lies in /usr/local/lib as on
a real machine; on a PC that one path is replaced by a scratch folder in every text (the only change).

Variants: the workflow of this checkout, and the workflow of the other prepared branch (argument or OTHER below), which
must carry the same note, the same function and the same install step.

  1  alone (two lanes; a single repair without an id; a lane that came from proofs): the agent finds exactly the note
  2  below the page trial's note; the trial's own check still says "in place until the end" and removes everything
  3  below the note of kept repairs; kept repairs remove the file
  4  below both
  5  another file, a link, a folder in its place: untouched, one line, the round goes on
  6  no note on the machine, an empty one: one line, nothing placed
  7  the folder cannot be made; the trial's copy cannot be written (runner only): one line, everything as before
  8  two lanes at the same moment with different notes; three rounds of one lane one after the other (alone, page, alone)
  9  a proof round and a dry run: nothing, not a word
  10 the order in the workflow; `bash -n` of the steps; the YAML (if a parser is there)
  11 the install step, word for word (runner only): root's file, mode 0444, same bytes; without the file: no note, one line
  12 the official worker's own code (runner only): the folder is the one it gives the agent of that worker id, and its
     seeding leaves the file as it is

Exit 0 only if every point passed.
"""
import concurrent.futures, hashlib, os, re, shutil, stat, subprocess, sys, tempfile, urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNNER = os.environ.get("GITHUB_ACTIONS") == "true"
OTHER = "repeat-line-main"
RAW = "https://raw.githubusercontent.com/journeyseeker29-dotcom/lean-check/%s/%s"
SHA = "0123456789abcdef0123456789abcdef01234567"
BASH = shutil.which("bash") or sys.exit("test_repeat_note: REFUSED: no bash")
RESULTS = []
PLACED = r"tc-worker: note on repeated rubrics placed for %s \(%s: 6 lines, sha256 [0-9a-f]{12}, %s\)"
NONE = "tc-worker: no note on repeated rubrics for %s (%s): this repair runs as before"
HOLDS = "that worker's folder already holds standing instructions"


def point(name, ok, detail=""):
    RESULTS.append((name, bool(ok)))
    print(f"{'PASS' if ok else 'FAIL'} {name}{(' - ' + detail) if detail else ''}", flush=True)


def one(pattern, text, what, flags=re.M):
    found = re.findall(pattern, text, flags)
    if len(found) != 1:
        sys.exit(f"test_repeat_note: REFUSED: {what} found {len(found)} times in the workflow, expected once")
    return found[0]


def dedent(block, n):
    return "".join(line[n:] if line.strip() else "\n" for line in block.splitlines(True))


def step(text, name):
    """The run script of one step, word for word."""
    body = one(r"^      - name: " + re.escape(name) + r"\n(?:        (?!run: \|)[^\n]*\n|          [^\n]*\n)*?        run: \|\n((?:          [^\n]*\n|\n)+)", text, "the step " + name)
    return dedent(body, 10)


class Variant:
    def __init__(self, name, wf, files):
        self.name, self.wf, self.files = name, wf, files
        self.note = files["repeat-note.txt"]
        self.fn = dedent(one(r"^(          repeatnote\(\) \{.*?\n          \}\n)", wf, "the function repeatnote", re.M | re.S), 10)
        # the lines of round() before the worker starts (after the arguments are complete) and after it has ended
        self.before = dedent(one(r'^            \[ "\$DRY" = true \] && args\+=\(--dry-run\)\n(.*?)^            local try t0 rc g limit=', wf, "the lines before the start", re.M | re.S), 12)
        self.after = dedent(one(r'^(            echo "ended \$\(date -u \+%s\) code \$rc" > "\$RUNNER_TEMP/lane-\$area"\n.*?^            return \$rc\n)', wf, "the lines after the round", re.M | re.S), 12)
        self.end = one(r'^              (\[ -z "\$kf" \] \|\| \[ "\$KIND" != fix \] \|\| timeout 300 bash "\$kf" end "\$\{own:-worker1\}" \|\| true)', wf, "the end of kept repairs")
        self.install = step(wf, "Repair note (a rubric that is red again)")
        self.page = "repair-page.sh" in files
        for need in ('repeatnote "${WID:-worker1}" "$area"', 'bash "$kf" begin'):
            if need not in self.before:
                sys.exit(f"test_repeat_note: REFUSED: `{need}` is not among the lines before the start ({name})")
        if '[ -z "$rn" ] || rm -f "$rn"' not in self.after:
            sys.exit(f"test_repeat_note: REFUSED: the removal is not among the lines after the round ({name})")


DRIVER = r'''set +e
MODEL=x; EFFORT=x; FORGE=project; KIND=$T_KIND; DRY=$T_DRY; WID=$T_WID; SECOND=$T_SECOND
kf=__LIB__/tc-keepfix.sh; [ -e "$kf.ok" ] && [ "$DRY" != true ] || kf=
__FN__
round() {
  local area=$1 args=() rc=0
__BEFORE__
  # stand-in for the official worker: what its agent would find as its standing instructions now
  local c="$HOME/.local/share/tauceti/state/${WID:-worker1}/home/.claude/CLAUDE.md"
  if [ -e "$c" ] || [ -L "$c" ]; then cat "$c" > "$T_OUT/seen-$area" 2>/dev/null; else : > "$T_OUT/none-$area"; fi
  [ -z "$T_HOOK" ] || eval "$T_HOOK"
__AFTER__
}
own=${WID:-worker1}
for r in $T_ROUNDS; do
  PAGE=${r#*:}; round "${r%%:*}"; rc=$?
  __END__
done
exit $rc
'''


class Box:
    """One made-up machine: its own home, its own RUNNER_TEMP, stand-ins first on the PATH."""

    def __init__(self, top, lib, name):
        self.top = os.path.join(top, name).replace("\\", "/")
        self.home, self.rt, self.out, self.store = (f"{self.top}/{x}" for x in ("home", "rt", "out", "store"))
        for d in (self.home, self.rt, self.out, self.store, f"{self.top}/bin"):
            os.makedirs(d)
        self.lib = lib
        put(f"{self.top}/bin/curl", '#!/usr/bin/env bash\nfor a in "$@"; do case "$a" in */pulls/[0-9]*) echo \'{"head":{"sha":"%s"}}\'; exit 0 ;; esac; done\nexit 22\n' % SHA, 0o755)
        if not RUNNER:      # a PC: python3 may be a shop link there; the python that runs this test is used instead
            put(f"{self.top}/bin/python3", '#!/usr/bin/env bash\nexec "%s" "$@"\n' % sys.executable.replace("\\", "/"), 0o755)
        put(f"{self.top}/bin/gh", '#!/usr/bin/env bash\nfor a in "$@"; do case "$a" in */saved/fix-project-*.tar.gz\\?ref=live) n=${a##*fix-project-}; n=${n%%.tar.gz*}; [ -e "$T_STORE/$n" ] && { echo archive; exit 0; } ;; esac; done\nexit 1\n', 0o755)

    def cfg(self, wid):
        return f"{self.home}/.local/share/tauceti/state/{wid}/home/.claude"

    def run(self, v, rounds, wid="worker81", kind="fix", dry="false", second="fix2", hook="", stored=()):
        for n in stored:
            open(f"{self.store}/{n}", "w").close()
        script = (DRIVER.replace("__FN__", v.fn).replace("__BEFORE__", v.before).replace("__AFTER__", v.after).replace("__END__", v.end))
        script = script.replace("__LIB__", "/usr/local/lib")
        if not RUNNER:
            script = script.replace("/usr/local/lib", self.lib)
        path = f"{self.top}/driver-{wid or 'worker1'}-{rounds[0].split(':')[0]}.sh"
        put(path, script)
        env = dict(os.environ, HOME=self.home, RUNNER_TEMP=self.rt, PATH=f"{self.top}/bin" + os.pathsep + os.environ["PATH"], T_OUT=self.out, T_STORE=self.store,
                   T_KIND=kind, T_DRY=dry, T_WID=wid, T_SECOND=second, T_ROUNDS=" ".join(rounds), T_HOOK=hook, GITHUB_RUN_ID="1")
        r = subprocess.run([BASH, path], env=env, capture_output=True, text=True, timeout=300)
        return r.returncode, r.stdout + r.stderr

    def seen(self, area):
        p = f"{self.out}/seen-{area}"
        return open(p, encoding="utf-8", newline="").read() if os.path.exists(p) else None

    def left(self, wid):
        """What a round must not leave behind for this worker id."""
        bad = []
        f = self.cfg(wid) + "/CLAUDE.md"
        if os.path.lexists(f):
            bad.append("CLAUDE.md")
        for d, names in (("repair-page", (f"{wid}.note", f"{wid}.pr")), ("repair-kept", (f"{wid}.placed", f"{wid}.note", f"{wid}.both", f"{wid}.lane", f"{wid}.in"))):
            bad += [f"{d}/{n}" for n in names if os.path.lexists(f"{self.rt}/{d}/{n}")]
        bad += [n for n in os.listdir(self.rt) if n.startswith("repeat-note-")]
        bad += [f"repair-page/{n}" for n in (os.listdir(f"{self.rt}/repair-page") if os.path.isdir(f"{self.rt}/repair-page") else []) if n.endswith(".md")]
        return bad


def put(path, text, mode=None):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    if mode:
        os.chmod(path, mode)


def sudo(*args):
    return subprocess.run(["sudo", "-n", *args], capture_output=True, text=True, timeout=120)


def lib_put(lib, name, text, mode="0444"):
    """One file of /usr/local/lib (runner: root's, as on a real machine; PC: the scratch folder, that path replaced in the text)."""
    if RUNNER:
        tmp = os.path.join(os.environ["RUNNER_TEMP"], "lib-" + name)
        put(tmp, text)
        r = sudo("install", "-o", "root", "-g", "root", "-m", mode, tmp, f"/usr/local/lib/{name}")
        if r.returncode:
            sys.exit(f"test_repeat_note: REFUSED: cannot install {name}: {r.stderr.strip()[:200]}")
    else:
        put(f"{lib}/{name}", text.replace("/usr/local/lib", lib))


def lib_rm(lib, name):
    if RUNNER:
        sudo("rm", "-f", f"/usr/local/lib/{name}")
    elif os.path.exists(f"{lib}/{name}"):
        os.remove(f"{lib}/{name}")


def fetch(branch, path):
    if RUNNER:
        with urllib.request.urlopen(RAW % (branch, path), timeout=30) as r:
            return r.read().decode("utf-8")
    r = subprocess.run(["git", "-C", HERE, "show", f"{branch}:{path}"], capture_output=True, timeout=60)
    if r.returncode:
        raise OSError(r.stderr.decode("utf-8", "replace").strip()[:200])
    return r.stdout.decode("utf-8")


def variant_here():
    files = {}
    for n in ("repeat-note.txt", "keepfix.sh", "keepfix-note.txt", "repair-page.sh", "repair-page-note.txt"):
        p = os.path.join(HERE, "worker", n)
        if os.path.exists(p):
            files[n] = open(p, encoding="utf-8", newline="").read()
    return Variant("this checkout", open(os.path.join(HERE, ".github", "workflows", "tc-worker.yml"), encoding="utf-8", newline="").read(), files)


def variant_other(branch):
    files = {n: fetch(branch, "worker/" + n) for n in ("repeat-note.txt", "keepfix.sh", "keepfix-note.txt")}
    for n in ("repair-page.sh", "repair-page-note.txt"):
        try:
            files[n] = fetch(branch, "worker/" + n)
        except OSError:
            pass
    return Variant(branch, fetch(branch, ".github/workflows/tc-worker.yml"), files)


def page_note(v, box, pr):
    return v.files["repair-page-note.txt"].replace("__PR__", pr).replace("__PAGE__", f"{box.rt}/repair-page/{pr}.md").replace("__HEAD__", SHA)


def kept_note(v, box, pr):
    return (v.files["keepfix-note.txt"].replace("__PR__", pr).replace("__FILES__", f"{box.rt}/repair-kept/{pr}").replace("__HEAD__", SHA)
            .replace("__COUNT__", "2").replace("__AGE__", "7"))


def cases(v, top, lib, tag):
    """Points 1-5 and 7-9 for one variant; returns the list of (name, function)."""
    note = v.note
    jobs = []

    def job(f):
        jobs.append(f)
        return f

    @job
    def alone():
        for wid, second, area in (("worker81", "fix2", "fix101"), ("worker82", "fix2", "fix102"), ("", "", "fix103"), ("worker901", "any7", "fix104")):
            b = Box(top, lib, f"{tag}-alone-{area}")
            rc, out = b.run(v, [f"{area}:false"], wid=wid, second=second)
            w = wid or "worker1"
            ok = rc == 0 and b.seen(area) == note and re.search(PLACED % (area, w, "alone"), out) and not b.left(w) and out.count("repeated rubrics") == 1
            point(f"{tag} 1 alone, {w}: the agent finds exactly the note; nothing is left after the round", ok, "" if ok else f"rc {rc} left {b.left(w)} out {out!r}")

    @job
    def kept():
        b = Box(top, lib, f"{tag}-kept")
        rc, out = b.run(v, ["fix301:false"], stored=["301"])
        want = kept_note(v, b, "301") + "\n" + note
        ok = (rc == 0 and b.seen("fix301") == want and "stored work of an earlier repair of fix301 handed to worker81: 2 files" in out
              and re.search(PLACED % ("fix301", "worker81", "below the 7 lines of the notes already there"), out) and not b.left("worker81"))
        point(f"{tag} 3 below the note of kept repairs; kept repairs remove the file", ok, "" if ok else f"rc {rc} left {b.left('worker81')} out {out!r} seen {b.seen('fix301')!r}")

    @job
    def foreign():
        for kind in ("file", "link", "folder"):
            b = Box(top, lib, f"{tag}-foreign-{kind}")
            c = b.cfg("worker81")
            os.makedirs(c)
            if kind == "file":
                put(c + "/CLAUDE.md", "someone else's file\n")
            elif kind == "folder":
                os.makedirs(c + "/CLAUDE.md")
            else:
                put(c + "/target.md", "someone else's file\n")
                try:
                    os.symlink(c + "/target.md", c + "/CLAUDE.md")
                except OSError:
                    print(f"SKIP {tag} 5 link: this system makes no links")
                    continue
            rc, out = b.run(v, ["fix501:false"])
            same = (os.path.isdir(c + "/CLAUDE.md") if kind == "folder" else open(c + "/CLAUDE.md").read() == "someone else's file\n" and (kind == "file") != os.path.islink(c + "/CLAUDE.md"))
            ok = rc == 0 and same and NONE % ("fix501", HOLDS) in out and "placed for" not in out and note not in (b.seen("fix501") or "")
            point(f"{tag} 5 another {kind} in its place: untouched, one line, the round goes on", ok, "" if ok else f"rc {rc} out {out!r}")

    @job
    def nofolder():
        b = Box(top, lib, f"{tag}-nofolder")
        os.makedirs(os.path.dirname(os.path.dirname(b.cfg("worker81"))))
        put(os.path.dirname(b.cfg("worker81")), "a file where the folder should be\n")
        rc, out = b.run(v, ["fix701:false"])
        ok = rc == 0 and NONE % ("fix701", "the note could not be placed") in out and b.seen("fix701") is None and os.path.isfile(os.path.dirname(b.cfg("worker81")))
        point(f"{tag} 7 the folder cannot be made: one line, the round goes on", ok, "" if ok else f"rc {rc} out {out!r}")

    @job
    def quiet():
        for kind, dry, area in (("roadmap", "false", "any7"), ("fix", "true", "fix901")):
            b = Box(top, lib, f"{tag}-quiet-{kind}-{dry}")
            rc, out = b.run(v, [f"{area}:false"], wid="worker7" if kind == "roadmap" else "worker81", kind=kind, dry=dry)
            ok = rc == 0 and "repeated rubrics" not in out and b.seen(area) is None and not os.path.exists(b.cfg("worker7")) and not os.path.exists(b.cfg("worker81"))
            point(f"{tag} 9 kind {kind}, dry run {dry}: nothing placed, not a word", ok, "" if ok else f"rc {rc} out {out!r}")

    if v.page:
        @job
        def page():
            b = Box(top, lib, f"{tag}-page")
            rc, out = b.run(v, ["fix201:true"])
            want = page_note(v, b, "201") + "\n" + note
            ok = (rc == 0 and b.seen("fix201") == want and "repair page for fix201: " in out and "note placed for worker81" in out
                  and re.search(PLACED % ("fix201", "worker81", "below the 7 lines of the notes already there"), out)
                  and "repair page: the note for worker81 was in place until the end of the round" in out and not b.left("worker81"))
            point(f"{tag} 2 below the page trial's note; its check says in place until the end; nothing is left", ok, "" if ok else f"rc {rc} left {b.left('worker81')} out {out!r}")

        @job
        def both():
            b = Box(top, lib, f"{tag}-both")
            rc, out = b.run(v, ["fix401:true"], stored=["401"])
            want = page_note(v, b, "401") + "\n" + kept_note(v, b, "401") + "\n" + note
            ok = (rc == 0 and b.seen("fix401") == want and re.search(PLACED % ("fix401", "worker81", "below the 15 lines of the notes already there"), out)
                  and "repair page: the note for worker81 was in place until the end of the round" in out and "handed to worker81" in out and not b.left("worker81"))
            point(f"{tag} 4 below both notes; the trial's check says in place until the end; nothing is left", ok, "" if ok else f"rc {rc} left {b.left('worker81')} out {out!r} seen {b.seen('fix401')!r}")

        @job
        def rounds():
            b = Box(top, lib, f"{tag}-rounds")
            rc, out = b.run(v, ["fix801:false", "fix802:true", "fix803:false"], stored=["803"])
            ok = (rc == 0 and b.seen("fix801") == note and b.seen("fix802") == page_note(v, b, "802") + "\n" + note
                  and b.seen("fix803") == kept_note(v, b, "803") + "\n" + note and "no repair page" not in out and "is not handed over" not in out
                  and out.count("note on repeated rubrics placed for") == 3 and not b.left("worker81"))
            point(f"{tag} 8 three rounds of one lane (alone, with the page, with kept work): each finds the folder free", ok, "" if ok else f"rc {rc} left {b.left('worker81')} out {out!r}")

        @job
        def lanes():
            b = Box(top, lib, f"{tag}-lanes")
            with concurrent.futures.ThreadPoolExecutor(2) as ex:
                a = ex.submit(b.run, v, ["fix811:true"], "worker81", "fix", "false", "fix2", "sleep 3", ["811"])
                c = ex.submit(b.run, v, ["fix812:false"], "worker82", "fix", "false", "fix2", "sleep 3")
                (rc1, out1), (rc2, out2) = a.result(), c.result()
            ok = (rc1 == 0 and rc2 == 0 and b.seen("fix811") == page_note(v, b, "811") + "\n" + kept_note(v, b, "811") + "\n" + note and b.seen("fix812") == note
                  and not b.left("worker81") and not b.left("worker82"))
            point(f"{tag} 8 two lanes at the same moment (one with both notes, one alone): each agent finds its own", ok, "" if ok else f"{rc1} {rc2} {out1!r} {out2!r}")

        if RUNNER:
            @job
            def nocopy():
                b = Box(top, lib, f"{tag}-nocopy")
                c = b.cfg("worker81")
                os.makedirs(c)
                os.makedirs(f"{b.rt}/repair-page")
                put(c + "/CLAUDE.md", "the trial's note\n")
                put(f"{b.rt}/repair-page/worker81.note", "the trial's note\n", 0o444)
                rc, out = b.run(v, ["fix702:false"])
                ok = (rc == 0 and NONE % ("fix702", "the note could not be placed") in out and open(c + "/CLAUDE.md").read() == "the trial's note\n"
                      and open(f"{b.rt}/repair-page/worker81.note").read() == "the trial's note\n" and b.seen("fix702") == "the trial's note\n")
                point(f"{tag} 7 the trial's copy cannot be written: one line, file and copy as before", ok, "" if ok else f"rc {rc} out {out!r}")
    return jobs


def last(v, top, lib, tag):
    """Point 6: no note on the machine, an empty one. Changes the shared folder, so it runs alone and puts the note back."""
    for kind in ("missing", "empty"):
        lib_rm(lib, "tc-repeat-note.txt")
        if kind == "empty":
            lib_put(lib, "tc-repeat-note.txt", "")
        b = Box(top, lib, f"{tag}-nonote-{kind}")
        rc, out = b.run(v, ["fix601:false"])
        ok = rc == 0 and NONE % ("fix601", "the note is not on this machine") in out and b.seen("fix601") is None and not b.left("worker81")
        point(f"{tag} 6 the note is {kind} on the machine: one line, nothing placed", ok, "" if ok else f"rc {rc} out {out!r}")
    lib_put(lib, "tc-repeat-note.txt", v.note)


def order(v, tag):
    wf = v.wf
    body = one(r"^(          round\(\) \{.*?\n          \}\n)", wf, "the function round", re.M | re.S)
    marks = [("the page trial's make", 'tc-repair-page.sh make'), ("kept repairs' begin", 'bash "$kf" begin'), ("the repair note", 'repeatnote "${WID:-worker1}" "$area"'),
             ("the start of the worker", 'tauceti work "${args[@]}"'), ("the removal", '[ -z "$rn" ] || rm -f "$rn"'), ("the page trial's check", 'tc-repair-page.sh check'),
             ("the return", "return $rc")]
    at = [(name, body.find(mark)) for name, mark in marks if v.page or "page trial" not in name]
    ok = all(p >= 0 for _, p in at) and [p for _, p in at] == sorted(p for _, p in at) and body.count("repeatnote") == 1 and wf.count("repeatnote") == 3
    point(f"{tag} 10 order in round(): " + " < ".join(n for n, _ in at), ok, "" if ok else str(at))
    ok = wf.find("          repeatnote() {") < wf.find("          round() {") and wf.find("- name: Repair note (a rubric that is red again)") < wf.find("- name: Worker round")
    point(f"{tag} 10 the function stands before round(), the install step before the step Worker round", ok)
    for name in ("Worker round", "Repair note (a rubric that is red again)"):
        r = subprocess.run([BASH, "-n"], input=step(wf, name), capture_output=True, text=True, timeout=60)
        point(f"{tag} 10 bash -n of the step {name}", r.returncode == 0, r.stderr.strip()[:300])
    try:
        import yaml
    except ImportError:
        print(f"SKIP {tag} 10 YAML: no parser here")
    else:
        try:
            steps = yaml.safe_load(wf)["jobs"]
            steps = next(iter(steps.values()))["steps"]
            mine = [s for s in steps if s.get("name") == "Repair note (a rubric that is red again)"]
            ok = len(mine) == 1 and mine[0].get("continue-on-error") is True and mine[0]["run"].strip() == v.install.strip() and "secrets." not in str(mine[0])
        except Exception as e:  # noqa: BLE001
            ok = False
            print("   ", e)
        point(f"{tag} 10 the workflow is sound YAML; the install step cannot fail the job and gets no secret", ok)


def install(v, top):
    """Point 11, runner only: the install step as it stands."""
    env = dict(os.environ, SRC=f"https://raw.githubusercontent.com/{os.environ['GITHUB_REPOSITORY']}/{os.environ['GITHUB_SHA']}/worker")
    sudo("rm", "-f", "/usr/local/lib/tc-repeat-note.txt")
    r = subprocess.run([BASH, "-e", "-c", v.install], env=env, capture_output=True, text=True, timeout=400)
    f = "/usr/local/lib/tc-repeat-note.txt"
    st = os.stat(f) if os.path.exists(f) else None
    ok = (r.returncode == 0 and st is not None and st.st_uid == 0 and stat.S_IMODE(st.st_mode) == 0o444 and open(f, encoding="utf-8", newline="").read() == v.note
          and re.search(r"^tc-worker: note on repeated rubrics installed \(6 lines, sha256 %s\)$" % hashlib.sha256(v.note.encode()).hexdigest()[:12], r.stdout, re.M))
    point("11 the install step, word for word: root's file, mode 0444, the bytes of worker/repeat-note.txt of this commit", ok, "" if ok else f"rc {r.returncode} {r.stdout!r} {r.stderr[-300:]!r}")
    try:
        open(f, "a").close()
        point("11 the job's user cannot change the installed note", False)
    except OSError:
        point("11 the job's user cannot change the installed note", True)
    env["SRC"] += "/no-such-folder"
    r = subprocess.run([BASH, "-e", "-c", v.install.replace("--retry-max-time 240", "--retry-max-time 5")], env=env, capture_output=True, text=True, timeout=400)   # the one change: 5 s of retries instead of 240
    ok = r.returncode == 0 and not os.path.exists(f) and "tc-worker: no note on repeated rubrics on this machine; every repair runs as before" in r.stdout
    point("11 the install step without the file on the server: no note on the machine, one line, exit 0", ok, "" if ok else f"rc {r.returncode} {r.stdout!r}")


SEED = r'''
import sys
from pathlib import Path
from tauceti_worker.agents import seed_worker_claude_config as seed
iso, real, note = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]).read_bytes()
(iso / "CLAUDE.md").write_bytes(note)
seed(real, iso); seed(None, iso)
f = iso / "CLAUDE.md"
ok = f.is_file() and not f.is_symlink() and f.read_bytes() == note
print("after the official worker's seeding the agent's folder holds", sorted(p.name for p in iso.iterdir()), "- note unchanged:", ok)
try:
    from tauceti_worker.agents import _worker_iso_home
except ImportError:
    print("the official worker no longer names the folder in the way this test asks for it"); sys.exit(3)
for w in ("worker1", "worker81", "worker901"):
    there = str(_worker_iso_home(w) / ".claude")
    want = str(Path.home() / ".local/share/tauceti/state" / w / "home/.claude")
    print("the official worker's folder for the agent of", w, "is the folder of the note:", there == want)
    ok = ok and there == want
sys.exit(0 if ok else 1)
'''


def official(v, top):
    """Point 12, runner only: the official worker's own code, installed as the workflow installs it."""
    sh = ("( command -v uv > /dev/null || timeout 180 pipx install uv > /dev/null 2>&1 || timeout 180 pip install --user --break-system-packages uv > /dev/null 2>&1\n"
          "  timeout 300 uv tool install git+https://github.com/TauCetiProject/TauCetiWorker 2>&1 | tail -2 )\n"
          'mkdir -p "$1/iso" "$1/real"; "$(uv tool dir)/tauceti/bin/python" -I - "$1/iso" "$1/real" "$2" <<\'PY\'\n' + SEED + "PY\n")
    d = os.path.join(top, "official")
    os.makedirs(d)
    put(d + "/note", v.note)
    env = dict(os.environ, PATH=os.path.expanduser("~/.local/bin") + os.pathsep + os.environ["PATH"], TAUCETI_INHERIT_CLAUDE_CONFIG="0")
    r = subprocess.run([BASH, "-c", sh, "sh", d, d + "/note"], env=env, capture_output=True, text=True, timeout=700)
    print(r.stdout.strip())
    point("12 the official worker's own code: the note's folder is the agent's, and its seeding leaves the note as it is", r.returncode == 0, r.stderr.strip()[-300:] if r.returncode else "")


def main():
    other = sys.argv[1] if len(sys.argv) > 1 else OTHER
    top = tempfile.mkdtemp(prefix="repeat-test-", dir=os.environ.get("RUNNER_TEMP")).replace("\\", "/")
    lib = f"{top}/lib"
    os.makedirs(lib)
    try:
        here = variant_here()
        print(f"this checkout: note sha256 {hashlib.sha256(here.note.encode()).hexdigest()[:12]}, page trial: {here.page}; {'runner, /usr/local/lib' if RUNNER else 'PC, /usr/local/lib replaced by ' + lib}")
        variants = [("A", here)]
        try:
            there = variant_other(other)
        except OSError as e:
            point(f"0 the other prepared branch ({other}) can be read", False, str(e))
        else:
            variants.append(("B", there))
            point(f"0 same note on this checkout and on {other}", here.note == there.note)
            point(f"0 same function repeatnote on this checkout and on {other}", here.fn == there.fn)
            point(f"0 same install step on this checkout and on {other}", here.install == there.install)
            point(f"0 one of the two has the page trial, the other has not", here.page != there.page)
        point("0 the note: 6 lines, plain text, under 1000 bytes, no address, no link", here.note.count("\n") == 6 and here.note.isascii() and len(here.note) < 1000 and "@" not in here.note and "http" not in here.note)
        if RUNNER:
            install(here, top)
        for tag, v in variants:
            order(v, tag)
        pool = concurrent.futures.ThreadPoolExecutor(6)
        side = pool.submit(official, here, top) if RUNNER else None
        for tag, v in variants:
            # what a real machine has in /usr/local/lib, with stand-ins for the two python programs
            lib_put(lib, "tc-repeat-note.txt", v.note)
            lib_put(lib, "tc-keepfix.sh", v.files["keepfix.sh"], "0555")
            lib_put(lib, "tc-keepfix-note.txt", v.files["keepfix-note.txt"])
            lib_put(lib, "tc-keepfix.sh.ok", "")
            lib_put(lib, "tc-keepfix.py", 'import os, sys\nif sys.argv[1] != "take": sys.exit(3)\nos.makedirs(sys.argv[3], exist_ok=True)\nopen(os.path.join(sys.argv[3], "BASE"), "w").close()\nprint("2 10 7")\n')
            for n in ("tc-repair-page.sh", "tc-repair-page-note.txt", "tc-repair-page.ok", "tc-repair-page.py"):
                lib_rm(lib, n)
            if v.page:
                lib_put(lib, "tc-repair-page.sh", v.files["repair-page.sh"], "0555")
                lib_put(lib, "tc-repair-page-note.txt", v.files["repair-page-note.txt"])
                lib_put(lib, "tc-repair-page.ok", "")
                lib_put(lib, "tc-repair-page.py", 'import sys\na = sys.argv\nopen(a[a.index("--out") + 1], "w").write("# Repair page: pull request %s, head %s\\ntext\\n" % (a[a.index("--pr") + 1], "' + SHA + '"))\nprint("repair-page: ok 1 rubric, made up")\n')
            for f in [pool.submit(j) for j in cases(v, top, lib, tag)]:
                f.result()
            last(v, top, lib, tag)
        if side:
            side.result()
    finally:
        if RUNNER:
            for n in ("tc-repeat-note.txt", "tc-keepfix.sh", "tc-keepfix-note.txt", "tc-keepfix.sh.ok", "tc-keepfix.py", "tc-repair-page.sh", "tc-repair-page-note.txt", "tc-repair-page.ok", "tc-repair-page.py"):
                lib_rm(lib, n)
        shutil.rmtree(top, ignore_errors=True)
    bad = [n for n, ok in RESULTS if not ok]
    print(f"test_repeat_note: {len(RESULTS) - len(bad)} of {len(RESULTS)} points passed" + (f"; FAILED: {bad}" if bad else ""))
    sys.exit(1 if bad or not RESULTS else 0)


if __name__ == "__main__":
    main()
