"""describe.py <40-hex sha> [--body FILE] [--base SHA]      text scan of the clone, no Lean, no network, read-only

Writes the mechanical parts of a pull request description from the three-dot diff against origin/main (as last fetched):
files, Q3 skeleton for q3cover.py, binders for Q4, numbers. Each `____` waits for a human: a counterexample, or start the
item with `declined`. With --body FILE it writes nothing and prints only what that text says against the diff:
  file      called `new file`, `added to X.lean`, `X.lean gains`, or first in a list item, and it is not so
  name      `changed - X`, `X in Y.lean` or X first in a list item, and it is not so; a `TauCeti.` name, or the subject of
            a Q3 item, that is nowhere in the code of the head or of Mathlib
  binder    `[C ..]` / `h..` in / on / of X, X needs `[C ..]`, or in a Q3 item on X that names no owner of it (class C only)
  unnamed   a new public declaration neither named nor called after a named new definition (`foo_zero`) or short (`_zero`)
  exposed   the PR adds `@[expose]` to a definition, and neither its docstring nor a comment above it says why
A clause with not / dropped / weakened / instead of .. is skipped. Exit 1 = contradiction, 0 = none, 2 = not decided.
Clone: DUPCHECK_REPO, else ../tauceti. Parser: q3cover.py (no `inductive`); all that is not `private` is public.
"""
import argparse, os, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))            # python -I leaves it out
import bodynames as B, q3cover as Q

DEFS = ('def', 'abbrev', 'structure', 'class')
squeeze = lambda s: ' '.join(s.split())
last = lambda n: n.split('.')[-1]

def signature(kind, seg):
    """The blanked lines of a declaration -> (before its keyword, from its name to `:=` / `where` / `|`, the rest)."""
    pre, rest = re.split(r'(?<![\w.])' + kind + r'(?![\w.])', seg, maxsplit=1)
    rest = re.sub(r'\A\s*\(\s*priority\s*:=[^()]*\)|\A\s+(?:inductive|abbrev)\b', '', rest)
    rest, depth = re.sub(r'\A\s*(?:«[^»\n]*»|[^\s:({\[⦃«])+(?:\{[^}]*\})?', '', rest), 0
    for x in re.finditer(r'[()\[\]{}⦃⦄⟨⟩]|:=|\b(?:where|extends|deriving)\b|\n\s*\|\s', rest):
        depth += (x.group() in Q.OPEN) - (x.group() in Q.CLOSE)
        if depth == 0 and len(x.group()) > 1:
            return pre, rest[:x.start()], rest[x.end():]
    return pre, rest, ''

def binders(sig):
    """The bracket groups before the statement's colon and of the `∀`s the statement begins with, as written."""
    (left, right), out = Q.cut(sig, ':'), []
    while left is not None:
        i = 0
        while i < len(left):
            j = (Q.close(left, i) or len(left)) if left[i] in Q.OPEN else i + 1
            out, i = out + [squeeze(left[i:j])] * (left[i] in Q.OPEN), j
        left, right = Q.cut(right.lstrip()[1:], ',') if (right or '').lstrip().startswith('∀') else (None, None)
    return out

def read(text, changed):
    """{full name: declaration} of a file. A mark in each `variable` line lets q3cover's scope rules say where it holds."""
    text, lines, out, rows = Q.blank(text), {}, {}, Q.blank(text).split('\n')
    def mark(x):
        lines[f'Mark{x.start()}'] = squeeze(x.group())
        return f'variable [Mark{x.start()}]' + x.group()[8:]
    for d in Q.declarations(re.sub(r'(?<![\w.])variable(?=\s)[^\n]*(?:\n[ \t]+\S[^\n]*)*', mark, text)):
        pre, sig, proof = signature(d['kind'], '\n'.join(rows[d['first'] - 1:d['last']]))
        d.update(private='private' in pre.split(), sig=squeeze(sig), groups=binders(sig), hs={h: h for h in d['hyps']},
                 scope=[lines[x] for x in d['var_insts'] if x in lines], var_insts=[x for x in d['var_insts'] if x not in lines],
                 code=sum(1 for l in proof.split('\n') if l.strip()), hit=any(d['first'] <= x <= d['last'] for x in changed))
        for g in [g for v in d['scope'] for g in binders(v)] + d['groups']:
            left, right = Q.cut(g[1:-1], ':')
            d['hs'].update({n: n + (' : ' + squeeze(right) if right else '') for n in Q.binder_names(left) if g[0] != '['})
        d['classes'] = {last(Q.class_of(x)) for x in d['insts'] + d['var_insts'] + re.findall(r'\[([^\[\]]+)\]', sig)}
        out[d['name']] = d
    return out

def model(files):
    """`files` of q3cover.changed_files (a deleted one has the text '') -> the same with the declarations of each."""
    key, out = lambda d: (d['kind'], d['private'], d['sig'], set(d['var_insts'])), []
    for f in files:
        now, old = read(f['text'], f['added']), read(f['old'] or '', f['removed'])
        new, changed = [n for n in now if n not in old], [n for n in now if n in old and key(now[n]) != key(old[n])]
        edited = [n for n in now if n not in new + changed and (now[n]['hit'] or old[n]['hit'])]
        out.append(dict(f, now=now, was=old, gained=new, changed=changed, edited=edited, lost=[n for n in old if n not in now],
                        all=[n for n in now if n in new + changed + edited]))
    return out

def write(m, other=()):
    """The Markdown lines; other = [(path, status)] of the changed files that are not .lean."""
    names, q3, q4, size = [], [], [], lambda *keys: sum(len(f[k]) for f in m for k in keys)
    for f in m:
        state = 'new file' if f['old'] is None else 'edited' if f['text'] else 'deleted'
        names.append(f"- `{f['path']}` ({state}, +{len(f['added'])} -{len(f['removed'])})" + ('' if f['gained'] else ': gains no declaration'))
        for what, key in (('gains', 'gained'), ('changed signature', 'changed'), ('only the body or proof changed', 'edited'), ('loses', 'lost')):
            ds = [f['was' if key == 'lost' else 'now'][n] for n in f[key]]
            names += [f'  - {what}: ' + ', '.join('private ' * d['private'] + f"{d['kind']} `{d['name']}`" for d in ds)] * bool(ds)
        ds, shared = [f['now'][n] for n in f['all']], {}
        for d in ds:
            thm = d['kind'] in ('theorem', 'lemma')
            own = [t for h, t in d['hs'].items() if thm and h[0] == 'h'
                   and (h in d['hyps'] or re.search(r"(?<![\w.])" + re.escape(h) + r"(?![\w'])", d['sig']))] + [f'[{x}]' for x in d['insts']]
            q3 += [f"  - `{d['name']}`: `{x}`: ____" for x in own] or [f"  - `{d['name']}`: no `h..` hypothesis, no instance argument of its own"] * thm
            for x in d['var_insts']:
                shared.setdefault(x, []).append(f"`{d['name']}`")
        q3 += [f"  - `[{x}]` of a `variable` line of `{f['path']}`, in scope of {', '.join(ns)}: ____" for x, ns in shared.items()]
        q4 += [f"- `{f['path']}`"] * bool(ds) + [f'  - `{v}`' for v in dict.fromkeys(v for d in ds for v in d['scope'])]
        q4 += [f"  - `{d['name']}`: " + (f"`{' '.join(d['groups'])}`" if d['groups'] else 'no binders of its own') for d in ds]
    new = [f['now'][n] for f in m for n in f['gained'] if not any(n in g['was'] for g in m)]
    longest = max([(len(l), f"{f['path']}:{i}") for f in m for i, l in enumerate(f['text'].split('\n'), 1) if i in f['added']] or [(0, '-')])
    over = [f'`{n}`' for f in m for n in f['all'] if f['now'][n]['kind'] in ('theorem', 'lemma') and f['now'][n]['code'] > 50]
    return ['## Files', '', *names, *(f'- `{p}` ({s}, not Lean)' for p, s in other), '', '## Q3 skeleton', '', '- Q3 Hypotheses: ____',
            *q3, '', '## Binders as written (for Q4)', '', *q4, '', '## Numbers', '',
            f"- changed .lean lines: {size('added', 'removed')} (+{size('added')} -{size('removed')})",
            f"- new declarations: {sum(not d['private'] for d in new)} public, {sum(d['private'] for d in new)} private",
            f"- new definitions (def, abbrev, structure, class): {sum(d['kind'] in DEFS for d in new)}",
            f'- longest new line: {longest[0]} characters, {longest[1]}', '- touched proofs over 50 lines of code: ' + (', '.join(over) or 'none')]

# a list `A`, `B` and `C`; the backticks of the text are ‹ › here
some = lambda span: rf'({span}(?:\s*(?:,|,?\s+and|,?\s+or)\s+(?:(?:on|in|of)\s+)?(?:the\s+)?(?:private\s+)?{span})*)'
NAMES, LEAN, ITEM = some(r'‹[^›\[]+›'), some(r'‹[\w./-]+\.lean›'), r'(?m)^[ \t]*[-*+] (?:private )?'
QUOTED = (('classes', some(r'‹\[(?:[^\W\d][^›,]*|[^›,]*\][^›]*)\]›')), ('hs', some(r"‹h[^\sa-z.]?[\w'!?]{0,8}(?:\s:[^›]*)?›")))
NEG = re.compile(r"\b(?:not|no|nor|never|without|drop\w*|omit\w*|remov\w*|weak\w*|instead|replac\w*|rather|elaborat\w*|unlike|Mathlib\w*|before"
                 r"|former\w*|than|was|were)\b|n't")
SAME = re.compile(r'\b(?:unchanged|existing|already|not touched|on ‹?main)\b', re.I)
KEPT = r'\s*(?::|(?:is |are )?(?:kept|needed|declined)\b|cannot be dropped)'
spans = lambda s: re.findall(r'‹([^›]*)›', s)
negated = lambda s: NEG.search(re.sub('‹[^›]*›', '', s))
ends = lambda full, tok, sep: bool(tok) and (sep + full).endswith(sep + tok)

def compare(body, m, trees=()):
    """-> the contradictions; trees = the bodynames.Tree of the head and of Mathlib, asked for names no changed file declares."""
    text, bad = re.sub(r'`([^`\n]*)`', r'‹\1›', B.plain(body)), []
    word = lambda tok: (re.match(r'[^\s:({\[]+', tok.removeprefix('_root_.')) or [''])[0]
    find = lambda tok: [(f, n) for f in m for n in f['now'] if ends(n, word(tok), '.')]
    said, q3 = lambda x: B.sentence(text, x.start(1))[0], '\n'.join(Q.blocks(text).get(3, []))
    title = re.search(r'(?im)^[\s#*>_-]*quality[ -]pass\b', text)
    outside = text if not title else text[:title.start()] + '\n'.join(re.split(r'(?m)^(?=#{1,6} )', text[title.end():])[1:])
    for pattern, wrong, what in ((r'\bnew (?:leaf |module )?files? ' + LEAN, lambda f: f['old'] is not None, 'new'),
                                 (r'\badded to ' + LEAN, lambda f: not f['gained'], 'gaining declarations'),
                                 (LEAN + r' gains?\b(?! no)', lambda f: not f['gained'], 'gaining declarations'),
                                 (ITEM + LEAN + r'(?=:| \()', lambda f: False, 'changed')):
        for x in re.finditer(pattern, text):
            bad += [f'file `{t}` is described as {what}, and it is not' for t in spans(x[1])
                    if not SAME.search(said(x)) and all(wrong(f) for f in m if ends(f['path'], t, '/'))]
    for pattern, where in ((r'\bchanged\s+[—–-]+\s+' + NAMES, q3), (ITEM + NAMES + r'(?=:| \()[^\n]*', outside)):
        for x in re.finditer(pattern, where):
            bad += [f'name `{t}` is described as changed, and it is not' for t in spans(x[1])
                    if find(t) and not SAME.search(x.group()) and not any(n in f['all'] for f, n in find(t))]
    for x in re.finditer(ITEM + NAMES + r' in ' + LEAN, text):
        bad += [f"name `{t}` is in `{find(t)[0][0]['path']}`, not in `{x[2][1:-1]}`" for t in spans(x[1])
                if find(t) and not any(ends(f['path'], p, '/') for f, _ in find(t) for p in spans(x[2]))]
    def lacks(toks, quoted, key):                                   # those of the list `quoted` that no declaration in toks has
        ds = [f['now'][n] for t in toks for f, n in find(t)]
        for s in spans(quoted) if ds else ():
            for c in [last(Q.class_of(g[1:-1])) for g in binders(s)] if key == 'classes' else Q.named_in(f'`{s}`'):
                if not any(c in d[key] for d in ds):
                    what = f'binder `[{c} ..]`' if key == 'classes' else f'hypothesis `{c}`'
                    bad.append(f"{what} is quoted for {', '.join(d['name'] for d in ds)}, which does not have it")
    asked = {x[1] for x in re.finditer(r"‹(TauCeti\.[\w.'!?]+)", text) if not any(r.search(said(x)) for r in (B.GONE, B.LATER, B.SEARCHED))}
    for key, LIST in QUOTED:
        for pattern, who, what in ((LIST + r'[^‹›.;:()]{0,60}?\b(?:in|on|of|for)\s+(?:the\s+)?(?:private\s+)?' + NAMES, 2, 1),
                                   (NAMES + r'\s+(?:only\s+)?(?:needs?|takes?|assumes?|requires?)\s+(?:only\s+)?' + LIST, 1, 2)):
            for x in re.finditer(pattern, text):
                for t in spans(x[who]) if not negated(B.clause_before(text, x.start()) + x.group()) else ():
                    lacks([t], x[what], key)
        for e in ('\n'.join(e) for e in Q.entries(q3.split('\n'))):
            lead = re.match(r'(?:\s*[-*+]?\s*Q3\b[^:‹]*:)?((?:[^‹›:]|‹[^›]*›)*)', e)      # up to its first colon: what it is about
            toks = [t for t in spans(e) if t[:1] != '[']             # any declaration of the item may be the one that has it
            asked |= {word(t) for t in spans(lead[1]) if '_' in t and B.is_name(word(t)) and not B.GONE.search(e)}
            for x in re.finditer(f'{LIST}(?:{KEPT})?|weakened to {LIST}', e) if any(map(find, spans(lead[1]))) else ():
                if x[2] or (x.end() <= lead.end() or x.end() > x.end(1)) and not negated(B.clause_before(e, x.start()) + e[x.end(1):][:20]):
                    lacks(toks, x[1] or x[2], key)
    asked, paths = {n for n in asked if not find(n)}, {f['path'] for f in m}
    twins = {last(n) for n in asked} & {last(n) for f in m for n in f['now']}       # declared here in another namespace
    for t in trees if asked else ():
        there = {w for w, at in B.declared(t, twins).items() if any(p not in paths for p, _ in at)} | set(B.in_code(t, {last(n) for n in asked} - twins))
        asked = {n for n in asked if last(n) not in there}
    bad, lines = bad + [f'name `{n}` is not in the code of the head' for n in sorted(asked)], B.plain(body).split('\n')
    named = lambda n: any(Q.names_theorem(l, n) for l in lines)
    api = [last(n) for f in m for n in f['gained'] if f['now'][n]['kind'] in DEFS and named(n)] + re.findall(r'‹(_\w+)›', text)
    bad += [f"unnamed: new public {f['now'][n]['kind']} `{n}` ({f['path']})" for f in m for n in f['gained']
            if not (f['now'][n]['private'] or ' ' in n or any(n in g['was'] for g in m) or named(n) or any(a in last(n) for a in api))]
    return list(dict.fromkeys(bad))

def exposed(files):
    """-> the definitions that the PR exposes without a reason (the word exposed or unfold in the docstring or comment above)."""
    out, tag = [], re.compile(r'^\s*@\[[^\]]*\bexpose\b[^\]]*\](?!.*\bsection\b)')
    name = lambda ls, i: (re.search(r'\b(?:def|abbrev|instance)\s+(\S+)', ' '.join(ls[i:i + 4])) or [''] * 2)[1]
    for f in files:
        now, old = f['text'].split('\n'), (f['old'] or '').split('\n')
        was = {name(old, i) for i, l in enumerate(old) if tag.match(l)}
        for i, l in enumerate(now):
            if i + 1 in f['added'] and tag.match(l) and name(now, i) not in was:
                j = i
                while j and now[j - 1].strip() and not re.match(r'(end|namespace|section|open|variable)\b', now[j - 1]): j -= 1
                if not re.search(r'expos|unfold', '\n'.join(now[j:i]), re.I):
                    out.append(f"exposed: `{name(now, i)}` ({f['path']}) gets @[expose] without a comment saying which file needs its body")
    return out

def main(argv):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ('sha', '--body', '--base'): p.add_argument(name)
    a = p.parse_args(argv)
    if not all(re.fullmatch('[0-9a-f]{40}', r) for r in (a.sha, a.base or a.sha)):
        raise Q.Refused('give full 40-hex commit ids')
    body = Path(a.body).read_text(encoding='utf-8-sig') if a.body else None
    os.environ['GIT_NO_LAZY_FETCH'] = '1'                           # a missing object is a refusal, never a download
    os.chdir(os.environ.get('DUPCHECK_REPO') or '../tauceti')
    base = Q.git('merge-base', a.base or 'origin/main', a.sha).strip()
    names = Q.git('diff', '--no-ext-diff', '--name-status', '--no-renames', '-z', base, a.sha, '--').split('\0')
    lean, other = ([x for x in zip(names[1::2], names[::2]) if x[0].endswith('.lean') == y] for y in (True, False))
    files = Q.changed_files(base, a.sha) if any(s != 'D' for _, s in lean) else []
    for path, old in ((p, Q.git('show', f'{base}:{p}')) for p, s in lean if s == 'D'):
        files.append(dict(path=path, text='', old=old, added=set(), removed=set(range(1, old.count('\n') + 1))))
    if body is None:
        return print('\n'.join([f'<!-- describe.py: {a.sha} against its merge base {base} -->', *write(model(files), other)])) or 0
    bad = compare(body, model(files), [B.Tree('.', a.sha), B.Tree(B.MATHLIB)]) + exposed(files)
    print(*('CONTRADICTION ' + x for x in bad), f'describe: {len(bad)} contradiction(s) between {a.body} and {a.sha[:10]} (merge base {base[:10]})', sep='\n')
    return 1 if bad else 0

if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr): stream.reconfigure(encoding='utf-8')
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as e:                                          # never exit 1 without a finding
        print(f'describe.py: REFUSED - {e if isinstance(e, (Q.Refused, B.Refused)) else repr(e)}', file=sys.stderr)
        sys.exit(2)
