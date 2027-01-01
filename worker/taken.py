#!/usr/bin/env python3
"""taken.py: which roadmap targets already have an OPEN pull request, on BOTH servers of the project. No AI.

  taken.py refresh [--force]         fetch ALL open pull requests of GitHub and of the project's own server and write the table
  taken.py ask <roadmap> <term>...   is this target taken? Terms: section numbers (5.4), names of target declarations, title
                                     words. Prints only the hits: HIT = an open pull request on that section or declaration
                                     (also one of our own account: another machine), CLAIM = a valid claim of a worker on that
                                     roadmap (claim store, read fresh at every question). Exit 0 = none, 1 = HIT or CLAIM,
                                     2 = cannot say.
  taken.py status                    one line: how complete and how old the table is
  taken.py pairs <author> [--json]   the open pull requests of <author> against all others (the watch on the lead's PC)

The table is <folder>/taken.tsv (folder = $TAKEN_DIR, else `taken` beside this file): server, number, author, date, labels,
roadmap, sections, target names, title; one line per open pull request. `ask` renews it by itself when it is older than ten
minutes; each server is fetched at most once in ten minutes on one machine, whoever asks (lock folder, time files).

Complete or said so: every page is fetched (in parallel, three tries each) and the number of pull requests is compared with the
number the server itself reports. A server whose list is short or unreadable is named in every answer, `ask` then ends with 2
("cannot say"): never a silently shorter list. GitHub: the token of $GH_TOKEN, $GITHUB_TOKEN or `gh auth token` when there is
one (never printed or written). Public inventory reads retry without it if GitHub rejects it. Titles and descriptions are
untrusted text: they are only compared and printed in one cut line, never run. Standard library only.
"""
import concurrent.futures as cf, gzip, json, os, re, subprocess, sys, time, urllib.error, urllib.parse, urllib.request

GH = "https://api.github.com"
REPO = "TauCetiProject/TauCeti"
CLAIMS = "TauCetiProject/tauceti-claims"
FG = "https://git.taucetiproject.org/api/v1/repos/TauCetiProject/TauCeti"
MIN_AGE = 600                       # seconds between two fetches of one server on this machine
HERE = os.path.dirname(os.path.abspath(__file__))
DIR = os.environ.get("TAKEN_DIR") or os.path.join(HERE, "taken")
NAMES = {"github": "GitHub", "forge": "project server"}
STOP = set("""the and for with from over their under that this into onto some all any are its via new more two one basic first second
theorem theorems lemma lemmas result results proof proofs property properties api file files feat fix chore doc docs refactor part
general generalization case cases version statement definition definitions related towards toward about between""".split())


# ------------------------------------------------------------------ reading one pull request
def clean(s, n=200):
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(s or "")).strip()[:n]


def derive(title, body, labels):
    "roadmaps (specific, containers), sections in order of weight, name keys, title words"
    b = (body or "")[:8000]
    spec, cont, secs, names = [], [], [], []

    def add(lst, x):
        if x and x not in lst:
            lst.append(x)

    def path(p):
        parts = [x for x in p.strip("`*.,;:()[] ").split("/") if x and x not in ("TauCetiRoadmap", "README.md", "Suggested.lean")]
        parts = [x for x in parts if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{2,}", x)]
        for x in parts[:-1]:
            add(cont, x)
        if parts:
            add(spec, parts[-1])

    for m in re.finditer(r"tauceti-target:v1\s*(\{.*?\})", b, re.S):
        try:
            j = json.loads(m.group(1))
        except ValueError:
            continue
        if isinstance(j, dict):
            for k in ("roadmap", "focus", "area"):
                if isinstance(j.get(k), str):
                    path(j[k])
            for k in ("target", "id", "section"):
                v = j.get(k)
                if isinstance(v, (str, int, float)):
                    for s in re.findall(r"\d+(?:\.\d+)+", str(v)):
                        add(secs, s)
    for m in re.finditer(r"^\s*(?:Sub-)?[Rr]oadmap:\s*(\S+)", b, re.M):
        path(m.group(1))
    for m in re.finditer(r"([A-Za-z][A-Za-z0-9_]+(?:/[A-Za-z][A-Za-z0-9_]+)*)/README\.md", b):
        path(m.group(1))
    for l in labels or []:
        if l.startswith("roadmap/"):
            path(l[8:])
    spec = [x for x in spec if x not in cont] or spec
    sec = r"(?:§§?\s*|\b(?:[Ss]ections?|[Tt]argets?|[Ll]ayers?|[Ii]tems?|[Mm]ilestones?)\s+)(\d+(?:\.\d+)+)"
    for txt in (title or "", b):
        for m in re.finditer(sec, txt):
            add(secs, m.group(1))
            for s in re.findall(r"\d+(?:\.\d+)+", re.match(r"(?:\s*(?:,|and|&|–|-|to)\s*§?\s*\d+(?:\.\d+)+)*", txt[m.end():]).group(0)):
                add(secs, s)
    for m in re.finditer(r"`([A-Za-z_][\w.'!?]*)`", b):
        add(names, namekey(m.group(1)))
    return spec[:4], cont[:3], secs[:6], [n for n in names if n][:24], words(title)


def namekey(x):
    "a Lean name as it is compared: last component (two when the last is short), lower case; nothing for a file or a plain word"
    x = x.strip(".")
    if "/" in x or re.search(r"\.(lean|md|json|ya?ml|py|sh|txt|toml)$", x) or not ("_" in x or "." in x):
        return ""
    p = x.split(".")
    k = p[-1] if len(p[-1]) >= 10 or len(p) == 1 else ".".join(p[-2:])
    return k.lower() if len(k) >= 8 else ""


def words(title):
    t = re.sub(r"^\s*(\[[^\]]*\]\s*)?\w+(\([^)]*\))?!?:\s*", "", (title or "").lower())
    return sorted({w for w in re.findall(r"[^\W\d_]{4,}", t) if w not in STOP})


def row(server, p):
    labels = [l.get("name", "") for l in p.get("labels") or [] if isinstance(l, dict)]
    spec, cont, secs, names, tw = derive(p.get("title"), p.get("body"), labels)
    return dict(s=server, n=int(p["number"]), u=clean((p.get("user") or {}).get("login"), 40), d=clean(p.get("created_at"), 16),
                l=[clean(l, 30) for l in labels if not l.startswith("roadmap/")][:6] + (["draft"] if p.get("draft") else []),
                rm=spec, rc=cont, sec=secs, nm=names, tw=tw, t=clean(p.get("title"), 160))


# ------------------------------------------------------------------ fetching
def token():
    for k in ("GH_TOKEN", "GITHUB_TOKEN"):
        if os.environ.get(k):
            return os.environ[k].strip()
    try:
        r = subprocess.run(["gh", "auth", "token"], capture_output=True, timeout=20, stdin=subprocess.DEVNULL,
                           creationflags=0x08000000 if os.name == "nt" else 0)
        t = r.stdout.decode("ascii", "replace").strip()
        return t if r.returncode == 0 and re.fullmatch(r"[A-Za-z0-9_]{20,}", t) else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def get(url, tok="", tries=3):
    "-> (json, headers); raises RuntimeError with a short reason that never holds the token"
    address = urllib.parse.urlsplit(url)
    public_inventory = (address.scheme, address.netloc) == ("https", "api.github.com") and (
        address.path in ("/search/issues", f"/repos/{REPO}/pulls")
        or address.path.startswith(f"/repos/{CLAIMS}/git/")
    )
    h = {"User-Agent": "curl/8", "Accept-Encoding": "gzip", "Accept": "application/json"}
    if tok:
        h["Authorization"] = "Bearer " + tok
    err = ""
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=40) as r:
                data = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    data = gzip.decompress(data)
                return json.loads(data.decode("utf8", "replace")), r.headers
        except urllib.error.HTTPError as e:
            if e.code == 401 and tok and public_inventory:
                # The inventory is public. Recheck it without the rejected credential.
                # Calling without a token also makes this a one-time fallback.
                return get(url, tries=tries)
            err = f"HTTP {e.code}"
            if e.code in (401, 404, 422):
                break
        except Exception as e:
            err = f"{type(e).__name__}: {clean(e, 60)}"
        time.sleep(2 + 3 * i)
    raise RuntimeError(f"{address.netloc} {clean(address.query, 50)}: {err}")


def pages(url_of, n, tok, par):
    "pages 1..n in parallel -> (items, list of failures)"
    items, bad = [], []

    def one(k):
        try:
            return k, get(url_of(k), tok)[0]
        except RuntimeError as e:
            return k, str(e)
    with cf.ThreadPoolExecutor(par) as ex:
        for k, r in ex.map(one, range(1, n + 1)):
            if isinstance(r, list):
                items += r
            else:
                bad.append(f"page {k}: {r}")
    return items, bad


def fetch_github(tok):
    q = urllib.parse.quote(f"repo:{REPO} is:pr is:open")
    total = int(get(f"{GH}/search/issues?q={q}&per_page=1", tok)[0]["total_count"])
    # oldest first: a pull request opened while the pages are read lands at the end, and one page more than needed is read
    items, bad = pages(lambda k: f"{GH}/repos/{REPO}/pulls?state=open&sort=created&direction=asc&per_page=100&page={k}", total // 100 + 2, tok, 6)
    return total, items, bad


def fetch_forge(tok=""):
    u = lambda k: f"{FG}/pulls?state=open&sort=oldest&limit=50&page={k}"
    first, h = get(u(1))
    total = int(h.get("X-Total-Count") or -1)
    if total < 0:
        raise RuntimeError("the project's server names no total number of open pull requests")
    more, bad = pages(lambda k: u(k + 1), total // 50 + 1, "", 3)
    return total, first + more, bad


def load(name, d=None):
    try:
        with open(os.path.join(DIR, name), encoding="utf8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return d


def store(name, obj):
    tmp = os.path.join(DIR, name + f".{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf8", newline="\n") as f:
        f.write(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False))
    os.replace(tmp, os.path.join(DIR, name))


def refresh(force=False, quiet=False):
    "renew what is due; -> status dict. Never raises: a server that fails is marked incomplete with the reason."
    try:
        os.makedirs(DIR, exist_ok=True)
    except OSError:
        return load("status.json", {}) or {}
    lock = os.path.join(DIR, "lock")
    st = load("status.json", {}) or {}
    for i in range(90):                                  # another process of this machine is fetching: wait for it, at most 3 minutes
        try:
            os.mkdir(lock)
            break
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(lock) > 240:
                    os.rmdir(lock)
                    continue
            except OSError:
                pass
            time.sleep(2)
        except OSError:
            break
    else:
        return load("status.json", {})
    try:
        st = load("status.json", {}) or {}
        tok = None
        for server, fn in (("github", fetch_github), ("forge", fetch_forge)):
            s = st.get(server) or {}
            age = time.time() - s.get("tried", 0)
            if age < MIN_AGE and (s.get("complete") or not force or server == "forge"):
                continue                                 # fetched (or tried) less than ten minutes ago on this machine
            if tok is None and server == "github":
                tok = token()
            s = dict(tried=time.time(), at=s.get("at", 0), complete=False, total=None, got=None, why="")
            try:
                for attempt in (1, 2):
                    total, items, bad = fn(tok or "")
                    rows = {}
                    for p in items:
                        if isinstance(p, dict) and p.get("number") and p.get("state", "open") == "open":
                            rows[int(p["number"])] = row(server, p)
                    s.update(total=total, got=len(rows))
                    slack = 5 if server == "github" else 2      # opened or closed while the pages were read
                    if not bad and len(rows) >= total - slack:
                        s.update(complete=True, at=time.time(), why="")
                        store(server + ".json", sorted(rows.values(), key=lambda r: r["n"]))
                        break
                    s["why"] = "; ".join(bad)[:300] if bad else f"{len(rows)} read, the server reports {total}"
                    if server == "forge":
                        break                            # the project's server is asked once, not twice
                    time.sleep(5)
            except Exception as e:
                s["why"] = clean(e, 200)
            st[server] = s
        if tok and not st.get("me"):
            try:
                st["me"] = clean(get(f"{GH}/user", tok, 1)[0].get("login"), 40)
            except Exception:
                pass
        store("status.json", st)
        table(st)
    except OSError:                                      # the folder cannot be written here: the answer comes from the table as it is,
        st = load("status.json", {}) or {}               # and a table that is too old is named as such (problems)
    finally:
        try:
            os.rmdir(lock)
        except OSError:
            pass
    if not quiet:
        print(state_line(st))
    return st


def rows_all():
    return (load("github.json", []) or []) + (load("forge.json", []) or [])


def table(st):
    out = ["# " + state_line(st), "# server\tnumber\tauthor\topened\tlabels\troadmap\tsections\ttarget names\ttitle"]
    for r in rows_all():
        out.append("\t".join([r["s"], str(r["n"]), r["u"], r["d"], ",".join(r["l"]), ",".join(r["rm"] + [c + "/" for c in r["rc"]]),
                              ",".join(r["sec"]), ",".join(r["nm"][:10]), r["t"]]))
    store("taken.tsv", "\n".join(out) + "\n")


def problems(st):
    "why the table cannot be trusted as complete; empty = complete and fresh enough"
    bad = []
    for server in ("github", "forge"):
        s = (st or {}).get(server)
        if not s or not s.get("at"):
            bad.append(f"{NAMES[server]}: no list" + (f" ({s['why']})" if s and s.get("why") else ""))
        elif not s.get("complete"):
            bad.append(f"{NAMES[server]}: the last fetch was INCOMPLETE ({s.get('why')}), the list is {(time.time() - s['at']) / 60:.0f} min old")
        elif time.time() - s["at"] > 3 * MIN_AGE:
            bad.append(f"{NAMES[server]}: the list is {(time.time() - s['at']) / 60:.0f} min old and could not be renewed")
    return bad


def state_line(st):
    part = []
    for server in ("github", "forge"):
        s = (st or {}).get(server) or {}
        part.append(f"{NAMES[server]} {s.get('got')} of {s.get('total')} open, " + (f"complete, {(time.time() - s['at']) / 60:.0f} min old" if s.get("complete") else f"INCOMPLETE ({s.get('why') or 'never fetched'})"))
    return "taken: " + "; ".join(part) + f"; table {os.path.join(DIR, 'taken.tsv')}"


# ------------------------------------------------------------------ comparing
def rm_match(a_spec, a_cont, b):
    A, B = {x.lower() for x in a_spec}, {x.lower() for x in b["rm"]}
    if A & B:
        return 2
    return 1 if (A | {x.lower() for x in a_cont}) & (B | {x.lower() for x in b["rc"]}) else 0


def ask(roadmap, terms, me=""):
    parts = [x for x in roadmap.strip("`").split("/") if x and x not in ("TauCetiRoadmap", "README.md")]
    spec, cont = parts[-1:], parts[:-1]
    secs = [t for t in terms if re.fullmatch(r"§?\d+(\.\d+)+", t)]
    secs = [t.lstrip("§") for t in secs]
    nk = [k for k in (namekey(t) for t in terms if not re.fullmatch(r"§?\d+(\.\d+)+", t) and " " not in t) if k]
    tw = set(words(" ".join(t for t in terms if not re.fullmatch(r"§?\d+(\.\d+)+", t))))
    hits = []
    for r in rows_all():
        m = rm_match(spec, cont, r) if parts else 0
        if m == 1 and not (set(x.lower() for x in spec) & set(x.lower() for x in r["rm"] + r["rc"])):
            m = 0                                        # only the container in common (another sub-roadmap)
        s = [x for x in secs if x in r["sec"]]
        n = [k for k in nk if k in r["nm"] or k in r["t"].lower()]
        w = sorted(tw & set(r["tw"]))
        why = ([f"section {','.join(s)}"] if s else []) + ([f"name {','.join(n)[:60]}"] if n else []) + ([f"title words {','.join(w)[:60]}"] if len(w) >= 2 else [])
        if m and (s or n):
            kind = "HIT"
        elif len(n) >= 1 and any("_" in k and len(k) >= 12 for k in n):
            kind = "HIT"; why.append("no roadmap named there" if not r["rm"] else "other roadmap named there")
        elif m and (len(w) >= 2 or not terms):
            kind = "weak"
        elif len(w) >= 3 and len(w) >= 0.6 * len(tw):
            kind = "weak"; why.append("no common roadmap")
        else:
            continue
        if me and r["u"] == me:
            why.append("ANOTHER MACHINE OF OUR OWN ACCOUNT")
        hits.append((kind, r, "; ".join(why) or "same roadmap"))
    return hits


def own_claim(j):
    """True when this valid lease belongs to this worker (TAUCETI_WORKER_ID) and was made within 6 hours."""
    me = os.environ.get("TAUCETI_WORKER_ID", "")
    if not me or str(j.get("owner") or "") != me:
        return False
    try:
        made = float(j.get("acquired_at"))
    except (TypeError, ValueError):
        return False
    age = time.time() - made
    return -300 <= age <= 6 * 3600


def claims(roadmap, terms, tok=""):
    """valid claims of the claim store on this roadmap, read now -> (lines, number of claim refs not read).
    A claim is refs/tauceti-claims/author/<roadmap>/<id>; its commit message is the lease (owner, host, expires_at).
    All claims under the roadmap's own name are read; under a container (ShortGRH/<id>) only those whose id shares a
    section number or a word with the question, the others are counted. Raises RuntimeError when the store cannot be read."""
    parts = [x.lower() for x in roadmap.strip("`").split("/") if x and x not in ("TauCetiRoadmap", "README.md")]
    if not parts:
        return [], 0
    refs, url = [], f"{GH}/repos/{CLAIMS}/git/matching-refs/tauceti-claims/author/?per_page=100"
    for _ in range(30):
        page, h = get(url, tok)
        refs += page
        m = re.search(r'<([^>]+)>;\s*rel="next"', h.get("Link") or "")
        if not m:
            break
        url = m.group(1)
    else:
        raise RuntimeError("the claim store has more pages than expected")
    toks = {t.lstrip("§").lower() for t in terms if re.fullmatch(r"§?\d+(\.\d+)+", t)} | set(words(" ".join(terms))) | {k for k in map(namekey, terms) if k}
    take, skipped = [], 0
    for r in refs:
        c = str(r.get("ref", "")).split("/author/", 1)[-1].split("/")
        rm, cid = [x.lower() for x in c[:-1]], c[-1].lower()
        if parts[-1] in rm:
            take.append(("CLAIM", r))
        elif set(parts[:-1]) & set(rm):
            if any(t in cid or t.replace("_", "-") in cid for t in toks):
                take.append(("claim?", r))
            else:
                skipped += 1

    def lease(x):
        kind, r = x
        j = json.loads(get(f"{GH}/repos/{CLAIMS}/git/commits/{r['object']['sha']}", tok)[0]["message"])
        return kind, r["ref"].split("/tauceti-claims/", 1)[-1], j
    out = []
    with cf.ThreadPoolExecutor(8) as ex:
        for kind, key, j in ex.map(lease, take):
            left = (float(j.get("expires_at") or 0) - time.time()) / 60
            if left > 0:
                line = f"{kind:6} {clean(key, 120)} by {clean(j.get('owner'), 20)} on {clean(j.get('host'), 20)}, valid for {left:.0f} more minutes"
                # A resumed worker asks before it claims again. Its own earlier claim (same worker id, made within 6 hours)
                # is still its own: it is shown as OWN and does not count as a CLAIM of another worker.
                if kind == "CLAIM" and own_claim(j):
                    line = "own   " + line[6:] + "; this worker's own earlier claim, still yours"
                out.append(line)
    return out, skipped


def fmt(kind, r, why):
    return f"{kind:4} {NAMES[r['s']]} #{r['n']} by {r['u']}, opened {r['d'].replace('T', ' ')}, [{','.join(r['l']) or 'no label'}]: {why} | {r['t'][:100]}"


def pairs(me, rows=None):
    "open pull requests of `me` against all others -> [(kind real|weak, ours, other, why)]"
    rows = rows_all() if rows is None else rows
    mine = [r for r in rows if r["u"] == me]
    out = []
    for a in mine:
        for b in rows:
            if b["u"] == me:
                continue
            m = rm_match(a["rm"], a["rc"], b)
            if not m:
                continue
            p = [x for x in a["sec"][:2] if x in b["sec"][:2]]
            n = [k for k in a["nm"] if k in b["nm"]]
            w = sorted(set(a["tw"]) & set(b["tw"]))
            near = len(w) >= 3 and len(w) >= 0.6 * min(len(a["tw"]), len(b["tw"]))
            why = ([f"section {','.join(p)}"] if p else []) + ([f"{len(n)} same names ({n[0][:40]})"] if n else []) + ([f"title words {','.join(w)[:50]}"] if len(w) >= 2 else [])
            # real = same roadmap, same leading section, and the same subject by two names or by nearly the same title; a shared
            # section alone (sections hold several results) or a few shared words are only a hint
            if m == 2 and p and (len(n) >= 2 or (near and len(w) >= 0.8 * min(len(a["tw"]), len(b["tw"])))):
                kind = "real"
            elif m == 2 and len(n) >= 3 and len(w) >= 2:
                kind = "real"
            elif m == 1 and p and len(n) >= 2 and len(w) >= 2:
                kind = "real"
            elif m == 2 and (p or len(n) >= 2 or near or (n and len(w) >= 2)):
                kind = "weak"
            else:
                continue
            out.append((kind, a, b, "same roadmap, " + "; ".join(why)))
    return out


def main(a):
    if not a or a[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    if a[0] == "refresh":
        st = refresh(force="--force" in a)
        return 2 if problems(st) else 0
    if a[0] == "status":
        st = load("status.json", {})
        print(state_line(st))
        return 2 if problems(st) else 0
    if a[0] == "ask" and len(a) >= 2:
        st = load("status.json", {}) or {}
        if any(time.time() - (st.get(s) or {}).get("at", 0) > MIN_AGE for s in ("github", "forge")):
            st = refresh(quiet=True)
        hits = ask(a[1], a[2:], st.get("me", ""))
        for kind in ("HIT", "weak"):
            for h in sorted((h for h in hits if h[0] == kind), key=lambda h: h[1]["d"]):
                print(fmt(*h))
        cl, skipped, cerr = [], 0, ""
        try:
            cl, skipped = claims(a[1], a[2:], token())
        except Exception as e:
            cerr = clean(e, 160)
        for l in cl:
            print(l)
        bad = problems(st)
        c = lambda k: sum(1 for h in hits if h[0] == k)
        nc = sum(1 for l in cl if l.startswith("CLAIM"))
        print(f"taken: {c('HIT')} open pull requests (HIT), {nc} valid claims on the roadmap (CLAIM), {c('weak')} weak hints, for {a[1]} {' '.join(a[2:])}".rstrip()
              + (f"; {skipped} claims under the parent roadmap were not read (their ids share nothing with the question)" if skipped else ""))
        for b in bad:
            print("taken: CANNOT SAY that the target is free: " + b)
        if bad:
            print("taken: look on that server yourself, page by page until an empty page (a list with a limit is not enough)")
        else:
            s = lambda k: st[k]
            print(f"taken: both lists complete (GitHub {s('github')['got']}, project server {s('forge')['got']} open), {max(time.time() - s('github')['at'], time.time() - s('forge')['at']) / 60:.0f} min old")
        if cerr:
            print(f"taken: CANNOT SAY which claims are valid ({cerr}): list them with `git ls-remote https://github.com/{CLAIMS} 'refs/tauceti-claims/author/*'` and read the roadmap's lines")
            bad.append(cerr)
        return 2 if bad else 1 if c("HIT") or nc else 0
    if a[0] == "pairs" and len(a) >= 2:
        st = load("status.json", {}) or {}
        ps = pairs(a[1])
        if "--json" in a:
            print(json.dumps(dict(problems=problems(st), pairs=[dict(kind=k, a=x, b=y, why=w) for k, x, y, w in ps]), ensure_ascii=False))
        else:
            for k, x, y, w in ps:
                print(f"{k:4} ours {NAMES[x['s']]} #{x['n']} ({x['d']}, {','.join(x['l'])}) | other {NAMES[y['s']]} #{y['n']} by {y['u']} ({y['d']}, {','.join(y['l'])}) | {w}")
            print(state_line(st))
        return 2 if problems(st) else 0
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf8", errors="replace")
        except Exception:
            pass
    sys.exit(main(sys.argv[1:]))
