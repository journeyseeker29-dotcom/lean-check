#!/bin/bash
# A made-up private repository on this machine, and a gh that only writes down what it is asked: the whole of klaus.yml runs without a login.
set -euo pipefail
T=$RUNNER_TEMP/made-up; P=$T/seed; mkdir -p "$P/piece" "$T/bin"; HERE=$(cd "$(dirname "$0")" && pwd)
# stand-ins, made up; REAL = a folder whose programs are taken instead, only ever set in a private repository
for x in klaus klaus_store klaus_start; do if [ -n "${REAL:-}" ] && [ -f "$REAL/$x.py" ]; then cp "$REAL/$x.py" "$P/piece/"; else cp "$HERE/made_up_$x.py" "$P/piece/$x.py"; fi; done
cat > "$P/piece/klaus.json" <<J
{"on": false, "stub": true, "person": ["python3", "-I", "{private}/say.py", "{subject}", "{text}"]}
J
printf 'import pathlib, sys\npathlib.Path("%s").open("a").write(repr(sys.argv[1:]) + "\\n")\n' "$T/board" > "$P/say.py"
g() { git -C "$P" -c user.name=t -c user.email=t@localhost "$@"; }
git init -q -b main "$P"; g add -A; g commit -q -m tools
case $PIECE in try-none) ;; *)                                                            # the stored piece
  g checkout -q --orphan "klaus/$PIECE"; g rm -rq --cached .; rm -rf "$T/b"; mkdir -p "$T/b/files/TauCeti" "$T/b/.piece"
  printf 'theorem secret_text : 1 = 1 := by\n  rfl\n' > "$T/b/files/TauCeti/Example.lean"; echo "Roadmap: Secret" > "$T/b/body.md"
  printf '{"id": "%s", "n": 0, "by": "", "at": 0, "command": ""}' "${ID:-}" > "$T/b/.piece/start.json"
  git -C "$P" --work-tree="$T/b" add -A -f; g commit -q -m "a piece"; git -C "$P" symbolic-ref HEAD refs/heads/main;;
esac
git clone -q --bare "$P" "$T/store.git"
printf '[url "file://%s/store.git"]\n\tinsteadOf = https://github.com/some-owner/private\n' "$T" | sudo tee /etc/gitconfig > /dev/null
[ "$PIECE-$GITHUB_JOB" != try-broken-klaus ] || rm -rf "$T/store.git"                      # the way to Klaus breaks off, on the first machine only
printf '#!/bin/bash\necho "$GH_TOKEN $*" >> %s/gh.log\ncase "$*" in *workflows/*/dispatches*) printf "HTTP/2.0 204 No Content\\n\\n";; *workflows/*/runs*) printf "HTTP/2.0 200 OK\\n\\n{\\"workflow_runs\\": []}";; esac\n' "$T" > "$T/bin/gh"; chmod +x "$T/bin/gh"; echo "$T/bin" >> "$GITHUB_PATH"
