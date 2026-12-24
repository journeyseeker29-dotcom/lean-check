"""A hypothesis or instance that may be stronger than the proof needs (first seen 2026-12-23). Judgement: one question per place.
Ask, never block. One check for several classes:
- a measure-class instance carried without use: IsOpenPosMeasure, IsLocallyFiniteMeasure, OpensMeasurableSpace (ledger 18);
- a MeasurableSet hypothesis where NullMeasurableSet is enough (ledger 29);
- SFinite forced by a product integral although the integrand has compact support (ledger 83);
- Nonempty where the empty case is fine (ledger 203);
- AEStronglyMeasurable for the base measure where the weighted measure is meant (ledger 198).
A MeasurableSet[filtration] hypothesis is not asked about."""
import re

ask = "is this hypothesis or instance used in its full strength, or does the proof only need a weaker one?"
covers = ["generality", "ledger 18 measure-class-hypothesis-not-needed", "ledger 29 measurableset-where-nullmeasurable-suffices",
          "ledger 83 sfinite-where-compact-support-suffices", "ledger 203 zero-or-top-not-nonempty",
          "ledger 198 base-measure-measurability"]
silent_on = [("theorem t {a : Type*} {m : MeasurableSpace a} {s : Set a} (hs : MeasurableSet[m] s) : True := trivial\n", "")]
fires_on = [("theorem t {a : Type*} [MeasurableSpace a] (m : Measure a) {s : Set a} (hs : MeasurableSet s) : True := trivial\n", ""),
            ("theorem t {a : Type*} [MeasurableSpace a] [SFinite (volume : Measure a)] : True := trivial\n", ""),
            ("theorem t {a : Type*} [Nonempty a] : True := trivial\n", ""),
            ("theorem t {a : Type*} [MeasurableSpace a] [IsFiniteMeasureOnCompacts (volume : Measure a)] [IsOpenPosMeasure (volume : Measure a)] : True := trivial\n", "")]
PATS = [(re.compile(r"\(\s*h\w*\s*:\s*MeasurableSet\s+(?!\[)"), "MeasurableSet hypothesis: if it is used only through an indicator or restrict, NullMeasurableSet is enough"),
        (re.compile(r"[\[(][^\]]*\]?\s*\bSFinite\b|\bSFinite\s"), "SFinite instance: for a continuous integrand with compact support the compact-support swap lemmas need no product measure"),
        (re.compile(r"\[Nonempty\b|\(\s*\w+\s*:\s*Nonempty\b"), "Nonempty hypothesis: if the statement can be given in the form its user needs (for example = top), the empty case needs no split"),
        (re.compile(r"[\[(]\s*(?:\w+\s*:\s*)?(?:IsOpenPosMeasure|IsLocallyFiniteMeasure|OpensMeasurableSpace)\b"), "measure-class instance: is it used? an unused or derivable instance is dropped"),
        (re.compile(r"\bAEStronglyMeasurable\b[^\n]*\bwithDensity\b|\bwithDensity\b[^\n]*\bAEStronglyMeasurable\b"), "AEStronglyMeasurable beside withDensity: state measurability for the weighted measure")]


def find(files, body):
    out = []
    for name, text in files.items():
        for n, l in enumerate(text.split("\n"), 1):
            if l.strip().startswith(("--", "/-")): continue
            for pat, msg in PATS:
                if pat.search(l): out.append((name, n, msg + ". " + ask))
    return out
