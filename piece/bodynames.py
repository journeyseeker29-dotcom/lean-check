"""bodynames.py <main 40-hex> <head 40-hex> <body.md>      run inside a TauCeti clone; text only, read-only, no fetch

Does a pull request description name things a reader can find? Four checks; one line per finding, one summary line:
  names      a Lean name in backticks (dotted, or with `_` or camelCase) is declared on main, in the head tree or in
             Mathlib; a name that only occurs in code there or in Lean's own source counts too (`to_additive`, fields,
             tactics, options).                                                                              none = FAIL
             A WARN instead: its sentence says it comes later (LATER) or is gone (GONE), it is a name of the roadmap
             area's own files, or the name exists but not in that namespace (an unknown namespace is a FAIL).
             Not looked at: names a clause says were searched for (SEARCHED) or absent ("no `foo`"), hypotheses `h..`,
             math like `A_p`, pieces like `_symm_apply`.
  paths      `TauCeti/...lean` in backticks exists on main or in the head tree; a partial `X/Y.lean` is the end of a path
             there, in Mathlib or in the roadmap (`Mathlib/...` is not checked)                              none = FAIL
  internal   our work names, anywhere in the text: `prereview/x`, `staged/x`, `atomic/x` (this one only when the clone
             knows such a fork branch), the tags of staged.json, the file names of prereview-bodies/        any = FAIL
  sections   `§8.3` is a numbered heading of the README of the `Roadmap:` area (or of the area named just before it), and
             a quoted title right after it is that heading's title                                    neither = FAIL
             No such README, or one without numbered headings: WARN. A book's section is not looked at: under the
             heading Attribution / References, on a line that begins `Reference:` / `Sources:`, or right after a
             chapter, a year, a series number or an *italic title*; a number the README lacks, right after a name
             (`Kac, §9.4`), is a WARN.
A line `Route:` is reported in the summary, nothing about it is required. HTML comments and code blocks do not count.
Exit 0 = no FAIL, 1 = FAIL lines, 2 = refused / usage / crash: nothing was judged. WARN never changes it.
Environment, for another PC: BODYNAMES_MATHLIB (a checkout), BODYNAMES_ROADMAP (the folder of the areas), BODYNAMES_TAGS.
tcgate (row desc-names) loads this file and calls check(): one implementation.
"""
import functools, json, os, re, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MATHLIB = Path(os.environ.get('BODYNAMES_MATHLIB') or '../mathlib4')
ROADMAP = Path(os.environ.get('BODYNAMES_ROADMAP') or '../TauCetiRoadmap/TauCetiRoadmap')
TAGS = Path(os.environ.get('BODYNAMES_TAGS') or '../open-math-agents/.oma/fixwatch/staged.json')   # {tag: ..}
TOOLCHAINS = Path.home() / '.elan/toolchains'                                # Lean's own source, asked last
BODIES = HERE.parent / 'prereview-bodies'                                   # prereview-<tag>.md
LATER = re.compile(r'not (?:in|part of) this PR|deferred|follow-?up|later PR', re.I)
GONE = re.compile(r'\b(?:removed?|deleted?|replaced?|renamed?|formerly)\b', re.I)
SEARCHED = re.compile(r'\b(?:re)?search|\bgrep|\blook(?:ed|ing)? for\b|\bquer(?:y|ied)\b|\bloogle|\bnames? contain'
                      r'|\bno (?:`[^`]*`(?:,| or| and|, or) )*$', re.I)
OURS = set('Roadmap README Layer Section See In The Target Milestone Conventions This For From It'.split())
IDENT = r"[^\W\d][\w'!?]*"
KINDS = 'theorem lemma def abbrev structure class instance inductive alias axiom opaque irreducible_def'.split()
DECL = re.compile(r'^[ \t]*(?:@\[.*?\][ \t]*)*(?:(?:private|protected|public|meta|noncomputable|nonrec|unsafe|partial|scoped|local)[ \t]+)*'
                  r'(?:' + '|'.join(KINDS) + r')[ \t]+(?:(?:inductive|abbrev)[ \t]+)?(?:\([^)]*\)[ \t]*)?(' + IDENT + r'(?:\.' + IDENT + r')*)', re.M)
WORDCHAR = r"[\w'!?]"


class Refused(Exception):
    """Nothing can be judged (exit 2)."""


def git(repo, *a, ok=(0,)):
    p = subprocess.run(['git', '-C', str(repo), '-c', 'core.quotepath=off', *a], timeout=120, capture_output=True,
                       env=dict(os.environ, GIT_NO_LAZY_FETCH='1'))
    if p.returncode not in ok:
        raise Refused(f"git {' '.join(a[:2])} failed: {p.stderr.decode('utf-8', 'replace').strip()[:200]}")
    return p.stdout.decode('utf-8', 'replace')


@functools.lru_cache(maxsize=None)
def q3cover():
    space = {'__name__': 'q3cover', '__file__': str(HERE / 'q3cover.py')}
    exec(compile((HERE / 'q3cover.py').read_text(encoding='utf-8'), 'q3cover.py', 'exec'), space)
    return space


@functools.lru_cache(maxsize=None)
def code(text):
    """The text without comments and strings; unreadable = no code."""
    try:
        return q3cover()['blank'](text)
    except q3cover()['Refused']:
        return ''


# ------------------------------------------------------------------------------------------------ the sources
class Tree:
    """A commit of a repository, or the files of a checkout (at = None), or of a plain folder (at = '')."""
    def __init__(self, repo, at=None):
        self.repo, self.at = Path(repo), at

    @functools.cached_property
    def paths(self):
        a = ['ls-tree', '-r', '--name-only', self.at] if self.at else ['ls-files']
        return set(git(self.repo, *a).splitlines())

    def grep(self, *a):
        """-> [(path, line text)] of the .lean files."""
        out = git(self.repo, 'grep', *(['--no-index'] if self.at == '' else []), '-I', '--no-color', '--full-name', '-z', *a, *([self.at] if self.at else []), '--', '*.lean', ok=(0, 1))
        cut = len(self.at) + 1 if self.at else 0                    # `<commit>:path`
        return [(p[cut:], l) for p, _, l in (x.partition('\0') for x in out.split('\n') if x)]

    def read(self, path):
        return git(self.repo, 'show', f'{self.at}:{path}') if self.at else (self.repo / path).read_text(encoding='utf-8')


class Files:
    """The changed files of the pull request: {path: text}."""
    def __init__(self, files):
        self.files, self.paths = files, set(files)

    def grep(self, *a):
        return [(p, l) for p, t in self.files.items() for l in code(t).split('\n')]

    def read(self, path):
        return self.files[path]


def ere(names):
    return '|'.join(re.sub(r'[?!]', lambda m: '[' + m.group() + ']', n) for n in names)


def chunks(xs, n=100):
    xs = sorted(xs)
    return [xs[i:i + n] for i in range(0, len(xs), n)]


def declared(src, lasts):
    """{last name component: {(path, the name as written)}} of the declarations with such a name."""
    out = {}
    for some in chunks(lasts):
        for path, line in src.grep('-E', '-e', '(' + '|'.join(KINDS) + r')[[:space:]].*(' + ere(some) + ')'):
            m = DECL.match(line)
            last = m and m.group(1).split('.')[-1]
            if last in lasts:
                out.setdefault(last, set()).add((path, m.group(1)))
    return out


def in_namespace(src, spaces):
    """{namespace's last component: {paths of files that open it}}; a structure's own fields count as inside it."""
    out = {}
    for some in chunks(spaces):
        for path, line in src.grep('-E', '-e', r'(namespace|structure|class|inductive)[[:space:]].*(' + ere(some) + ')'):
            m = re.match(r'[^\n]*?\b(?:namespace|structure|class|inductive)[ \t]+(' + IDENT + r'(?:\.' + IDENT + ')*)', line)
            for part in m.group(1).split('.') if m else ():
                if part in spaces:
                    out.setdefault(part, set()).add(path)
    return out


def stands_in(src, word, paths):
    """Does the word occur in the code (not only in comments or strings) of one of the files? The first six are read."""
    hit = re.compile(r'(?<!' + WORDCHAR + ')' + re.escape(word) + r'(?!' + WORDCHAR + ')')
    return any(hit.search(code(src.read(p))) for p in list(paths)[:6])


def in_code(src, words):
    """{word: its files} for the words that occur in code."""
    found = {}
    for some in chunks(words):
        where = {}
        for path, line in src.grep('-F', '-w', *[x for w in some for x in ('-e', w)]):
            line = re.sub(r'`[^`]*`', ' ', line.split('--')[0])
            for w in some:
                if w in line:
                    where.setdefault(w, dict())[path] = 1
        for w, paths in where.items():
            if stands_in(src, w, paths):
                found[w] = set(paths)
    return found


# ------------------------------------------------------------------------------------------------ the description
def plain(body):
    """The description without HTML comments and code blocks; lines stay."""
    keep = lambda m: '\n' * m.group().count('\n')
    body = re.sub(r'<!--.*?(?:-->|\Z)', keep, body.replace('\r', ''), flags=re.S)
    return re.sub(r'(?ms)^[ \t]*```.*?(?:^[ \t]*```[ \t]*$|\Z)', keep, body)


def sentence(text, i):
    """-> (the sentence around offset i, i in it): it ends at a stop before a new sentence, an empty line, a list item, #."""
    end = re.compile(r'[.!?](?=[)*_"”]*\s+[A-Z`*\[(])|\n(?=\s*\n|\s*[-*+] |#)')
    a = max([m.end() for m in end.finditer(text, 0, i)] or [0])
    m = end.search(text, i)
    return text[a:m.end() if m else len(text)], i - a


def clause_before(text, i):
    """The text before offset i back to a `;` that is not inside a closed bracket, or to the start of the sentence."""
    whole, at = sentence(text, i)
    depth = 0
    for k in range(at - 1, -1, -1):
        depth += (whole[k] == ')') - (whole[k] == '(' and depth > 0)
        if whole[k] == ';' and depth == 0:
            return whole[k + 1:at]
    return whole[:at]


def is_name(tok):
    """Does a text in backticks look like the name of a declaration?"""
    if not re.fullmatch(IDENT + r'(?:\.' + IDENT + ')*', tok) or len(tok) <= 3 or tok[0] == '_':
        return False
    parts = tok.split('.')
    if len(parts) > 1:
        return parts[-1] not in ('lean', 'md', 'py', 'json', 'yml', 'toml', 'sh', 'txt', 'com', 'org', 'io')
    if re.fullmatch(r"[^\W\d_]{1,2}_\w{1,3}'?", tok) or re.match(r"h(?:[^a-z]|[a-z]{1,2}(?:_|[^a-z]))", tok):
        return False                                    # `A_p`; a hypothesis `hK₁`, `hf_meas`
    return '_' in tok.strip('_') or re.search(r"[^\W_A-Z][A-Z]|[A-Z]{2}[a-z]", tok) is not None


def check_names(text, trees, last_trees, areas):
    """trees: where a name may stand (the changed files first); last_trees are asked only for what is not found there."""
    asked = {}                                                      # name -> why only a WARN ('' when one mention gives no reason)
    for m in re.finditer(r'`([^`\n]+)`', text):
        tok = m.group(1).strip().removeprefix('.').removeprefix('_root_.')
        if not is_name(tok):
            continue
        if SEARCHED.search(clause_before(text, m.start())):
            continue
        said = sentence(text, m.start())[0]
        why = 'its sentence says it comes later' if LATER.search(said) else 'its sentence says it is gone' if GONE.search(said) else ''
        asked[tok] = asked.get(tok, why) and why
    stems = {Path(p).stem for t in trees for p in t.paths if p.endswith('.lean')}
    dirs = {'/'.join(p.split('/')[:k]) for t in trees for p in t.paths for k in range(1, p.count('/') + 1)}
    module = lambda n: n in stems or n in areas or n.replace('.', '/') in dirs or any(n.replace('.', '/') + '.lean' in t.paths for t in trees)
    todo = {n for n in asked if not module(n)}
    last = lambda n: n.split('.')[-1]
    # the namespace a name claims: `Lp.foo` -> Lp; `hA.foo` and `foo_bar.trans` claim none
    space = lambda n: n.split('.')[-2] if '.' in n and re.match(r'[A-Z].*[a-z]', n.split('.')[-2]) else None
    somewhere, misplaced, spaces = set(), {}, set()
    for t in trees + last_trees:
        if not todo:
            break
        decls, inside = declared(t, {last(n) for n in todo}), in_namespace(t, {space(n) for n in todo if space(n)})
        words = in_code(t, {n if space(n) is None else space(n) + '.' + last(n) for n in todo if space(n) or last(n) not in decls}
                        | {last(n) for n in todo if space(n) or last(n) not in decls} | {space(n) for n in todo if space(n)} - set(inside))
        spaces |= set(inside) | set(words)
        for n in sorted(todo):
            s, d = space(n), decls.get(last(n), set())
            if s is None and (d or last(n) in words) or s and (s + '.' + last(n) in words or any(
                    ('.' + full).endswith(f'.{s}.{last(n)}') or p in inside.get(s, ()) for p, full in d)
                    or stands_in(t, last(n), sorted(words.get(last(n), set()) & inside.get(s, set())))):      # a field
                todo.discard(n)
            elif d or last(n) in words:
                somewhere.add(n)
                misplaced.setdefault(n, set()).update(f'{full} ({p})' for p, full in d)
    fails, warns = [], []
    area = re.search(r'(?m)^Roadmap:[ \t]*(\w+)[ \t]*$', text)
    folder = ROADMAP / area.group(1) if area and area.group(1) in areas else None
    planned = '\n'.join(p.read_text(encoding='utf-8', errors='replace') for p in folder.iterdir() if p.suffix in ('.md', '.lean')) if folder else ''
    for n in sorted(todo):
        if n in somewhere and space(n) in spaces:
            at = sorted(misplaced[n])
            warns.append(f'name `{n}`: no such name in namespace {space(n)}' + (': found ' + '; '.join(at[:3]) + (
                f' and {len(at) - 3} more' if len(at) > 3 else '') if at else f', only `{last(n)}` in code'))
        elif asked[n]:
            warns.append(f'name `{n}`: not on main, not in this PR, not in Mathlib ({asked[n]})')
        elif re.search(r'(?<!' + WORDCHAR + ')' + re.escape(last(n)) + r'(?!' + WORDCHAR + ')', planned):
            warns.append(f'name `{n}`: not on main, not in this PR, not in Mathlib (only in the roadmap files of {area.group(1)})')
        else:
            fails.append(f'name `{n}`: not on main, not in this PR, not in Mathlib')
    return len(asked), fails, warns


def check_paths(text, trees, ours):
    """ours = the trees a full `TauCeti/..` path must be in."""
    seen, fails = {}, []
    for tok in re.findall(r'`([^`\s]+\.lean)(?:[:#]L?\d[\dL:-]*)?`', text):
        if '/' not in tok or re.match(r'(?:\./)?Mathlib/', tok) or not re.fullmatch(r"[\w./'+-]+", tok):
            continue
        seen[tok] = 1
    for tok in seen:
        if tok.startswith('TauCeti/'):
            if not any(tok in t.paths for t in ours):
                fails.append(f'path `{tok}`: not on main, not in this PR')
        elif not any(p == tok or p.endswith('/' + tok) for t in trees for p in t.paths) \
                and not (ROADMAP.parent / tok).is_file() and not (ROADMAP / tok).is_file():
            fails.append(f'path `{tok}`: no file on main, in this PR or in Mathlib has a path that ends so')
    return len(seen), fails


def internal_names(clone):
    """-> (tags, our atomic/ branches known to the clone)."""
    try:
        tags = json.loads(TAGS.read_text(encoding='utf-8'))
        files = [p.name for p in BODIES.iterdir()]
    except (OSError, ValueError) as e:
        raise Refused(f'the list of our work names cannot be read: {type(e).__name__}: {e}')
    if not isinstance(tags, dict):
        raise Refused(f'{TAGS.as_posix()}: not an object of tags')
    tags = set(tags) | {n.removeprefix('prereview-').split('.')[0] for n in files if n.startswith('prereview-')}
    refs = git(clone, 'for-each-ref', '--format=%(refname)', 'refs/remotes/fork/atomic', 'refs/heads/atomic').splitlines()
    return tags, {'atomic/' + r.split('/atomic/', 1)[1] for r in refs}


def check_internal(text, clone):
    tags, atomic = internal_names(clone)
    found = dict.fromkeys(re.findall(r'(?<![\w.-])(?:prereview|staged)/\w[\w.-]*\w', text))
    found.update(dict.fromkeys(x for x in re.findall(r'(?<![\w.-])atomic/\w[\w.-]*\w', text) if x in atomic))
    rest = re.sub(r'(?<![\w.-])(?:prereview|staged|atomic)/[\w.-]+', ' ', text)
    found.update(dict.fromkeys(t for t in sorted(tags) if re.search(r'(?<![\w/.-])' + re.escape(t) + r'(?![\w-])', rest)))
    return [f'internal work name in a public description: `{x}`' for x in found]


NUMBER = r'(?:[A-Z]{1,4}\.?)?\d+[a-zA-Z]?(?:\.\d+[a-z]?)'          # 8.3, C0.1, RZ.0, 5a.1


@functools.lru_cache(maxsize=None)
def headings(area):
    """{section number: title} of an area's README, None when there is no such file."""
    try:
        text = (ROADMAP / area / 'README.md').read_text(encoding='utf-8')
    except OSError:
        return None
    found = re.findall(r'(?m)^#{1,6}[ \t]+(?:Layer[ \t]+|§[ \t]*)?(' + NUMBER + r'*)(?![\w])\.?[ \t]*[—–:-]?[ \t]*(.*?)[ \t]*$', text)
    return {n: title for n, title in reversed(found)}               # the first one counts


def check_sections(text, areas):
    bare = lambda t: re.sub(r'\s+', ' ', re.sub(r'[`*]', '', t).replace('’', "'")).strip(' .')
    area = re.search(r'(?m)^Roadmap:[ \t]*(\w+)[ \t]*$', text)
    own, n, fails, warns = area.group(1) if area else None, 0, [], []
    sources = [(m.start(), re.match(r'(?i)#+[ \t]*(?:attribution|references)', m.group()) is not None)
               for m in re.finditer(r'(?m)^#{1,6}[ \t].*$', text)]
    for m in re.finditer(r'§+[ \t]*(' + NUMBER + r'+)(?![\w])(?:\s*\(?["“]([^"”]+)["”])?', text):
        before = text[max(0, m.start() - 160):m.start()]
        named = re.search(r'(\w+)(?:/README\.md)?[`*\])]*[\s,:(\[]*$', before)
        named = named.group(1) if named and named.group(1) in areas else None
        book = named is None and (([False] + [b for at, b in sources if at < m.start()])[-1] or re.search(
            r'(?:\bCh(?:apter|ap)?s?\.?\s*[IVXLC\d]+|\b(?:19|20)\d\d\)?|\b(?:GTM|LNM|[Vv]ol\.?) ?\d+\)?|[^*\s]\*)[\s,.:;(]*$', before))
        line = text[text.rfind('\n', 0, m.start()) + 1:m.start()]
        cited = re.match(r'\W*(?:Reference|Source)s?\b', line) and named is None and not re.search('README|[Rr]oadmap', line)
        if book or cited:
            continue
        # `Kac, §9.4`; `(Kac, §3.7 and §10.1)`
        author = re.search(r'\b([A-Z][^\W\d_]+)[,:]?\s*$', before) or re.search(r'\((?:see |cf\. )?([A-Z][^\W\d_]+),[^()]*$', before)
        n, a = n + 1, named or own
        known = headings(a) if a and a in areas else None
        if not known:
            warns.append(f'section §{m.group(1)}: not checked, ' + (f'the README of {a} has no numbered headings' if known == {} else
                         f'no README of the roadmap area {a}' if a else 'no `Roadmap:` line with an area'))
        elif m.group(1) not in known and author and author.group(1) not in OURS | areas:
            warns.append(f'section §{m.group(1)}: no such heading in the roadmap README of {a}, taken for a section of {author.group(1)}')
        elif m.group(1) not in known:
            fails.append(f'section §{m.group(1)}: no such heading in the roadmap README of {a}')
        elif m.group(2) and bare(m.group(2)) not in (bare(known[m.group(1)]), bare(re.sub(r'\s*\([^()]*\)$', '', known[m.group(1)]))):
            fails.append(f'section §{m.group(1)}: its title in the roadmap README of {a} is "{known[m.group(1)]}", not "{bare(m.group(2))}"')
    return n, list(dict.fromkeys(fails)), list(dict.fromkeys(warns))


# ------------------------------------------------------------------------------------------------ the rule
def check(body, clone, mains, files, head=None):
    """clone: a repository that has the commits `mains` (and `head`, when given); files: {path: text at the head} of the
    changed files. -> dict(names, paths, sections = counts, fails, warns = lists of messages, route = bool)."""
    text = plain(body)
    if not text.strip():
        raise Refused('the description is empty')
    for d in (MATHLIB, ROADMAP):
        if not d.is_dir():
            raise Refused(f'{d.as_posix()} is missing')
    areas = {p.name for p in ROADMAP.iterdir() if p.is_dir()}
    ours, whole = [Files(files)] + [Tree(clone, m) for m in mains], Tree(clone, head) if head else None
    trees = ours + [Tree(MATHLIB)]
    core = sorted(TOOLCHAINS.glob('*/src/lean'))[-1:]                # Lean itself: options, core lemmas
    names, fails, warns = check_names(text, trees, ([whole] if whole else []) + [Tree(p, '') for p in core], areas)
    paths, bad = check_paths(text, trees + ([whole] if whole else []), ours + ([whole] if whole else []))
    sections, wrong, unsure = check_sections(text, areas)
    return dict(names=names, paths=paths, sections=sections, fails=fails + bad + check_internal(text, clone) + wrong,
                warns=warns + unsure, route=re.search(r'(?m)^Route:', text) is not None)


def main(argv):
    if len(argv) != 3:
        raise Refused('usage: bodynames.py <main 40-hex> <head 40-hex> <body.md>')
    for r in argv[:2]:
        if not re.fullmatch('[0-9a-f]{40}', r):
            raise Refused(f'give 40-hex commit ids, not {r!r}')
    main_, head = argv[:2]
    for r in (main_, head):
        git('.', 'cat-file', '-e', r + '^{commit}')
    base = git('.', 'merge-base', main_, head).strip()
    changed = git('.', 'diff', '--no-ext-diff', '--name-only', '--no-renames', '--diff-filter=d', '-z', base, head, '--').split('\0')
    files = {p: git('.', 'show', f'{head}:{p}') if p.endswith('.lean') else '' for p in changed if p}
    res = check(Path(argv[2]).read_text(encoding='utf-8-sig'), '.', [main_], files, head)
    for w in res['warns']:
        print('WARN ' + w)
    for f in res['fails']:
        print('FAIL ' + f)
    print(f"bodynames: {res['names']} name(s), {res['paths']} path(s), {res['sections']} section citation(s) checked, "
          f"{len(res['fails'])} fail(s), {len(res['warns'])} warning(s), Route: line {'present' if res['route'] else 'absent'}")
    return 1 if res['fails'] else 0


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding='utf-8')
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as e:                                          # never exit 1 without a finding
        print(f'bodynames.py: REFUSED - {e if isinstance(e, Refused) else repr(e)}', file=sys.stderr)
        sys.exit(2)
