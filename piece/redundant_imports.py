"""redundant_imports.py <TauCeti sha> <Module.Name>...    run inside a TauCeti clone; text scan of import lines, no Lean

Prints `WARN <module>: import X is redundant, already passed on by Y` for each import that another import of the same file
already passes on. Module system: a file sees its own imports and what they re-export, and only `public import` re-exports.
`import all X` and `meta import X` are printed in that form (`meta import X is redundant`): a plain import that passes X on
does not replace them, so such a line is a hint only. A `meta import`, public or not, passes nothing on to a plain import.
Every finding is a WARN here; s0.sh runs this on the merge base and on the head and FAILs the new `import X` ones.
TauCeti files are read at the sha from the clone in the working directory, Mathlib at the commit that lake-manifest.json pins
at that sha, from BODYNAMES_MATHLIB (default ../mathlib4). A named module without a file at the sha is a WARN;
an imported one without a file passes nothing on.
Exit 0 = checked (warnings do not change it), 2 = refused (usage, a commit or a file that git cannot read): one line on
stderr, no summary. Nothing is fetched.
"""
import json, os, re, subprocess, sys

ENV = dict(os.environ, GIT_NO_LAZY_FETCH='1')
MATHLIB = os.environ.get('BODYNAMES_MATHLIB') or '../mathlib4'


class Refused(Exception):
    """No verdict can be given (exit 2)."""


class Commit:
    """The files of one commit of a repository."""
    def __init__(self, repo, sha):
        self.repo, self.sha = repo, sha
        try:
            self.p = subprocess.Popen(['git', '-C', repo, 'cat-file', '--batch'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, env=ENV)
        except OSError as e:
            raise Refused(f'cannot run git: {e}')
        if self.get(sha + '^{commit}') is None:
            raise Refused(f'commit {sha} is not in {os.path.abspath(repo)}')

    def get(self, name):
        """The object as text, None if git calls it missing."""
        try:
            self.p.stdin.write(name.encode() + b'\n')
            self.p.stdin.flush()
        except OSError:
            raise Refused(f'git cat-file does not run in {os.path.abspath(self.repo)}')
        head = self.p.stdout.readline().split()
        if head[-1:] == [b'missing']:
            return None
        if len(head) != 3 or not head[2].isdigit():
            raise Refused(f'git cat-file gave no answer for {name} in {os.path.abspath(self.repo)}')
        data = self.p.stdout.read(int(head[2]) + 1)
        if len(data) != int(head[2]) + 1:
            raise Refused(f'git cat-file stopped inside {name}')
        return data[:-1].decode('utf-8', 'replace')

    def read(self, path):
        """The text of a file, None if the commit has no such file. A file whose content is not in a partial clone is refused."""
        text = self.get(f'{self.sha}:{path}')
        if text is None:
            p = subprocess.run(['git', '-C', self.repo, 'ls-tree', '--full-tree', '--name-only', self.sha, '--', path], timeout=120, capture_output=True, env=ENV)
            if p.returncode or p.stdout.strip():
                raise Refused(f'{path} is in {self.sha[:10]}, but its content cannot be read (partial clone?)' if not p.returncode
                              else f"git ls-tree failed: {p.stderr.decode('utf-8', 'replace').strip()[-200:]}")
        return text


class Imports:
    def __init__(self, sha):
        self.tauceti, self.mathlib, self.cache = Commit('.', sha), None, {}

    def commit(self, root):
        if root == 'TauCeti':
            return self.tauceti
        if self.mathlib is None:
            try:
                pins = [p['rev'] for p in json.loads(self.tauceti.read('lake-manifest.json') or '{}')['packages'] if p['name'] == 'mathlib']
            except (ValueError, KeyError, TypeError):
                pins = []
            if len(pins) != 1:
                raise Refused(f'no Mathlib commit in lake-manifest.json at {self.tauceti.sha[:10]}')
            self.mathlib = Commit(MATHLIB, pins[0])
        return self.mathlib

    def of(self, module):
        """[(passed on to importers, 'import' / 'import all' / 'meta import', imported module)], None if there is no such file."""
        if module not in self.cache:
            root = module.split('.')[0]
            text = self.commit(root).read(module.replace('.', '/') + '.lean') if root in ('TauCeti', 'Mathlib') else None
            new = bool(re.search(r'^module\b', text or '', re.M))       # without the module system every import is passed on
            self.cache[module] = None if text is None else [
                (bool(a) or not new, f'{meta}import{every}', b)
                for a, meta, every, b in re.findall(r'^(public )?(meta )?import( all)? +(\S+)', text, re.M)]
        return self.cache[module]

    def passes_on(self, start, target):
        seen, todo = {start}, [start]
        while todo:
            x = todo.pop()
            if x == target:
                return True
            for public, form, y in self.of(x) or ():
                if public and form != 'meta import' and y not in seen:
                    seen.add(y)
                    todo.append(y)
        return False


def main(argv):
    if len(argv) < 2:
        raise Refused('usage: redundant_imports.py <TauCeti sha> <Module.Name>...')
    imports, n = Imports(argv[0]), 0
    for module in argv[1:]:
        own = imports.of(module)
        if own is None:
            print(f'WARN {module}: no such file at {argv[0][:10]}, not checked')
        for public, form, y in own or ():
            for public2, form2, z in own:
                if z != y and (public2 or not public) and (form2 != 'meta import' or form == form2) and imports.passes_on(z, y):
                    print(f'WARN {module}: {form} {y} is redundant, already passed on by {z}')
                    n += 1
                    break
    print(f'imports: {len(argv) - 1} file(s), {n} redundant import(s)')


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except Exception as e:
        print(f'redundant_imports.py: REFUSED - {e if isinstance(e, Refused) else repr(e)}', file=sys.stderr)
        sys.exit(2)
