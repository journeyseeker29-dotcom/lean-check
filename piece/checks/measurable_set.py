"""A `MeasurableSet` hypothesis where the proof only restricts the measure or integrates an indicator, so `NullMeasurableSet` is enough. Judgement: one question."""
import re
level = "warn"
fires_on = ("theorem t {s : Set X} (hs : MeasurableSet s) : μ (s ∩ t) ≤ μ t := measure_mono Set.inter_subset_right\n", "")


def check(files, body):
    return [f"{name}:{n}: hypothesis `MeasurableSet`: is it used only through `restrict` or an indicator? "
            "If so, state `NullMeasurableSet`"
            for name, text in files.items() for n, l in enumerate(text.split("\n"), 1)
            if re.search(r"\(\s*h\w*\s*:\s*MeasurableSet\b", l)]