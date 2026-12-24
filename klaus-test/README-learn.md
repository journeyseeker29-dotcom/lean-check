# Klaus learn job (DESIGN point 10) - draft by Grok, 2026-12-24, second version

Files: `klaus-learn.yml` (goes to `.github/workflows/`), `piece/learnrun.py`. Test used on GitHub: `klaus-test/test_learn.py`
(only on branch `grok-learn` of lean-check, not meant for install). Klaus stays off until it is fully built and tested.

## How the two jobs connect
1. The conductor, after a fix or a conflict, cleans the words and writes branch `learn/<id>` of lean-check: one commit on `<base>`
   that adds only `.learn/case.json`:
   `{"kind": "fix"|"conflict", "findings": [{"rubric": ..., "text": ...}], "mistake": [[lean text, body text], ...]}`.
   **`.learn/case.json` must pass the same word filter as below before it is pushed** (conductor side): lean-check is public, so the
   findings and the mistake examples are public from that push, before judge ever runs. The mistake examples must be cleaned too
   ("another pull request" instead of a number), otherwise the added example that judge demands holds the word and every outcome is
   refused. Then the conductor starts `klaus-learn.yml` once with id, kind, base, case (full shas) and waits for it.
2. Job `learn` (Claude, CLAUDE_CODE_OAUTH_TOKEN in one step, no GitHub login, `contents: read`): as before. Claude gets Read, Edit,
   Write, Grep, Glob, no shell; permissions allow edits only in `piece/checks/*.py` and `piece/guide.md`. Read is denied for
   `/proc`, `/sys`, `~/.claude/**` and `$STATE/**` (settings, stream). LEARN_MIN is 12; the job limit is 20 minutes.
   `pack` puts every changed allowed file into the artifact `learn-out`. The job prints its whole minutes.
3. Job `land` (another machine, no Claude, limit 10 minutes, `contents: write`): `judge` reads the artifact itself:
   - only `piece/checks/<lower case name>.py` and `piece/guide.md`, plain files, nothing else, no link, no new folder, no delete;
   - no file over 200 kB or with something that looks like a secret;
   - **word filter**: every ADDED line of the guide and every changed check (whole file) is checked for the account name, the private
     repository names, `C:/` or `C:\`, `/home/`, `#\d{4,}` and `webhook` (case does not matter). The names are not written in the
     public file: it holds only sha256 of the lower-case words, compared word by word (also the parts of a hyphenated word).
     A hit is `refused:words`; the log names the code and the file, never the matched text;
   - **code rule** (ast, nothing is run): a changed check has at module level only a docstring, assignments, functions and `import re`
     (only `re`, no `as`, no other import anywhere); no Name or Attribute starting with a double underscore; none of open, exec,
     eval, compile, __import__, getattr, setattr, delattr, vars, globals, locals, breakpoint, input as a name, and none of them as an
     attribute except `re.compile`; of `re` only compile, search, match, fullmatch, findall, finditer, split, sub, subn, escape and
     the flags I, M, S, X, IGNORECASE, MULTILINE, DOTALL, VERBOSE; the bare name `re` only as the left side of such an attribute.
     A hit is `refused:code`. All 7 current checks pass it. It lowers the risk, it does not prove a check honest;
   - for each changed check, `fires_on` and `silent_on` read as literals: every old example still there, unchanged, in the same order;
   - the guide keeps every old line;
   - when a check changed, one of the case's `mistake` examples is among the added examples;
   - the selftest in the box is green, a `silent_on` example is not hit, and the examples that run equal the literals written.
4. **Landing on main, by the job itself.** On `commit`, `land`:
   - if a commit on main already has the line `Learn-Id: <id>` (a retry after a crash), it answers `learn: landed <that sha>` and
     pushes nothing;
   - if main is still BASE: one commit on BASE with only the judged files, pushed to main without force (fast-forward);
   - if main moved: for each judged file that main also changed, a three-way merge of that file against BASE; a conflict or a delete
     is `refused:moved`. If anything in `piece/` moved (the selftest also depends on lessons.py and landed.json), judge runs again
     once on the merged tree against main. If only files outside `piece/` moved, it is a plain rebase, no second judge;
   - the commit has the line `Learn-Id: <id>`, parent = the head of main, and is pushed to `refs/heads/main` without force;
   - if the push is rejected, it fetches and repeats the merge and the judging once; if that push is rejected too, `refused:moved`.
     There is no concurrency group (GitHub keeps only one waiting run per group and cancels the older one).
   There is no branch `learn/landed-<id>` any more.

## The answer
The last line of the log of job `land` is always one of:
`learn: landed <40-character sha>` | `learn: ledger` | `learn: refused:<code>`.
No such line = the run failed (crash, timeout, push refused without main moving) and is retried; it is not a ledger row.
If the conductor's wait ends before the run ends, the outcome is `pending`, not refused (conductor side).

Case 4, refused keeps the lesson: on `refused:<code>` the conductor writes the ledger row with outcome `refused:<code>`, like on
`ledger`, so no lesson is lost silently. Codes: `words`, `code`, `moved`, `examples`, `mistake`, `guide`, `literal`, `parse`,
`mismatch`, `selftest`, `path`, `secret`, `outside`, `artifact`, `box`, `case`.

## What landing needs, and how it is limited
- Job `land` asks `permissions: contents: write` (job `learn` stays `contents: read`). That is the repository's own short-lived
  token, no new secret. The default workflow permission of lean-check is read; a job may raise its own to write unless the repository
  setting forbids it. main has no branch protection rule and no ruleset (checked 2026-12-24).
- GitHub cannot limit `contents: write` to some paths. The limit to `piece/checks/*.py` and `piece/guide.md` is in the code: the
  commit is main's tree with only the judged files replaced, and every path is checked with `allowed()` again before it is written;
  the push is never forced, so nothing on main is rewritten. Started only by workflow_dispatch of the owner.
- Not tested: a real push to main of lean-check by the workflow (the workflow is not on main, and a test must not push to main).
  The landing logic is tested against a made-up bare repository inside the test.

## The box
`learnrun.py` still builds its own bwrap box. Condition 5 says use `piece/box.py`; `piece/box.py` is not on lean-check (grok-learn
or main) yet, so this stays as is until it exists.

## Tested on GitHub (branch grok-learn, dispatch-only try.yml, made-up data)
See the message that comes with this version.

## Not tested
- The workflow `klaus-learn.yml` itself: it is not on main, so it cannot be dispatched from a branch. YAML parses.
- Claude in job 1: the prompt, the permissions and the new Read denies, the hook at every save, the time limit.
- The upload/download of the artifact between the jobs.
