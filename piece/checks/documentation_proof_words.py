"""A docstring that says where a lemma is used or how it is proved ("in the proof below", "used below",
"the limit in the proof", "for the next", "will be used"). Documentation, block: the docstring is rewritten to say what the
statement gives."""
import re

covers = ["documentation", "ledger 215 docstring-describes-proof"]
silent_on = [("/-- The bound `n ≤ n + 1`. -/\ntheorem t (n : ℕ) : n ≤ n + 1 := Nat.le_succ n\n", "")]
fires_on = [("private lemma helper_bound (n : ℕ) : n ≤ n + 1 := Nat.le_succ n\n\n/-- Bound used below. -/\ntheorem t : True := trivial\n", ""),
            ("/-- The estimate, proved in the proof below by induction. -/\ntheorem t : True := trivial\n", ""),
            ("/-- The limit in the proof of the main theorem. -/\ndef c : ℕ := 1\n", "")]
WORDS = re.compile(r"in the proof below|used below|the limit in the proof|for the next|will be used", re.I)


def find(files, body):
    out = []
    for name, text in files.items():
        inside = False
        for n, l in enumerate(text.split("\n"), 1):
            s = l.strip()
            if not inside and (s.startswith("/--") or s.startswith("/-!")): inside = True
            if inside:
                mm = WORDS.search(l)
                if mm:
                    out.append((name, n, f"the docstring says `{mm[0]}`: a docstring says what the statement gives, not where it is used or how it is proved"))
                if s.endswith("-/") and not (s in ("/--", "/-!")): inside = False
    return out