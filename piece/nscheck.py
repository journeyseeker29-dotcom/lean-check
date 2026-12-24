"""nscheck.py <base sha> <sha>    run inside a TauCeti clone; text scan, no Lean

WARN for each new public theorem whose first explicit argument is a hypothesis `h… : P …`, P a Mathlib predicate, while the
name has no component P: reviewers ask for `P.name`, so that `h.name` works. A hint, never a FAIL: argument
order and implications (`h : P → Q`) are skipped, explicit arguments from a `variable` line are not seen.
Exit 0 = checked, 2 = git failed.
"""
import os, re, subprocess, sys

ENV = dict(os.environ, GIT_NO_LAZY_FETCH='1')
MATHLIB = os.environ.get('BODYNAMES_MATHLIB') or '../mathlib4'
OPEN, CLOSE = '([{⦃⟨', ')]}⦄⟩'


def git(*a, repo='.', ok=(0,)):
    p = subprocess.run(['git', '-C', repo, '-c', 'core.quotepath=off', *a], capture_output=True, env=ENV, timeout=50)
    if p.returncode not in ok:
        sys.exit(print('git failed: ' + p.stderr.decode('utf-8', 'replace')[-200:], file=sys.stderr) or 2)
    return p.stdout.decode('utf-8', 'replace')


def strip(s):
    s = re.sub(r'/-.*?-/', lambda m: '\n' * m[0].count('\n'), s, flags=re.S)
    return re.sub(r'--[^\n]*', '', s)


def first_explicit(s):
    """(binder name, type) of the first explicit binder of the text after a theorem name, or None."""
    depth, start = 0, 0
    for i, c in enumerate(s):
        if c in OPEN:
            if depth == 0:
                start = i
            depth += 1
        elif c in CLOSE:
            depth -= 1
            if depth == 0 and s[start] == '(':
                name, _, typ = s[start + 1:i].partition(':')
                return name.split()[0] if name.split() else '', ' '.join(typ.split())
        elif c == ':' and depth == 0:
            return None
    return None


def theorems(text):
    """full name -> (head predicate of the first explicit hypothesis or None)"""
    out, stack, text = {}, [], strip(text)
    for m in re.finditer(r'(?m)^(?:(namespace|section|end)\b[ \t]*(\S*)|(?:@\[[^\]]*\]\s*)*((?:\w+ )*?)(?:theorem|lemma) (\S+))', text):
        kind, arg, mods, name = m.groups()
        if kind == 'end':
            if stack: stack.pop()
        elif kind:
            stack.append(arg if kind == 'namespace' else '')
        elif 'private' not in (mods or ''):
            full = name[7:] if name.startswith('_root_.') else '.'.join([x for x in stack if x] + [name])
            b, head = first_explicit(text[m.end():m.end() + 4000]), None
            if b and b[0].startswith('h'):
                flat, d = '', 0
                for c in b[1]:
                    d += (c in OPEN) - (c in CLOSE)
                    flat += c if d == 0 else ''
                h = re.match(r"([A-Z][\w.']*)(?=[ \[]|$)", b[1])
                if h and not re.search(r'[→↔∧∨=≤<≠∈]', flat):
                    head = h[1]
            out[full] = head
    return out


base, sha = sys.argv[1:]
new = {}
for f in git('diff', '--name-only', '--no-renames', '--diff-filter=AM', base, sha, '--', 'TauCeti/*.lean').splitlines():
    old = git('show', f'{base}:{f}', ok=(0, 128))
    old = theorems(old)
    new.update({(f, n): h for n, h in theorems(git('show', f'{sha}:{f}')).items() if n not in old})
heads = {h.split('.')[-1] for h in new.values() if h}
in_mathlib = set()
if heads:
    pat = r'^(@\[.*\] )?([a-z]+ )*(def|structure|class|abbrev|inductive) (_root_\.)?([A-Za-z.]*\.)?(' + '|'.join(sorted(heads)) + r')( |$|\.\{)'
    find = re.compile(r'(?:def|structure|class|abbrev|inductive) (\S+?)(?:\.\{.*)?(?: |$)')
    in_mathlib = {m[1].split('.')[-1] for m in map(find.search, git('grep', '-hP', pat, 'HEAD', '--', 'Mathlib', repo=MATHLIB, ok=(0, 1)).splitlines()) if m}
    own = {m[1].split('.')[-1] for m in map(find.search, git('grep', '-hP', pat, sha, '--', 'TauCeti', ok=(0, 1)).splitlines()) if m}
    in_mathlib -= own
warn = 0
for (f, n), h in new.items():
    p = h and h.split('.')[-1]
    if p in in_mathlib and p not in n.split('.')[:-1]:
        warn += 1
        print(f'WARN {n}: its first explicit argument is a `{h}`; reviewers want the name in that namespace ({f})')
print(f'names: {len(new)} new public theorem(s), {warn} outside the namespace of the first argument')
