"""Is a table downloaded live the same as the archive's?"""
import numpy as np

HALF = 0.5e-4                                       # the API sends ratios with four decimals


def _allowed(column, value):
    if column == "toptrader_ls_ratio_positions":
        return HALF
    if column == "ls_ratio_accounts":          # computed by Binance from a long share already rounded to 4 decimals
        return HALF * (1 + value) ** 2 + HALF
    return 0.0                                      # everything else must be identical


def differences(archive, live):
    """Rows only in one source, and cells that differ by more than the API's own rounding."""
    both = archive.index.intersection(live.index)
    a, b = archive.loc[both], live.loc[both, archive.columns]
    wrong = {}
    for c in archive.columns:
        x, y = a[c].to_numpy(), b[c].to_numpy()
        bad = ~(np.abs(x - y) <= _allowed(c, x) * 1.01 + 1e-12 * np.abs(x)) & ~(np.isnan(x) & np.isnan(y))
        if bad.any():
            wrong[c] = [(str(t), float(p), float(q)) for t, p, q in zip(both[bad], x[bad], y[bad], strict=True)]
    return {"rows": len(both), "only_archive": [str(t) for t in archive.index.difference(live.index)],
            "only_live": [str(t) for t in live.index.difference(archive.index)], "cells": wrong}
