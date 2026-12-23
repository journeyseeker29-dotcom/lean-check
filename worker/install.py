"""Install worker/CLAUDE.md as the official worker's standing instructions on a fresh runner.

usage: <the worker's python> -I -X utf8 install.py <CLAUDE.md>

The worker hides the operator's ~/.claude/CLAUDE.md from its agent unless TAUCETI_INHERIT_CLAUDE_CONFIG=1. That
switch links three things into the agent's config directory: CLAUDE.md, settings.json and skills; and it drops the
settings.json the worker otherwise generates. So this script writes the first, copies the worker's own generated
settings.json as the second (the agent keeps the settings it has without the switch), and refuses if anything else is
there. It then runs the worker's own seeding function on a scratch directory and refuses unless the agent would see
exactly these two files. Every refusal happens before an agent starts. Prints line count and hash, never content.
"""

import hashlib
import os
import sys
import tempfile
from pathlib import Path

SWITCH = "TAUCETI_INHERIT_CLAUDE_CONFIG"


def refuse(why: str) -> None:
    sys.exit(f"::error::tc-worker: REFUSED: worker instructions: {why} (instructions=false runs without them)")


def main() -> None:
    text = Path(sys.argv[1]).read_bytes()
    if not text.strip():
        refuse("the instruction file is empty")
    try:
        from tauceti_worker.agents import seed_worker_claude_config as seed
    except ImportError as e:
        refuse(f"cannot load the worker's seeding function: {e}")
    home = Path(os.environ["HOME"]) / ".claude"
    for name in ("CLAUDE.md", "settings.json", "skills"):
        if os.path.lexists(home / name):
            refuse(f"~/.claude/{name} exists already; only this repository's file may reach the agent")
    home.mkdir(exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        plain, linked = Path(tmp, "plain"), Path(tmp, "linked")
        plain.mkdir()
        linked.mkdir()
        os.environ.pop(SWITCH, None)
        seed(home, plain)
        if not (plain / "settings.json").is_file():
            refuse("the worker no longer generates a settings.json to keep")
        settings = (plain / "settings.json").read_bytes()
        (home / "CLAUDE.md").write_bytes(text)
        (home / "settings.json").write_bytes(settings)
        os.environ[SWITCH] = "1"
        seed(home, linked)
        seen = {p.name: p.read_bytes() for p in linked.iterdir() if p.is_file()}
        if seen != {"CLAUDE.md": text, "settings.json": settings}:
            refuse(f"the agent would see {sorted(p.name for p in linked.iterdir())} instead of the two files")
    print(
        f"tc-worker: worker instructions {len(text.splitlines())} lines, "
        f"sha256 {hashlib.sha256(text).hexdigest()[:12]}"
    )


main()
