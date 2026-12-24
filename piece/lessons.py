#!/usr/bin/env python3
"""lessons.py - everything we learned from a mistake, one file each in checks/. The same code runs on the runner while the text is written.

A check file:
  find(files, body) -> [(where, line or 0, message)]       where = a path of files, or "body"
  fix(files, body)  -> (files, body)      optional: repairs it without being asked; never changes a statement
  ask    = "question"                     optional: only a person or Claude can decide; answered by one line in steps.md:
                                          ask <check> <full declaration name>: <reason>
  covers = ["reuse", ...]                 the rubrics whose findings it prevents
  fires_on = [(lean text, body text), ...]    every bad text it was made or widened for
With neither fix nor ask a hit must be repaired. Old form, still read: level, fires_on = (lean, body), check(files, body) -> [text].
A hit on a line that stands on main unchanged is dropped here, once for all checks.
"""
import hashlib, importlib.util, pathlib, re

HERE = pathlib.Path(__file__).resolve().parent
HEAD = re.compile(r"^(?:@\[[^\]]*\]\s*)*(?:(?:private|protected|noncomputable|nonrec|public|meta|scoped|local)\s+)*"
                  r"(?:theorem|lemma|def|abbrev|structure|class|instance|inductive)\s+(\S+)")


def load():
    for p in sorted((HERE / "checks").glob("[a-z]*.py")):
        spec = importlib.util.spec_from_file_location("check_" + p.stem, p); m = importlib.util.module_from_spec(spec)
        try: spec.loader.exec_module(m); yield p.stem, m
        except Exception as e: yield p.stem, e


def examples(m): return m.fires_on if isinstance(m.fires_on, list) else [m.fires_on]


def raw(m, files, body):
    if hasattr(m, "find"): return [(w, int(n or 0), t) for w, n, t in m.find(files, body)]
    out = []
    for t in m.check(files, body):
        g = re.match(r"(TauCeti/\S+?\.lean):(\d+): (.*)", t, re.S); out.append((g[1], int(g[2]), g[3]) if g else ("body", 0, t))
    return out


def kind(m):
    if hasattr(m, "ask"): return "ask"
    if hasattr(m, "fix"): return "fix"
    return "block" if hasattr(m, "find") or getattr(m, "level", "") == "block" else "note"


def around(text, line):
    """(name, text) of the declaration that this line belongs to, its docstring included"""
    L = text.split("\n"); space, starts = [], []                             # (first line of docstring or head, full name)
    for i, l in enumerate(L):
        if g := re.match(r"namespace (\S+)", l): space.append(g[1])
        elif g := re.match(r"section\b", l) or re.match(r"(?:public |noncomputable )*section\b", l): space.append("")
        elif re.match(r"end\b", l) and space: space.pop()
        if g := HEAD.match(l):
            j = i
            while j and L[j - 1].strip() and not L[j - 1].startswith(("theorem", "lemma", "end", "namespace", "open", "variable")): j -= 1
            starts.append((j, ".".join([x for x in space if x] + [g[1]])))
    at = [s for s in starts if s[0] <= max(line - 1, 0)]
    if not at: return "file", text
    k = starts.index(at[-1]); return at[-1][1], "\n".join(L[at[-1][0]:starts[k + 1][0] if k + 1 < len(starts) else len(L)]).strip()


def hits(files, body, old=None):
    """[(check, kind, where, declaration, its text, message)], places that are on main unchanged left out; [(check, error)]"""
    out, broken, same = [], [], {k: set(v.split("\n")) for k, v in (old or {}).items()}
    for n, m in load():
        try:
            for w, line, t in raw(m, files, body):
                if w in same and line and files[w].split("\n")[line - 1] in same[w]: continue
                name, text = around(files[w], line) if w in files else ("description", body)
                out.append((n, kind(m), f"{w}:{line}" if line else w, name, text, t))
        except Exception as e: broken.append((n, f"{type(e).__name__} {e}"[:200]))
    return out, broken


def answers(steps): return {(a, b.strip("`")): c.strip() for a, b, c in re.findall(r"(?m)^\W*ask (\S+) (\S+): (.+)$", steps) if len(c.strip()) > 9}


def open_hits(files, body, steps, old=None, memory=None):
    """the hits as lines for the writer, answered questions left out. memory: {"check name": [hash of the text, answer]}: a question
    is asked again when the declaration changed after its answer"""
    out, said = [], answers(steps); found, broken = hits(files, body, old)
    for n, k, where, name, text, t in found:
        if k == "ask":
            a = said.get((n, name)); h = hashlib.sha256(text.encode()).hexdigest()[:16]
            if a:
                if memory is None: continue
                was = memory.setdefault(f"{n} {name}", [h, a])
                if was[0] == h: continue
                if was[1] != a: memory[f"{n} {name}"] = [h, a]; continue
            out.append(f"ASK {n}: {where}: {t} Change it, or answer in steps.md: ask {n} {name}: <reason>" + (" (the text changed after your answer)" if a else ""))
        else: out.append(("WARN " if k == "note" else "FAIL ") + f"{n}: {where}: {t}")
    return out, [f"NOTE could not run: {n}: {e}" for n, e in broken]


def mend(files, body):
    """every repair that needs no thought"""
    done = []
    for n, m in load():
        if isinstance(m, Exception) or not hasattr(m, "fix"): continue
        try:
            f, b = m.fix(dict(files), body)
            if (f, b) != (files, body) and set(f) == set(files): files, body = f, b; done.append(n)
        except Exception: pass                                                # its find still reports the place
    return files, body, done


def test(landed):
    """landed = [(files, body, files before)] of pull requests that passed. -> number of bad checks"""
    bad, there = 0, [{h[0] for h in hits(f, b, old)[0]} for f, b, old in landed]
    for n, m in load():
        why = []
        if isinstance(m, Exception): why.append(f"does not load: {m}")
        else:
            try:
                k = kind(m)
                for i, (lean, body) in enumerate(examples(m), 1):
                    f = {"TauCeti/Example.lean": lean}
                    if not raw(m, f, body): why.append(f"silent on its example {i}")
                    if k == "fix":
                        one = m.fix(dict(f), body)
                        if raw(m, *one): why.append(f"example {i} is still hit after its fix")
                        if m.fix(dict(one[0]), one[1]) != one: why.append(f"a second fix changes example {i} again")
                quiet = getattr(m, "silent_on", None) or []
                for i, e in enumerate(quiet if isinstance(quiet, list) else [quiet], 1):
                    lean, body = (list(e) + [""])[:2] if isinstance(e, (list, tuple)) else (e, "")
                    if raw(m, {"TauCeti/Example.lean": lean}, body): why.append(f"fires on its silent_on example {i}")
                noisy = [i for i, x in enumerate(there, 1) if n in x]
                if len(noisy) > {"ask": 2, "note": 3}.get(k, 0): why.append(f"hits {len(noisy)} of {len(landed)} landed pull requests")
            except Exception as e: why.append(f"{type(e).__name__} {e}"[:200])
        bad += bool(why); print(f"{'BAD ' if why else 'ok  '} {n}: {'; '.join(why) or 'fires where it must, silent where it must'}")
    return bad
