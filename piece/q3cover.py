"""q3cover.py <merge-base 40-hex> <head 40-hex> <body.md>      run inside a TauCeti clone; text scan, no Lean, read-only

Q3 COVERAGE of a pull request description. For every theorem / lemma the diff touches (private ones too), and for the
instances also every `def` / `abbrev` / `instance` / `structure` / `class`:
  hypotheses   each binder whose name starts with `h` must stand in backticks, alone or as its binder (`hn`,
               `hn : 0 < n`, `(hn hm : P)`), on a physical line of the Q3 block that also names the theorem  missing = FAIL
  instances    the class of each `[C ..]` in the declaration's own signature (the text in the brackets up to the first
               space: `IsTotallyComplex`, `I.IsTwoSided`) must be mentioned anywhere in the Q3 block      missing = FAIL
               a `[C ..]` of a `variable` line in scope of it (whole file at the head, however far above): the same rule;
               a mention in Q4 does not count. Lean may leave an unused one out of the declaration: still asked for.
               Not asked for: the classes in `instance_exempt` of gate-rules.json, except those in ASKED below
  reasons      a Q3 line without the word `declined` that gives a reason the reviewer refuses (`weak_patterns`), or that
               names an `h..` in backticks and shows no concrete instance (none of `concrete_marks` / `concrete_phrases`)
               is a WARN
  not about the statement   a Q3 entry (a list item with its following lines; its nested items are entries of their own)
               that contains one of `proof_reasons` and not the word `declined`: it argues from the proof or from
               another entry's example, not from the statement                                           = FAIL
Only names are checked: whether a counterexample is right is the reviewers' judgment.
Exit 0 = covered, 1 = something missing (FAIL lines), 2 = refused / usage: nothing was judged. WARN never changes it.

The word lists are the key `q3` of gate-rules.json in the folder above this file (missing or unusable = refused).
tcgate (rows desc-q3-cover, desc-q3-weak, desc-q3-instances) loads this file and calls cover(): one implementation.

What counts
  touched      an added line of the diff lies in the declaration at the head (from its modifiers / keyword to its last
               line of code: statement or proof), or a removed line lies in the declaration of the same full name at
               the merge base. A docstring, or an attribute on a line of its own, is not the declaration.
  hypothesis   a binder of any bracket kind but `[]` - ( ) { } ⦃ ⦄ - before the statement's colon, `(ha hb : P)` = two;
               and the binders of a `∀` the conclusion begins with. Not a hypothesis: a binder inside another
               hypothesis' type, anything in the proof. The name decides, not the type: `(h : ℝ)` counts.
  theorem name with its namespace: `bar`, `Foo.bar` and `TauCeti.Foo.bar` name TauCeti.Foo.bar; `Baz.bar`, `foo_bar`,
               `bar'` do not. A name that is a plain lower-case word (`map`) must stand in backticks.
  Q3 block     from the `Q3 ..:` line (after the heading `Quality pass` when there is one) to the next `Qn ..:` line or
               heading; HTML comments do not count.
  in scope     `section` / `namespace` / `end`, `variable .. in` and `omit [C ..]` (with or without `in`) are followed;
               `include` adds nothing, every instance in scope counts already.
Not seen: `inductive`; hypotheses from `variable` lines (tcgate's q3-complete looks at those); theorems a macro generates.
A signature that cannot be read is a FAIL.
"""
import json, re, subprocess, sys
from pathlib import Path

RULES = next(p for p in (Path(__file__).resolve().parent / 'gate-rules.json', Path(__file__).resolve().parent.parent / 'gate-rules.json') if p.exists())
OPEN, CLOSE = '([{⦃⟨', ')]}⦄⟩'
IDENT = r"(?:«[^»\n]*»|[^\W\d][\w'!?]*)"
MODIFIERS = 'private protected public meta noncomputable nonrec unsafe partial scoped local'.split()
PREFIXES = 'omit include open set_option variable attribute universe'.split()       # may end in `in <declaration>`
# A line at column 0 that begins with one of these begins a command. Any other line at column 0 still belongs to the
# declaration before it (`by simp` below the statement, `termination_by`): too much counts as touched, never too little.
DECLS = ('theorem', 'lemma', 'def', 'abbrev', 'instance', 'structure', 'class')
# Classes a reviewer asked for in Q3 although `instance_exempt` of gate-rules.json has them (bot-chat/rehearsals, 12-23:
# t1-scale-kernel-586573d3, lp-complexify-api-2b8ba262, t1-kernel-bound).
ASKED = {'NormedSpace', 'MeasurableSpace', 'Fintype', 'PseudoMetricSpace', 'SeminormedAddGroup'}
COMMANDS = set(MODIFIERS + PREFIXES + '''theorem lemma def abbrev instance structure class inductive coinductive example
    axiom opaque alias macro macro_rules syntax notation notation3 infix infixl infixr prefix postfix elab elab_rules
    declare_syntax_cat declare_simp_like_tactic declare_aesop_rule_sets simproc dsimproc simproc_decl dsimproc_decl
    initialize builtin_initialize register_simp_attr register_option register_builtin_option register_label_attr run_cmd
    run_meta run_elab end section namespace variables export import module prelude mutual deriving irreducible_def
    suppress_compilation unsuppress_compilation unseal seal assert_not_exists assert_exists assert_not_imported
    library_note add_decl_doc add_aesop_rules compile_inductive compile_def recall proof_wanted extend_docs
    noncomputable_section set_premise_selector grind_pattern'''.split())
MODS = re.compile(r'(?:(?:' + '|'.join(MODIFIERS) + r')\s+)*')
WORD = re.compile(r"[^\W\d][\w'!?.]*")


class Refused(Exception):
    """Nothing can be judged (exit 2)."""


# ------------------------------------------------------------------------------------------------ Lean source
def blank(text):
    """The text with comments and the insides of strings turned into spaces; every offset and line stays."""
    out, i, n = list(text), 0, len(text)

    def wipe(a, b):
        for k in range(a, b):
            if out[k] != '\n':
                out[k] = ' '
    while i < n:
        two = text[i:i + 2]
        if two == '--':
            j = text.find('\n', i)
            j = n if j < 0 else j
        elif two == '/-':
            depth, j = 1, i + 2
            while depth:
                m = re.compile(r'/-|-/').search(text, j)
                if not m:
                    raise Refused('a block comment does not end')
                depth, j = depth + (1 if m.group() == '/-' else -1), m.end()
        elif text[i] == '"':
            raw = re.search(r'(?<![\w.\'!?])r(#*)$', text[max(0, i - 9):i])
            m = re.compile('"' + raw.group(1) if raw else r'(?:[^"\\]|\\.)*"', re.S)
            m = m.search(text, i + 1) if raw else m.match(text, i + 1)
            if not m:
                raise Refused('a string does not end')
            j = m.end()
        elif text[i] == "'" and not re.match(r"[\w'!?]", text[i - 1:i]):
            m = re.compile(r"'(?:\\[^\n]{1,8}?|[^\\'\n])'").match(text, i)
            j = m.end() if m else i + 1
            if not m:
                i = j
                continue
        else:
            i += 1
            continue
        wipe(i, j)
        i = j
    return ''.join(out)


def close(t, i):
    """Offset after the bracket group that opens at t[i], or None."""
    depth = 0
    for k in range(i, len(t)):
        depth += (t[k] in OPEN) - (t[k] in CLOSE)
        if depth == 0:
            return k + 1
    return None


def cut(t, sep):
    """Split at the first `sep` outside brackets (a `:=` is no colon) -> (left, right) or (t, None)."""
    depth = 0
    for k, c in enumerate(t):
        depth += (c in OPEN) - (c in CLOSE)
        if c == sep and depth == 0 and t[k:k + 2] != ':=':
            return t[:k], t[k + 1:]
    return t, None


def head_at(t, i):
    """What begins at offset i -> (offset after the attributes, offset of the keyword, keyword or ''); t is blanked."""
    while t.startswith('@[', i):
        j = close(t, i + 1)
        if j is None:
            break
        i = j
        while i < len(t) and t[i].isspace():
            i += 1
    k = MODS.match(t, i).end()
    m = WORD.match(t, k)
    return i, k, m.group() if m else ''


def binder_names(left):
    names = left.split()
    return names if all(re.fullmatch(IDENT + '|_', x) for x in names) else []


def class_of(content):
    """The class of an instance binder's content: `h : Fact p.Prime` -> Fact, `∀ i, Fintype (X i)` -> Fintype."""
    left, right = cut(content, ':')
    if right is not None and re.fullmatch(r'\s*' + IDENT + r'\s*', left):
        content = right
    while content.strip().startswith('∀'):
        content = cut(content, ',')[1] or ''
    content, depth = content.strip(), 0
    for k, c in enumerate(content):
        depth += (c in OPEN) - (c in CLOSE)
        if depth == 0 and c.isspace():
            content = content[:k]
            break
    return re.sub(r'\.\{[^}]*\}$', '', content)


def bare(content):
    """An instance binder's content without its name and spaces, to compare an `omit` with its `variable` line."""
    left, right = cut(content, ':')
    return ''.join((right if right is not None and re.fullmatch(r'\s*' + IDENT + r'\s*', left) else content).split())


def groups(t, i, stop):
    """Bracket groups from offset i to the first of the characters `stop` outside brackets.
    -> (hypothesis names, instance contents, offset of the stop character or None when there is none)"""
    hyps, insts = [], []
    while i < len(t):
        if t[i] in OPEN:
            j = close(t, i)
            if j is None:
                return hyps, insts, None
            content = ' '.join(t[i + 1:j - 1].split())
            if t[i] == '[':
                insts.append(content)
            else:
                hyps += binder_names(cut(content, ':')[0])
            i = j
        elif t[i] in stop:
            return hyps, insts, i
        else:
            i += 1
    return hyps, insts, None


def signature(t, theorem=True):
    """The text after a declaration's name -> (hypothesis names h.., instance contents) or None when it is not readable.
    A `def` may have no type: its binders end at `:=` or `|`; those of a structure also at `where`, `extends`, `deriving`."""
    hyps, insts, i = groups(t, 0, ':|')
    if i is not None and not theorem and (t[i] == '|' or t[i:i + 2] == ':='):
        return [], list(dict.fromkeys(insts))
    if i is None or t[i] == '|' or t[i:i + 2] == ':=':
        return None
    while True:
        i += 1
        while i < len(t) and t[i].isspace():
            i += 1
        if t[i:i + 1] != '∀':
            break
        seg, rest = cut(t[i + 1:], ',')
        if rest is None:
            return None
        more, inst, _ = groups(seg, 0, '')
        hyps += more + binder_names(cut(seg, ':')[0])
        insts += inst
        i += 1 + len(seg)
    return [h for h in dict.fromkeys(hyps) if h.startswith('h')], list(dict.fromkeys(insts))


def declarations(text):
    """The declarations of a Lean file: theorems and all other DECLS.
    -> [dict(kind, name = full name, first, last = 1-based lines, hyps, insts, var_insts, readable)]"""
    t = blank(text)
    starts = [0] + [m.end() for m in re.finditer('\n', t)]
    line_of = lambda off: t.count('\n', 0, off) + 1
    cmds, past = [], 0                      # (offset of the line, offset of the declaration, of the keyword, keyword, prefix text)
    for p in starts:
        m = re.compile(r'[ \t]*(?=\S)').match(t, p)
        if p < past or not m:
            continue
        a, k, word = head_at(t, m.end())
        if m.end() > p and word not in DECLS:
            continue
        if not (word in COMMANDS or t[p] in '#@' or k > a):
            continue
        pre = ''
        while word in PREFIXES:             # `open Foo in theorem bar ..` on one line
            m = re.compile(r'[^\n]*?\bin[ \t]+(?=\S)').match(t, k)
            if not m or not (head_at(t, m.end())[2] in COMMANDS or t.startswith('@[', m.end())):
                break
            pre += t[k:m.end()]
            a, k, word = head_at(t, m.end())
        cmds.append((p, a, k, word, pre))
        past = k + 1
    out, scope, pending, dropped = [], [], [], []
    top = [None, [], []]                    # a scope: [name or None (section), instances of its variable lines, omitted ones]
    for n, (p, a, k, word, pre) in enumerate(cmds):
        stop = cmds[n + 1][0] if n + 1 < len(cmds) else len(t)
        rest = t[k + len(word):stop].rstrip()
        frame = scope[-1] if scope else top
        if word in ('namespace', 'section', 'mutual'):
            named = re.match(r'[ \t]*([^\s]+)', rest)
            parts = named.group(1).split('.') if named and word != 'mutual' else [None]
            scope += [[x if word == 'namespace' else None, [], []] for x in parts]
        elif word == 'end':
            named = re.match(r'[ \t]*([^\s]+)', rest)
            for _ in named.group(1).split('.') if named else [None]:
                if scope:
                    scope.pop()
        elif word == 'variable':
            insts = groups(rest, 0, '')[1]
            (pending if re.search(r'\bin$', rest) else frame[1]).extend(insts)
            for f in [top] + scope:                                 # declared again after an `omit`: back in scope
                f[2] = [x for x in f[2] if x not in map(bare, insts)]
        elif word == 'omit':
            omitted = [bare(x) for x in groups(rest, 0, '')[1]]
            (dropped if re.search(r'\bin$', rest) else frame[2]).extend(omitted)
        elif word in DECLS:
            prio = re.match(r'\s*\(\s*priority\s*:=[^()]*\)', rest) if word == 'instance' else None
            if prio:                        # `instance (priority := 100) foo`: blanked, the name comes after it
                rest = re.sub(r'[^\n]', ' ', prio.group()) + rest[prio.end():]
            if word == 'class':             # `class inductive Foo`, `class abbrev Foo`: blanked, the name comes after it
                rest = re.sub(r'\A(\s+)(inductive|abbrev)\b', lambda m: m[1] + ' ' * len(m[2]), rest)
            m = re.match(r'\s*((?:«[^»\n]*»|[^\s:({\[⦃«])+)', rest)
            name, after = (m.group(1), rest[m.end():]) if m else ('', rest)
            if name.endswith('.') and after.startswith('{'):        # foo.{u v}
                name, after = name[:-1], after[after.find('}') + 1:]
            if not name and word == 'instance':                     # it has no name: its text tells it from the others
                name = 'instance ' + ' '.join(re.split(r':=|\bwhere\b', after)[0].split())[:80]
            full = name[7:] if name.startswith('_root_.') else '.'.join([f[0] for f in scope if f[0]] + [name])
            sig = after
            if word in ('structure', 'class'):                      # its fields and parents are not its signature
                depth, sig = 0, after + ' where'
                for w in re.finditer(r'[' + re.escape(OPEN + CLOSE) + r']|\b(?:where|extends|deriving)\b', sig):
                    depth += (w.group() in OPEN) - (w.group() in CLOSE)
                    if depth == 0 and w.group()[0].isalpha():
                        sig = after[:w.start()] + ' :='
                        break
            sig = signature(sig, word in ('theorem', 'lemma')) if name else None
            var = [x for f in [top] + scope for x in f[1]] + pending
            gone = {x for f in [top] + scope for x in f[2]} | set(dropped)
            for part in re.split(r'\bin\s+(?=(?:' + '|'.join(PREFIXES) + r')\b)', pre):      # `omit [A] in variable [B] in`
                if part.startswith('variable'):
                    var += groups(part, 0, '')[1]
                elif part.startswith('omit'):
                    gone |= {bare(x) for x in groups(part, 0, '')[1]}
            var = [x for x in var if bare(x) not in gone]
            out.append(dict(kind=word, name=full, first=line_of(a), last=line_of(k + len(word) + len(rest)), readable=sig is not None,
                            hyps=sig[0] if sig else [], insts=sig[1] if sig else [], var_insts=list(dict.fromkeys(var))))
        if word not in PREFIXES:
            pending, dropped = [], []
    return out


def theorems(text):
    return [t for t in declarations(text) if t['kind'] in ('theorem', 'lemma')]


# ------------------------------------------------------------------------------------------------ the description
def blocks(body):
    """-> {n: [lines]} of the Q1..Q5 entries of a description (its first line included)."""
    body = re.sub(r'<!--.*?(?:-->|\Z)', lambda m: '\n' * m.group().count('\n'), body.replace('\r', ''), flags=re.S)
    lines, start = body.split('\n'), 0
    for i, l in enumerate(lines):
        if re.match(r'(?i)^[\s#*>_-]*quality[ -]pass\b', l):
            start = i + 1
    lines = lines[start:]
    found, cur = {}, None
    for l in lines:
        m = re.match(r'^[ \t>]*(?:[-*+][ \t]+)?(?:\*\*|__|`)?Q([1-5])\b.*:', l)
        if m:
            n = int(m.group(1))
            cur = None if n in found else found.setdefault(n, [])           # the first one counts
        elif re.match(r'^\s{0,3}#{1,6}\s', l):
            cur = None
        if cur is not None:
            cur.append(l)
    return found


def entries(lines):
    """The Q3 block cut into its entries: a list item, nested or not, with the lines that follow it up to the next one."""
    out = []
    for l in lines:
        if not out or re.match(r'\s*(?:[-*+]|\d+[.)])[ \t]', l):
            out.append([])
        out[-1].append(l)
    return out


def spans(line):
    return [x.strip() for x in re.findall(r'`([^`]*)`', line)]


def named_in(line):
    """The names in backticks on a line: `hn`, and the names of a binder `hn : 0 < n`, `(hn hm : P)`."""
    out = set()
    for s in spans(line):
        s = s[1:-1] if s[:1] in tuple('({⦃') and close(s, 0) == len(s) else s
        left, right = cut(s, ':')
        out.update([left.strip()] if right is None else binder_names(left))
    return out


def names_theorem(line, full):
    """Does the line name the theorem (full name, or any dotted end of it)?"""
    if '«' in full:
        return full.split('.')[-1] in line
    dotted = re.compile(r"[^\W\d][\w'!?]*(?:\.[^\W\d][\w'!?]*)*")
    ends = lambda tok: ('.' + full).endswith('.' + tok.removeprefix('_root_.'))
    if any(ends(tok) for s in spans(line) for tok in dotted.findall(s)):
        return True
    return any(ends(tok) and not re.fullmatch('[a-z]+', tok) for tok in dotted.findall(line))


def mentions(text, cls):
    return re.search(r"(?<![\w.'])" + re.escape(cls) + r"(?![\w'])(?!\.\w)", text) is not None


# ------------------------------------------------------------------------------------------------ the rule
def check_words(q3):
    """The `q3` object of gate-rules.json, checked. Raises Refused."""
    if not isinstance(q3, dict):
        raise Refused('gate-rules.json: `q3` is missing or not an object')
    for key in ('weak_patterns', 'proof_reasons', 'concrete_marks', 'concrete_phrases', 'instance_exempt'):
        v = q3.get(key)
        if not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v) \
                or not v and key != 'instance_exempt':
            raise Refused(f'gate-rules.json: `q3.{key}` is not a list of texts')
    try:
        re.compile('|'.join(q3['weak_patterns']))
    except re.error as e:
        raise Refused(f'gate-rules.json: `q3.weak_patterns`: {e}')
    return q3


def cover(files, body, q3):
    """files: [dict(path, text = file at the head, added = its added lines, old = file at the merge base or None,
    removed = the removed lines, numbered in `old`)] of the changed .lean files that still exist; q3 = the `q3` object of
    gate-rules.json. -> dict(theorems, hyps, insts = counts, missing, weak, instances, reasons = lists of messages);
    `instances` = the part of `missing` that comes from `variable` lines, `reasons` = the part about `proof_reasons`."""
    check_words(q3)
    q = blocks(body)
    if 3 not in q:
        raise Refused('no Q3 line in the description')
    lines = q[3]
    text3 = '\n'.join(lines)
    exempt = set(q3['instance_exempt']) - ASKED
    res = dict(theorems=0, hyps=0, insts=0, missing=[], weak=[], instances=[], reasons=[])
    unnamed, touched = {}, []
    for f in files:
        try:
            now, before = declarations(f['text']), declarations(f['old']) if f.get('removed') else []
        except Refused as e:
            raise Refused(f"{f['path']}: {e}")
        hit = lambda t, changed: any(t['first'] <= x <= t['last'] for x in changed)
        cut_from = {t['name'] for t in before if hit(t, f['removed'])}
        for t in now:
            if not hit(t, f['added']) and t['name'] not in cut_from:
                continue
            touched.append(t['name'])
            res['theorems'] += t['kind'] in ('theorem', 'lemma')
            where = f"{f['path']}:{t['first']}: `{t['name']}`"
            if not t['readable']:
                res['missing'].append(f'{where}: its signature cannot be read, hypotheses not checked')
                continue
            on = [l for l in lines if names_theorem(l, t['name'])]
            named = {s for l in on for s in named_in(l)}
            res['hyps'] += len(t['hyps'])
            for h in t['hyps']:
                if h not in named:
                    res['missing'].append(f'{where}: hypothesis `{h}` ' + (
                        'is not named on a Q3 line of this theorem' if on else '- the theorem is not named in Q3'))
            for x in t['insts']:
                if class_of(x) not in exempt:
                    res['insts'] += 1
                    if not mentions(text3, class_of(x)):
                        res['missing'].append(f'{where}: instance `[{x}]` is not mentioned in Q3')
            for x in t['var_insts']:
                if class_of(x) not in exempt and not mentions(text3, class_of(x)):
                    unnamed.setdefault((f['path'], x), []).append(t['name'] if ' ' in t['name'] else t['name'].split('.')[-1])
    for (path, x), who in unnamed.items():
        res['instances'].append(f'{path}: `[{x}]` of a `variable` line is not mentioned in Q3 (in scope, may be unused: `{who[0]}`'
                                + (f' and {len(who) - 1} more touched declaration(s))' if len(who) > 1 else ')'))
    items = entries(lines)
    for k, entry in enumerate(items):
        said = ' '.join(' '.join(entry).split())
        hit = next((x for x in q3['proof_reasons'] if ' '.join(x.split()).lower() in said.lower()), None)
        if hit and 'declined' not in said.lower():
            deep = lambda e: len(e[0]) - len(e[0].lstrip())
            up = [entry]                                            # the entry, then the items it is nested in
            for e in reversed(items[:k]):
                if deep(e) < deep(up[-1]):
                    up.append(e)
            about = next(filter(None, ([t for t in touched if any(names_theorem(l, t) for l in e)] for e in up)), [])
            about = ', '.join(f'`{t}`' for t in about) or 'no touched theorem named: ' + said[:80]
            res['reasons'].append(f'Q3 entry gives a reason that is not about the statement ("{hit}"): {about}')
    res['missing'] += res['instances'] + res['reasons']
    weak = re.compile('|'.join(q3['weak_patterns']), re.I)
    for l in lines:
        if 'declined' in l.lower():
            continue
        m = weak.search(l)
        if m:
            res['weak'].append(f'Q3 line gives a reason the reviewer refuses ("{m.group(0)}"): {l.strip()[:110]}')
        elif any(re.fullmatch(r"h[\w'!?]*", s) for s in named_in(l)) and not any(x in l for x in q3['concrete_marks']) \
                and not any(x.lower() in l.lower() for x in q3['concrete_phrases']):
            res['weak'].append(f'Q3 line shows no concrete instance: {l.strip()[:110]}')
    return res


# ------------------------------------------------------------------------------------------------ command line
def git(*a):
    p = subprocess.run(['git', '-c', 'core.quotepath=off', *a], timeout=120, capture_output=True)
    if p.returncode != 0:
        raise Refused(f"git {' '.join(a[:2])} failed: {p.stderr.decode('utf-8', 'replace').strip()[:200]}")
    return p.stdout.decode('utf-8', 'replace')


def changed_files(base, head):
    """The changed .lean files between two commits of the clone in the current directory -> `files` of cover()."""
    if git('merge-base', base, head).strip() != base:
        raise Refused(f'{base[:10]} is not the merge base (git merge-base says {git("merge-base", base, head)[:10]})')
    files = []
    names = git('diff', '--no-ext-diff', '--name-status', '--no-renames', '-z', base, head, '--').split('\0')
    for status, path in zip(names[::2], names[1::2]):
        if not path.endswith('.lean') or status == 'D':
            continue
        added, removed = set(), set()
        for l in git('diff', '--no-ext-diff', '--no-textconv', '--no-color', '--text', '--no-renames', '-U0',
                     '--inter-hunk-context=0', base, head, '--', ':(literal)' + path).split('\n'):
            m = re.match(r'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@', l)
            if m:
                a, n, b, k = (int(x) if x else 1 for x in m.groups())
                removed.update(range(a, a + n))
                added.update(range(b, b + k))
        files.append(dict(path=path, text=git('show', f'{head}:{path}'), added=added, removed=removed,
                          old=None if status == 'A' else git('show', f'{base}:{path}')))
    if not files:
        raise Refused('no changed .lean file between the two commits')
    return files


def main(argv):
    if len(argv) != 3:
        raise Refused('usage: q3cover.py <merge-base 40-hex> <head 40-hex> <body.md>')
    for r in argv[:2]:
        if not re.fullmatch('[0-9a-f]{40}', r):
            raise Refused(f'give 40-hex commit ids, not {r!r}')
    body = Path(argv[2]).read_text(encoding='utf-8-sig')
    res = cover(changed_files(*argv[:2]), body, json.loads(RULES.read_text(encoding='utf-8')).get('q3'))
    for w in res['weak']:
        print('WARN ' + w)
    for m in res['missing']:
        print('FAIL ' + m)
    print(f"q3cover: {res['theorems']} touched theorem(s), {res['hyps']} named hypothesis(es), {res['insts']} instance "
          f"argument(s), {len(res['missing'])} missing, {len(res['weak'])} weak-reason warning(s), "
          f"{len(res['instances'])} variable instance(s) not mentioned, {len(res['reasons'])} reason(s) not about the statement")
    return 1 if res['missing'] else 0


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding='utf-8')
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as e:                                          # never exit 1 without a finding
        print(f'q3cover.py: REFUSED - {e if isinstance(e, Refused) else repr(e)}', file=sys.stderr)
        sys.exit(2)
