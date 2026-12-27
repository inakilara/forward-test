"""Takes the compositions from a file instead of deciding them, to audit a fund without knowing its rules."""
from . import compositions


def needs(options):
    c = compositions.read(options["file"])
    return {"symbols": sorted(set(c["symbol"]) - {compositions.CASH}), "first": c["hour"].min(), "last": c["hour"].max()}


def decide(store, first, last, options):
    c = compositions.read(options["file"])
    return c[c["hour"].between(first, last)]
