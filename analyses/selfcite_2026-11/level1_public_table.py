"""
Recompute the Scopus-derived (Level 1) results from the public list alone.

Added in dpac v1.1.1. The released `analyse_selfcite_2026-11.py` needs the
scientist-level summary file even for the Level 1 results, so it cannot be
run by others as it stands. This script runs the same function (`level1`) on
the two public tables only: no OpenAlex data, no access key, no private file.

Inputs, both from the 2026 list (Elsevier Data Repository, V9,
https://elsevier.digitalcommonsdata.com/datasets/btchxktzyw/9):
    TABLE1   career-long Table 1 (Table_1_Authors_career_....xlsx, sheet Data)
    TABLE3   career-long Table 3 (Table_3_maxlog_career_....xlsx)

Usage:
    python level1_public_table.py TABLE1 TABLE3 [--results results.json]
                                  [--output level1_recomputed.json]

The script prints the field-level values, compares every one of them with the
`level1` block of the released `results.json` (by default the copy next to
this script) and exits with 0 if all agree, 1 if any differs. The table is
large: reading it takes some seconds with `python-calamine` installed and a
few minutes with `openpyxl`.

What the two comparisons are:
    Q self     c-score against the c-score without self-citations, `c` and
               `c (ns)` in the table: share of scientists who change quintile
               within the field.
    Q credit   `c (ns)` against a composite restricted to the four indicators
               that take co-authorship into account (hm-index; citations to
               single-, single/first- and single/first/last-author papers).
               No citation is shared among co-authors in this comparison.
"""

from __future__ import annotations

import argparse
import importlib
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
A = importlib.import_module("analyse_selfcite_2026-11")   # the released analysis, unchanged

TOLERANCE = 1e-9      # counts must be equal; shares and D may differ by rounding noise only


def compare(new: dict, released: dict) -> list[str]:
    """Differences between two `level1` blocks, as readable lines (none: they agree)."""
    out = []
    for block in sorted(set(new) | set(released)):
        a, b = new.get(block), released.get(block)
        if a is None or b is None:
            out.append(f"{block}: present in one of the two only")
            continue
        for key in sorted(set(a) | set(b)):
            x, y = a.get(key), b.get(key)
            if x is None or y is None:
                if not (x is None and y is None):
                    out.append(f"{block}.{key}: recomputed {x}, released {y}")
            elif not math.isclose(x, y, rel_tol=0.0, abs_tol=0 if isinstance(y, int) else TOLERANCE):
                out.append(f"{block}.{key}: recomputed {x}, released {y}")
    return out


def table(level1: dict) -> str:
    head = f"{'Field':<26}{'listed':>8}{'D self':>9}{'Q self':>9}{'D credit':>10}{'Q credit':>10}"
    rows = [head, "-" * len(head)]
    total = 0
    for code, field in A.FIELDS.items():
        v = level1[code]
        total += v["listed"]
        rows.append(f"{field:<26}{v['listed']:>8,}{v['D_self']:>9.4f}{v['Q_self']:>9.1%}"
                    f"{v['D_credit']:>10.4f}{v['Q_credit']:>10.1%}")
    rows.append(f"{'Five fields':<26}{total:>8,}")
    return "\n".join(rows)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Recompute the Level 1 results from the public list alone.")
    ap.add_argument("table1", type=Path, help="career-long Table 1 of the list (.xlsx, or a .parquet copy)")
    ap.add_argument("table3", type=Path, help="career-long Table 3 of the list (maxlog values)")
    ap.add_argument("--results", type=Path, default=HERE / "results.json", help="released results.json")
    ap.add_argument("--output", type=Path, help="also write the recomputed values to this JSON file")
    args = ap.parse_args(argv)

    print(f"Reading {args.table1.name} ...", flush=True)
    new = A.level1(A.load_level1(args.table1), A.load_maxlog(args.table3))
    released = json.loads(args.results.read_text(encoding="utf-8"))["level1"]

    print("\nScopus-derived results, all listed scientists of each field\n")
    print(table(new))
    if args.output:
        args.output.write_text(json.dumps(new, indent=1), encoding="utf-8")
        print(f"\nWritten: {args.output}")

    differences = compare(new, released)
    n_values = sum(len(v) for v in released.values())
    if differences:
        print(f"\nResult: {len(differences)} of {n_values} values DIFFER from {args.results.name}:")
        print("\n".join("  " + d for d in differences))
        return 1
    print(f"\nResult: OK, all {n_values} values agree with {args.results.name}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
