"""Test of worker/targets.py and of the token count on a GitHub machine: no AI, no login, public data only."""
import collections, os, random, subprocess, sys, tempfile, time

here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["TAKEN_DIR"] = tempfile.mkdtemp(prefix="taken-")
sys.path.insert(0, os.path.join(here, "worker"))
import targets as G  # noqa: E402

bad = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name, flush=True)
    if not ok:
        bad.append(name)


# made-up folder
root = tempfile.mkdtemp()
for name, core, record in (("Aa", True, '[{"id":"Layer 1","state":"done"},{"id":"Layer 2","state":"partial","remaining":"the bound"}]'),
                           ("Bb", False, '[{"id":"Layer 1","state":"untouched"}]'),
                           ("Cc", True, '[{"id":"Layer 1","state":"untouched","remaining":"blocked on X"}]'),
                           ("Dd", True, 'broken')):
    os.mkdir(os.path.join(root, name))
    open(os.path.join(root, name, "metadata.toml"), "w").write("core = %s\n" % str(core).lower())
    open(os.path.join(root, name, "STATUS.md"), "w").write('<!--tauceti-coverage:v1 {"layers":%s}-->\n' % record)
check("only the open, unblocked layer of a core roadmap", [(x[1], x[2]) for x in G.layers(root)] == [("Aa", "Layer 2")])
text = "# T\n## Layer 1: a\nx\n### 1.1 b\ny\n## Layer 12: c\nz\n## Layer 2\nw"
os.mkdir(os.path.join(root, "Ee"))
open(os.path.join(root, "Ee", "metadata.toml"), "w").write("core = true\n")
open(os.path.join(root, "Ee", "STATUS.md"), "w").write('<!--tauceti-coverage:v1 {"layers":[{"id":"1","state":"untouched"},{"id":"2","state":"done"},{"id":"3","state":"untouched"}]}-->')
check("an untouched layer only after groundwork", [x[2] for x in G.layers(root) if x[1] == "Ee"] == ["3"])
check("place of Layer 1 with its parts", G.place(text, "Layer 1") == (2, 5))
check("Layer 2 is not Layer 12", G.place(text, "Layer 2") == (8, 9))
items = [("d", "R%d" % i, "Layer %d" % j, "partial", "") for i in range(50) for j in range(1 + i % 3)]
got = G.draw(items, 6, {"r1"}, "R2 is mine", random.Random(1))
check("six different roadmaps", len({x[1] for x in got}) == 6)
real, G.is_claimed = G.is_claimed, lambda name, refs: name == "R1"
seen = collections.Counter(x[1] for s in range(400) for x in G.draw(items, 6, set(), "R2 is mine", random.Random(s)))
check("claimed and assigned ones never come", not seen["R1"] and not seen["R2"])
check("all others come", len(seen) == 48)
G.is_claimed = real

# the real roadmaps
folder = tempfile.mkdtemp()
subprocess.run(["git", "clone", "-q", "--depth", "1", "https://github.com/TauCetiProject/TauCetiRoadmap", folder], check=True, timeout=600)
base = os.path.join(folder, "TauCetiRoadmap")
every = G.layers(base)
found = sum(1 for x in every if G.place(G.read(os.path.join(x[0], "README.md")), x[2])[0])
print(f"{len(every)} open layers in {len({x[1] for x in every})} roadmaps, heading found for {found}", flush=True)
check("many open layers", len(every) > 2500)
check("nearly every heading found", found > 0.9 * len(every))
sizes = []
for seed in ("a", "b", "c"):
    t = time.time()
    r = subprocess.run([sys.executable, "-I", "-X", "utf8", os.path.join(here, "worker", "targets.py"), base, "--seed", seed],
                       capture_output=True, text=True, timeout=600)
    sizes.append(len(r.stdout))
    print(f"--- seed {seed}: exit {r.returncode}, {time.time() - t:.0f} s, {len(r.stdout)} characters {r.stderr[-1500:]}", flush=True)
    check("run " + seed, r.returncode == 0 and r.stdout.count("\n=== ") == 6)
    if seed == "a":
        print(r.stdout[:9000], flush=True)
check("fits into 25000 characters", max(sizes) <= 25000)
print("ALL GOOD" if not bad else "FAILED: " + "; ".join(bad))
sys.exit(bool(bad))
