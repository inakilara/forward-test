"""Step 2. Decides what the fund holds. Reads the tables of step 1 and produces a file of compositions (`compositions.py`).

This folder is the only part of the pipeline that can be swapped. A fund is any module with two functions:

    needs(options) -> dict
        symbols   list of symbols the fund needs data for
        datasets  what it needs besides candles and funding (optional)
        history   days of data before the first decision (optional)
        first, last   first and last decision, if the fund sets them itself (optional)

    decide(store, first, last, options) -> DataFrame
        the compositions, for the decisions from `first` to `last`. A decision may use only what was known at its hour.

`options` is the [fund] section of the settings file. Here are two: `example`, a simple strategy that shows how the
pipeline works, and `from_file`, which takes the compositions of any fund from a file so that they can be audited.
"""
