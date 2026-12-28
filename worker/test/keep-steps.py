"""keep-steps.py <tc-worker.yml> <step name> [<name of an embedded file>]: prints the `run` script of one step of the workflow,
or, with a third argument such as keep.py, the text that the script writes into that file (cat > ... <<'PY' ... PY).
Used by the tests of kept work, so that they run the workflow's own text and no copy of it. Reads one file, runs nothing."""
import re, sys


def step(text, name):
    lines = text.split("\n")
    start = lines.index(f"      - name: {name}")
    run = next(i for i in range(start + 1, len(lines)) if lines[i] == "        run: |")
    assert not any(l.startswith("      - ") for l in lines[start + 1:run]), "the step has no run script"
    out = []
    for line in lines[run + 1:]:
        if line.strip() and not line.startswith(" " * 10):
            break
        out.append(line[10:])
    return "\n".join(out).rstrip("\n") + "\n"


def embedded(script, name):
    m = re.search(r"cat > \"\$RUNNER_TEMP/%s\" <<'PY'\n(.*?)\nPY\n" % re.escape(name), script, re.S)
    return m.group(1) + "\n"


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as f:
        body = step(f.read(), sys.argv[2])
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    sys.stdout.write(embedded(body, sys.argv[3]) if len(sys.argv) > 3 else body)
