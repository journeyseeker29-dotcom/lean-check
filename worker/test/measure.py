# TEST ONLY (branch killed-rec-measure): memory of every lean process while process <pid> lives; public numbers only.
# Ends the biggest lean process when free memory falls under 1200 MB (this machine has no memory guard) and says so.
import os, signal, sys, time
pid = sys.argv[1]; NOKILL = len(sys.argv) > 2; PAGE = os.sysconf("SC_PAGE_SIZE") / 1048576
def mem():
    d = {}
    for l in open("/proc/meminfo"):
        k, _, v = l.partition(":")
        if k in ("MemAvailable", "SwapFree"): d[k] = int(v.split()[0]) // 1024
    return d.get("MemAvailable", -1), d.get("SwapFree", -1)
def leans():
    out = []
    for p in os.listdir("/proc"):
        if not p.isdigit(): continue
        try:
            a = open(f"/proc/{p}/cmdline", "rb").read().decode("utf8", "replace").split("\0")
            if os.path.basename(a[0]) not in ("lean", "lake"): continue
            f = next((x for x in a[1:] if x.endswith(".lean")), "") if os.path.basename(a[0]) == "lean" else "lake"
            if not f: continue
            st = {l.split(":")[0]: int(l.split()[1]) // 1024 for l in open(f"/proc/{p}/status") if l.startswith(("VmRSS", "VmSwap", "VmHWM"))}
            out.append((int(p), f.split("/TauCeti/")[-1], st.get("VmRSS", 0), st.get("VmSwap", 0), open(f"/proc/{p}/stat").read().rsplit(")", 1)[1].split()[0]))
        except Exception: pass
    return out
t0 = time.time(); seen = {}; low = 99999; lowswap = 99999; last = 0
while os.path.exists(f"/proc/{pid}"):
    free, swap = mem(); low = min(low, free); lowswap = min(lowswap, swap); t = int(time.time() - t0); ps = leans()
    for p, f, rss, sw, state in ps:
        s = seen.setdefault((p, f), dict(first=t, last=t, rss=0, total=0, swap=0, paused=0)); s["paused"] += state == "T"; s["last"] = t; s["rss"] = max(s["rss"], rss); s["swap"] = max(s["swap"], sw); s["total"] = max(s["total"], rss + sw)
    if t - last >= (20 if NOKILL else 60):
        last = t; big = max(ps, key=lambda x: x[2] + x[3], default=None)
        print(f"measure | t={t}s free={free}MB swapfree={swap}MB" + (f" biggest {big[1]} rss={big[2]}MB swap={big[3]}MB" if big else ""), flush=True)
    if 0 <= free < 1200 and not NOKILL:
        big = max((x for x in ps if x[1] != "lake"), key=lambda x: x[2] + x[3], default=None)
        if big:
            print(f"measure | DOES NOT FIT: free={free}MB swapfree={swap}MB at t={t}s: ending {big[1]} with rss={big[2]}MB swap={big[3]}MB", flush=True)
            try: os.kill(big[0], signal.SIGKILL)
            except OSError: pass
            time.sleep(3)
    time.sleep(1)
print(f"measure | lowest free memory {low} MB, lowest free swap {lowswap} MB", flush=True)
for (p, f), s in sorted(seen.items(), key=lambda kv: -kv[1]["total"])[:8]:
    if s["total"] >= 300: print(f"measure | RESULT {f}: highest rss+swap {s['total']} MB (rss {s['rss']}, swap {s['swap']}), alive {s['last'] - s['first']} s, of these paused about {s['paused']} s", flush=True)
