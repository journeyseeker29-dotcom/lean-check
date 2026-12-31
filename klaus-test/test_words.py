"""Where given words occur in the current library. No AI, no login."""
import re, subprocess, tempfile, os
L = tempfile.mkdtemp()
subprocess.run(["git", "clone", "-q", "--depth=1", "https://git.taucetiproject.org/TauCetiProject/TauCeti.git", L], check=True)
W = ["Pringsheim", "Daffodil", "Menchoff", "Menshov", "Zahorski", "Jarn[ií]k", "Hersch", "Protter", "Faber.{0,3}Krahn", "Raikov", "Burns", "Romanovsk", "Courr[eè]ge", "Dufresne", "Glicksberg",
     "Milnor.{0,3}[SŠ][cv]", "[SŠ][cv]a?rc", "Hotelling", "Scarf", "Dvoretzky", "Massart", "Wente", "Freiman", "Seeger", "Harris", "Macchi", "Soshnikov", "Egorov", "Ribet", "firstDirichletEigenvalue|dirichletEigenvalue",
     "dimH_ofDigits", "def BadlyApproximable", "def HasDensityAt", "ApproximatelyContinuousAt", "IsCondNegDef|IsConditionallyNegative", "infDist.*[Cc]oncave|concaveOn_infDist", "positiveMaximumPrinciple|PositiveMaximumPrinciple",
     "IsPositiveTypeFunction|def IsPositiveType", "IsLocallyFreeFactor|FreeFactor", "Bochner's theorem", "MeasureTheory.*IsLevyMeasure|structure IsLevyMeasure|def IsLevyMeasure", "minimalLeftIdeal|IsMinimalLeftIdeal|minimal left ideal"]
files = []
for d, _, fs in os.walk(os.path.join(L, "TauCeti")):
    for f in fs:
        if f.endswith(".lean"):
            files.append((os.path.relpath(os.path.join(d, f), L), open(os.path.join(d, f), encoding="utf8").read()))
for w in W:
    r = re.compile(w); hit = [(len(r.findall(t)), p, r.search(t)) for p, t in files if r.search(t)]
    hit.sort(key=lambda x: -x[0])
    print("@@", w, len(hit))
    for n, p, m in hit[:6]:
        t = m.string; a = t.rfind("\n", 0, m.start()) + 1; b = t.find("\n", m.end())
        print("@   ", n, p, "::", t[a:b][:150])
print("ALL GOOD")
