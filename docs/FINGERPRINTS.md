# Fingerprints of the decisions

The composition of the fund is published one week late. So that nobody has to trust us for that week, a fingerprint (SHA-256) of every decision is public from the hour it is made. When the composition comes out, anyone can calculate the fingerprint again and compare.

```bash
python scripts/verify.py ../record        # a copy of the repo with the live record
```

## The files

| File in the record's repo | When | Content |
|---|---|---|
| `fingerprints/<day>.csv` | every hour | `hour, kind, recorded, previous, fingerprint`. Lines are only added |
| `stamps/<hour>.ots` | every hour | OpenTimestamps proof of that hour's fingerprint |
| `compositions/<first>_<last>.parquet` | a week later | `hour, symbol, weight`: what the accounting reads |
| `late/<first>_<last>.parquet` | a week later | the same, for decisions made after the hour they had to be filled. They don't count |
| `revealed/<first>_<last>.csv` | a week later | `hour, kind, decided, salt`: what is missing to calculate the fingerprints |

All times are UTC. `decided` is when the decision was ready, and `recorded` when its fingerprint was made, normally in the same minute.

## What is hashed

This text, in UTF-8, with a line feed after every line, also the last one:

```
forwardtest decision v1
hour 2027-02-01T05:00Z
recorded 2027-02-01T05:03:02.000001Z
previous <fingerprint of the hour before: 64 hexadecimal digits, or 64 zeros in the first hour>
decided 2027-02-01T05:03:01.784426Z
salt <64 hexadecimal digits>
BTCUSDT -0.05
ETHUSDT 0.0123
```

- One line for each coin, `symbol weight`, ordered by symbol (by Unicode code point). An hour with nothing to hold has the line `CASH 0.0`.
- A weight is the shortest decimal that gives back the same 64-bit number, written as Python's `repr` does: `0.0123`, `1.5e-05`.
- The salt is random and is published with the composition. Without it, somebody could try likely compositions until one matches.

A missed hour has only the first four lines, with `missed` instead of `decision`. It never gets a composition afterwards.

## What it proves, and what it doesn't

- **The composition wasn't changed.** Any other weight, coin or time gives another fingerprint.
- **No hour was removed or added.** Each fingerprint includes the one before, and missed hours have their own entry.
- **The date.** A stamp proves that a fingerprint, and all those before it, existed before a certain Bitcoin block, usually some hours later. `ots verify -d <fingerprint> <file>.ots` checks it. `decided` and `recorded` are our own clock.
- **There is only one record.** A stamp doesn't prove that: somebody could stamp many and show the best. What prevents it is that each fingerprint is public before the result of the decision is known. Keep your own copy of `fingerprints/` if you want to be sure of it.
- It says nothing about whether the fund is good.
