# TEST ONLY (branch killed-rec-test): once a second the free memory and the biggest processes, while process <pid> lives.
import os, sys, time
pid = sys.argv[1]; PAGE = os.sysconf("SC_PAGE_SIZE") / 1048576
def avail():
    for l in open("/proc/meminfo"):
        if l.startswith("MemAvailable"): return int(l.split()[1]) // 1024
    return -1
def procs():
    out = []
    for p in os.listdir("/proc"):
        if not p.isdigit(): continue
        try:
            rss = int(open(f"/proc/{p}/statm").read().split()[1]) * PAGE
            if rss < 150: continue
            a = open(f"/proc/{p}/cmdline", "rb").read().decode("utf8", "replace").split("\0")
            name = os.path.basename(a[0]); what = next((x for x in a[1:] if x.endswith(".lean")), "") or " ".join(a[1:4])
            out.append((rss, name, what[-90:], len(a)))
        except Exception: pass
    return sorted(out, reverse=True)
def show(tag, t, av, ps, n):
    lean = [x for x in ps if x[1] in ("lean", "lake")]
    print(f"mem | {tag} t={t}s free={av}MB lean/lake={len(lean)} sum={sum(x[0] for x in lean):.0f}MB all>150MB={sum(x[0] for x in ps):.0f}MB", flush=True)
    for x in ps[:n]: print(f"mem |    {x[0]:.0f}MB {x[1]} {x[2]} (args {x[3]})", flush=True)
t0 = time.time(); last = 0; lastav = 99999; low = None; big = None
while os.path.exists(f"/proc/{pid}"):
    av = avail(); ps = procs(); t = int(time.time() - t0)
    if low is None or av < low[1]: low = (t, av, ps)
    if ps and (big is None or ps[0][0] > big[2][0][0]): big = (t, av, ps)
    if av < 8000 and abs(av - lastav) > 700: show("change", t, av, ps, 8); lastav = av; last = t
    elif t - last >= 30: show("tick", t, av, ps, 3); lastav = av; last = t
    time.sleep(1)
if low: show("LOWEST FREE", *low, 12)
if big: show("BIGGEST PROCESS", *big, 12)
