"""`private` on a lemma whose statement uses only Mathlib types (general infrastructure hidden).
Ask, only at that trigger. A statement "uses only Mathlib types" here means: no name in it is a structure, class,
inductive, def, abbrev or namespace declared in the files of the piece. A project type declared in another file is not
seen, so the question can come at such a lemma too; it is a question, not a block.
Rows: ledger 56, 114, 162, 163."""
import re

covers = ["api-design", "ledger 56 general-fact-private-or-inline-in-leaf-file", "ledger 114 key-lemma-private",
          "ledger 162 private-general-lemma-in-topic-file", "ledger 163 packing-bound-private"]
ask = "general infrastructure hidden? make it public in the file of its subject"
silent_on = [("def myTopicValue (n : ℕ) : ℕ := n\n\nprivate theorem myTopicValue_le (n : ℕ) : myTopicValue n ≤ n := le_rfl\n", "")]
fires_on = [("def myTopicValue (n : ℕ) : ℕ := n\n\nprivate theorem add_le_two_mul (n : ℕ) : n + n ≤ 2 * n := by omega\n", ""),
            ("namespace Finset\n\nprivate lemma sum_range_le (n : ℕ) : ∑ i ∈ Finset.range n, i ≤ n * n := by simp\n\nend Finset\n", "")]
DECL = re.compile(r"(?m)^\s*(?:@\[[^\]]*\]\s*)*(?:(?:public|private|protected|noncomputable|scoped|nonrec)\s+)*"
                  r"(?:structure|class|inductive|def|abbrev)\s+([^\s({\[:⟨]+)")
PRIV = re.compile(r"^\s*(?:@\[[^\]]*\]\s*)?(?:public\s+)?private\s+(?:noncomputable\s+)?(?:theorem|lemma)\s+(\S+)")


def project_names(files):
    names = set()
    for t in files.values():
        for mm in DECL.finditer(t):
            names.add(mm[1]); names.update(mm[1].split("."))
    return names


def find(files, body):
    out, proj = [], project_names(files)
    for name, text in files.items():
        lines = text.split("\n")
        for n, l in enumerate(lines, 1):
            mm = PRIV.match(l)
            if not mm: continue
            sig = "\n".join(lines[n - 1:n + 12]).split(":=")[0]
            ids = set(x for x in re.findall(r"[A-Za-z_][\w'.]*", sig))
            ids |= set(part for x in ids for part in x.split("."))
            ids -= set(mm[1].split("."))
            if not (ids & proj):
                out.append((name, n, f"private `{mm[1]}` uses only Mathlib types in its statement: " + ask))
    return out