"""Declaration names that the name and the statement together decide (first seen 2026-12-23). Judgement: one question per name.
Ask, never block. One check for several classes:
- inverse in front: a name part eq_inv_A_mul_B needs a right side that begins with A inverse; otherwise the name ends in _inv (ledger 248);
- .eq for uniqueness: a lemma that two witnesses are equal is .unique; .eq only unpacks a definition (ledger 109);
- a name of an existential that leaves out a part of the conclusion (ledger 133, 207) and a composite name (ledger 120) are
  not decided here: they need the meaning of the conclusion."""
import re

ask = "naming: change the name, or answer in steps.md"   # may ask, never block
covers = ["naming", "ledger 248 inverse-in-front", "ledger 109 eq-for-uniqueness"]
silent_on = [("theorem eq_inv_weight_mul_x (x : Real) : x = weight⁻¹ * x := rfl\n", "")]
fires_on = [("theorem eq_inv_weight_mul_x (x : Real) : x = (weight * x)⁻¹ := rfl\n", ""),
            ("theorem IsThing.eq {a b : T} (ha : IsThing a) (hb : IsThing b) : a = b := rfl\n", "")]
DECL = re.compile(r"^\s*(?:@\[[^\]]*\]\s*)*(?:(?:public|private|protected|noncomputable|scoped|nonrec)\s+)*"
                  r"(?:theorem|lemma)\s+([^\s({\[:⦃]+)")
INV_FRONT = re.compile(r"(?:^|[._])eq_inv_([A-Za-z]\w*?)_mul_([A-Za-z]\w*?)(?:_inv)?$")


def statements(lines, i):
    sig = []
    for l in lines[i:i + 25]:
        sig.append(l)
        if ":=" in l or re.search(r"\s:=\s*$", l): break
    return "\n".join(sig)


def find(files, body):
    out = []
    for name, text in files.items():
        lines = text.split("\n")
        for i, l in enumerate(lines):
            m = DECL.match(l)
            if not m: continue
            d, short, n = m[1], m[1].split(".")[-1], i + 1
            sig = statements(lines, i)
            rhs = sig.split(":= ")[0]
            k = INV_FRONT.search(d)
            if k and not d.endswith("_inv"):
                a = k[1]
                concl = rhs.rsplit("=", 1)[-1] if "=" in rhs else rhs
                inv_a = re.search(r"\(?\s*" + re.escape(a) + r"\s*\)?\s*⁻¹", concl)
                if "⁻¹" in concl and not inv_a:
                    out.append((name, n, f"'{d}' puts the inverse in front, but the right side does not begin with '{a}' inverse: "
                                         "a name ..._A_mul_B_inv says that the product is inverted"))
            if short == "eq" and "." in d:
                out.append((name, n, f"'{d}': if it says that two witnesses are equal, the name is .unique; .eq only unpacks a definition"))
    return out
