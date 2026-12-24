"""importers.py [--union] <commit 40-hex> <Module.Name>...    run inside a TauCeti clone; text scan of import lines, no Lean

Transitive importer count of each module on that commit, one line per module. --union: one number only, the modules a full
build of a change to ALL of them compiles: the union of their transitive importers plus the modules themselves.
Exit 0 = counted, 2 = refused (usage, an unknown commit or module, a file that is not in the clone, git too slow): one line
on stderr, no number. Nothing is fetched.
"""
import collections, os, re, subprocess, sys, tempfile

TIMEOUT = 120           # s per git call; the scan takes about 2 s


class Refused(Exception):
    """No number can be given (exit 2)."""


def git(*a, ok=(0,)):
    """Output goes to files, not pipes: a killed git.exe can leave a child that holds a pipe open."""
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        p = subprocess.Popen(['git', '-c', 'core.quotepath=off', *a], stdout=out, stderr=err, env=dict(os.environ, GIT_NO_LAZY_FETCH='1'))
        try:
            rc = p.wait(TIMEOUT)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            raise Refused(f'git {a[0]} took more than {TIMEOUT} s')
        out.seek(0), err.seek(0)
        if rc not in ok:
            raise Refused(f"git {a[0]} failed: {err.read().decode('utf-8', 'replace').strip()[-200:]}")
        return out.read().decode('utf-8', 'replace')


def main(argv):
    union = argv[:1] == ['--union']
    ref, *mods = argv[union:] or ['']
    if not re.fullmatch(r'[0-9a-f]{40}', ref):
        raise Refused('give a 40-hex commit sha, not %r (a branch name would silently count 0)' % ref)
    if not mods:
        raise Refused('usage: importers.py [--union] <commit 40-hex> <Module.Name>...')
    paths = {m: m.replace('.', '/') + '.lean' for m in mods}
    there = set(git('ls-tree', '-z', '--name-only', ref, '--', *paths.values()).split('\0'))
    unknown = [m for m, p in paths.items() if p not in there]
    if unknown:
        raise Refused(f"no such module at {ref[:10]}: {', '.join(unknown)}")
    out = git('grep', '-E', '^(public |private |meta )*import TauCeti\\.', ref, '--', 'TauCeti', ok=(0, 1))
    rev = collections.defaultdict(set)
    for l in out.split('\n'):
        m = re.match(r'^[0-9a-f]+:(TauCeti/.+?)\.lean:(?:public |private |meta )*import (?:all )?(TauCeti\.[\w.\']+)', l)
        if m: rev[m.group(2)].add(m.group(1).replace('/', '.'))
    if not rev:
        raise Refused('no import lines found at %s (wrong directory?)' % ref)

    def importers(start):
        seen = set(); st = list(start)
        while st:
            for y in rev.get(st.pop(), ()):
                if y not in seen: seen.add(y); st.append(y)
        return seen
    if union:
        print(len(importers(mods) | set(mods)))
        return
    for mod in mods:
        n = len(importers([mod])); print(f'{mod}: {n} transitive importers, direct {len(rev.get(mod,()))}; runner estimate {(n+1)*9//4//60} min (rule 9/4 s per module; long lane max 8266 modules)')


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except Exception as e:
        print(f'importers.py: REFUSED - {e if isinstance(e, Refused) else repr(e)}', file=sys.stderr)
        sys.exit(2)
