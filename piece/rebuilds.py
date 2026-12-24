"""rebuilds.py <sha> <Module>...: how many modules Lake compiles again when these modules change.

A change passes on through `public import` only; a module with a plain `import` of a changed one is compiled again and
ends the chain. Every other importer is only replayed. Same count as in tc-verify.yml. Run inside the clone.
"""
import collections
import re
import subprocess
import sys

sha, mods = sys.argv[1], sys.argv[2:]
if not re.fullmatch(r"[0-9a-f]{40}", sha) or not mods:
    sys.exit("usage: rebuilds.py <40-hex sha> <Module>...")
out = subprocess.run(["git", "grep", "-E", r"^(public )?(meta )?import (all )?TauCeti", sha, "--", "TauCeti", "TauCeti.lean"],
                     capture_output=True, encoding="utf-8", check=True).stdout
public, every = collections.defaultdict(set), collections.defaultdict(set)
for line in out.splitlines():
    _, path, text = line.split(":", 2)
    module, name = path[:-5].replace("/", "."), re.sub(r"\s*--.*", "", text).split()[-1]
    every[name].add(module)
    if text.startswith("public"):
        public[name].add(module)
seen = set(mods)
todo = list(seen)
while todo:
    for m in public[todo.pop()] - seen:
        seen.add(m)
        todo.append(m)
print(len(seen.union(*(every[m] for m in seen))))
