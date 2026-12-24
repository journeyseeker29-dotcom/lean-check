#!/bin/bash
# A made-up private repository on this machine with a stand-in for conduct.py: klaus.yml runs from its first step to its last without a secret.
set -euo pipefail
T=$RUNNER_TEMP/made-up; mkdir -p "$T/seed/piece"; cp "$(dirname "$0")/made_up_conduct.py" "$T/seed/piece/conduct.py"
git init -q -b main "$T/seed"; git -C "$T/seed" add -A; git -C "$T/seed" -c user.name=t -c user.email=t@localhost commit -q -m tools
printf '[url "file://%s/seed"]\n\tinsteadOf = https://github.com/some-owner/private\n' "$T" | sudo tee /etc/gitconfig > /dev/null
[ "$PIECE-$GITHUB_JOB" != try-broken-klaus ] || rm -rf "$T/seed"      # the way to Klaus breaks off, on the first machine only
