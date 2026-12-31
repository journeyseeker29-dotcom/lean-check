"""Prints 45 open layers of the public roadmap (name, state, what remains), for choosing a target by hand. No AI, no login."""
import os, random, subprocess, sys, tempfile

here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["TAKEN_DIR"] = tempfile.mkdtemp(prefix="taken-")
sys.path.insert(0, os.path.join(here, "worker"))
import targets as G  # noqa: E402

d = tempfile.mkdtemp()
subprocess.run(["git", "clone", "-q", "--depth=1", "https://github.com/TauCetiProject/TauCetiRoadmap", d], check=True)
L = [x for x in G.layers(os.path.join(d, "TauCetiRoadmap")) if x[3] == "partial" and 60 < len(x[4]) < 420]
refs = G.claimed()
wanted = G.intentions()
print("layers", len(L), "claims read", refs is not None, "intentions read", wanted is not None)
for x in G.draw(L, 45, refs, wanted, random.SystemRandom()):
    print("##", x[1], "|", x[2], "|", x[4][:420].replace("\n", " "))
print("ALL GOOD")
