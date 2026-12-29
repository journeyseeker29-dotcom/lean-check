"""step.py <workflow file> <step name>: prints the `run:` script of that step, as GitHub would run it (for tests with stand-ins)."""
import sys

lines = open(sys.argv[1], encoding="utf-8").read().replace("\r\n", "\n").split("\n")
start = [i for i, l in enumerate(lines) if l.strip() == "- name: " + sys.argv[2]]
if len(start) != 1:
    sys.exit("no single step of that name")
i = start[0] + 1
while not lines[i].strip().startswith("run: |"):
    if lines[i].strip().startswith("- "):
        sys.exit("the step has no run script")
    i += 1
indent = len(lines[i]) - len(lines[i].lstrip()) + 2
out = []
for l in lines[i + 1:]:
    if l.strip() and len(l) - len(l.lstrip()) < indent:
        break
    out.append(l[indent:])
sys.stdout.reconfigure(encoding="utf-8", newline="\n")
print("\n".join(out).rstrip("\n"))
