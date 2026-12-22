"""
Make the restricted file: pseudonymised ranks and ratios of the 596 scientists.

Added in dpac v1.1.1. Run by the author on the private summary of the run
(`selfcite_summary.csv`), which is not released; published so that the
content of the file and the way it was made can be inspected.

Usage:
    python make_restricted_file.py SUMMARY OUTDIR [--results results.json]

OUTDIR is a new folder outside any git repository. It receives everything
that is uploaded to the restricted Zenodo record:
    selfcite_2026-11_ranks_ratios_RESTRICTED.csv   the file
    README_restricted_file.md                      its description
    recompute_from_restricted_file.py              copy of the released script
    results.json                                   copy of the released results

One row for each included scientist (inclusion as in the analysis):
    id                       random, drawn anew each time the script is run
    field                    one of the five fields
    reference_group          1 for the random reference group, else 0
    rank_*                   within-field rank (1 = lowest value, average ranks
                             for ties) by total citations under full counting,
                             the list's self-citation rule, equal shares and
                             harmonic shares
    pooled_rank_*            the same four ranks among the reference group
                             pooled across fields; empty for other rows
    coauthor_share_of_self   co-author links / (own + co-author links), rounded
                             to 3 decimals; empty without self-citations
    h_kept_all_or_nothing    h without own and co-author links / h, 2 decimals
    h_kept_fractional        h under the fractional (equal) rule / h, 2 decimals

Safeguards:
  * No label, name, OpenAlex id, count, h value, stratum or list value is
    written. The ratios are rounded because an unrounded ratio of two small
    whole numbers gives them away (0.956521739... can only be 22/23, 44/46 and
    so on, so it reveals h).
  * Identifiers and row order come from the operating system's random source.
    No seed exists, nothing is stored or printed that links a row to a person.
  * The script stops, and writes nothing, if the input does not reproduce the
    released D and Q exactly, if OUTDIR lies inside a git repository, or if a
    restricted file is already there.
Only counts and results at field level are printed.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import secrets
import shutil
import sys
from pathlib import Path

import pandas as pd
from scipy import stats

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
A = importlib.import_module("analyse_selfcite_2026-11")            # inclusion rules, unchanged
R = importlib.import_module("recompute_from_restricted_file")      # columns, rounding, measures

FILE_NAME = "selfcite_2026-11_ranks_ratios_RESTRICTED.csv"
README_NAME = "README_restricted_file.md"
VALUES = {            # suffix of the rank columns -> column of the summary that is ranked
    "full": "all_cites",
    "self_rule": "excl_shared_cites",
    "equal": "all_credit_equal",
    "harmonic": "all_credit_harmonic",
}

README = """\
# Restricted file: scientist-level ranks and ratios

Pseudonymised data underlying the OpenAlex-based ranking results of:

> Samaras, A. G. (2026). Credit sharing reorders researchers more than
> self-citation handling: A note on the 2026 Stanford/Elsevier science-wide
> author databases. *MetaArXiv preprint*.
> https://doi.org/10.31222/osf.io/njb39_v1

Code, analysis plan and field-level results:
https://github.com/achilleassamaras/dpac/tree/v1.1.1/analyses/selfcite_2026-11

## Terms of use

Access is given for the purpose of verifying the published results. The file
is pseudonymised, not anonymous: it must not be passed on, and no attempt may
be made to link its rows to persons.

## Content

`{file}`: {n} rows, one for each scientist
included in the analysis, in random order; UTF-8, comma-separated.
SHA-256: `{sha}`

| Column | Content |
|--------|---------|
| `id` | Random identifier, without meaning. |
| `field` | Field of the scientist in the 2026 list. |
| `reference_group` | 1 for the random reference group ({n_ref} scientists), else 0. |
| `rank_full` | Rank within the field by total citations, full counting. |
| `rank_self_rule` | The same without own and co-author citations (the list's self-citation rule). |
| `rank_equal` | The same with each paper's citations shared equally among its authors. |
| `rank_harmonic` | The same with each paper's citations shared by harmonic shares. |
| `pooled_rank_full`, `pooled_rank_self_rule`, `pooled_rank_equal`, `pooled_rank_harmonic` | The same four ranks among the reference group pooled across fields; empty for the other rows. |
| `coauthor_share_of_self` | Share of the scientist's self-citations (own and co-author links) that come from co-authors; 3 decimals; empty where there are none ({n_noself}). |
| `h_kept_all_or_nothing` | Share of the *h*-index kept when own and co-author citations are removed; 2 decimals. |
| `h_kept_fractional` | Share of the *h*-index kept when each citation is weighted by the share of the citing paper not held by overlapping authors; 2 decimals. |

Rank 1 is the lowest value; tied scientists have the average of their ranks.
Citations are OpenAlex citations from 1996-2025, as retrieved on 12 October
2026. The file holds no names, identifiers, citation counts, *h* values or
values of the list other than the field.

Scientists per field: {per_field}.

## How to check the published results

With Python 3.9 or later and `pip install numpy pandas scipy`, from this
folder:

```
python recompute_from_restricted_file.py {file}
```

The script compares the results recalculated from the file with the released
`results.json` (both are copies of the files in the repository, v1.1.1). The
measures of reordering must match exactly, the bootstrap intervals and
*p*-values within resampling error, and the medians of the ratios within the
rounding. The validation of the OpenAlex self-citation rates against those of
the list cannot be recalculated from this file, since it needs list values.
"""


def build(d: pd.DataFrame) -> pd.DataFrame:
    """The restricted table from the included rows of the summary."""
    out = pd.DataFrame({
        "field": d["field_code"].map(A.FIELDS),
        "reference_group": (d["group_code"] == "R").astype(int),
    }, index=d.index)
    in_ref = d["group_code"] == "R"
    for s, column in VALUES.items():
        out[f"rank_{s}"] = d.groupby("field_code")[column].transform(lambda v: stats.rankdata(v))
        out[f"pooled_rank_{s}"] = float("nan")
        out.loc[in_ref, f"pooled_rank_{s}"] = stats.rankdata(d.loc[in_ref, column])
    ratios = {
        "coauthor_share_of_self": d["coauthor_share_of_self"],
        "h_kept_all_or_nothing": d["excl_shared_h"] / d["all_h"],
        "h_kept_fractional": d["frac_equal_h"] / d["all_h"],
    }
    for name, (_, decimals) in R.RATIOS.items():
        out[name] = ratios[name].round(decimals)

    ids: set[str] = set()
    while len(ids) < len(out):
        ids.add(secrets.token_hex(4))
    ids_in_random_order = list(ids)
    secrets.SystemRandom().shuffle(ids_in_random_order)
    # The letter keeps spreadsheet programs from reading an id such as 1234e567 as a number.
    out["id"] = ["r" + i for i in ids_in_random_order]
    order = list(range(len(out)))
    secrets.SystemRandom().shuffle(order)
    return out.iloc[order].reset_index(drop=True)[R.COLUMNS]


def in_git_repository(path: Path) -> bool:
    path = path.resolve()
    return any((p / ".git").exists() for p in (path, *path.parents))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Make the pseudonymised ranks-and-ratios file.")
    ap.add_argument("summary", type=Path, help="the private selfcite_summary.csv of the run")
    ap.add_argument("outdir", type=Path, help="new folder, outside any git repository")
    ap.add_argument("--results", type=Path, default=HERE / "results.json", help="released results.json")
    args = ap.parse_args(argv)

    if in_git_repository(args.outdir):
        print(f"Stopped: {args.outdir} is inside a git repository. Choose a folder outside it.")
        return 2
    target = args.outdir / FILE_NAME
    if target.exists():
        print(f"Stopped: {target} already exists. A new run would draw new identifiers;\n"
              "delete or rename the old folder first if that is what you want.")
        return 2

    d, steps, _ = A.load_level2(args.summary)
    print("Inclusion:")
    for step, n in steps:
        print(f"  {step}: {n}")
    table = build(d)

    # The input must be the summary of the released run: D and Q have to match exactly.
    released = R.released_values(json.loads(args.results.read_text(encoding="utf-8")))
    problems = R.point_differences(R.recompute(table), released)
    if problems:
        print(f"\nStopped, nothing written: the input does not reproduce {args.results.name}:")
        print("\n".join("  " + p for p in problems[:10]))
        return 1

    args.outdir.mkdir(parents=True, exist_ok=True)
    table.to_csv(target, index=False, encoding="utf-8", lineterminator="\n", float_format="%g")
    pd.testing.assert_frame_equal(R.load(target), table, check_dtype=False)      # nothing lost in writing
    sha = hashlib.sha256(target.read_bytes()).hexdigest()
    counts = table["field"].value_counts()
    (args.outdir / README_NAME).write_text(README.format(
        file=FILE_NAME, n=len(table), n_ref=int(table["reference_group"].sum()), sha=sha,
        n_noself=int(table["coauthor_share_of_self"].isna().sum()),
        per_field="; ".join(f"{f} {counts[f]}" for f in R.FIELDS)), encoding="utf-8")
    shutil.copyfile(HERE / "recompute_from_restricted_file.py", args.outdir / "recompute_from_restricted_file.py")
    shutil.copyfile(args.results, args.outdir / "results.json")

    print(f"\nWritten to {args.outdir}:")
    print(f"  {FILE_NAME}: {len(table)} rows, {len(table.columns)} columns")
    print(f"  {README_NAME}, recompute_from_restricted_file.py, results.json")
    print(f"SHA-256 of the file: {sha}")
    print("D and Q computed from the table match the released results exactly.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
