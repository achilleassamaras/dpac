"""
Recompute the OpenAlex-based (Level 2) ranking results from the restricted file.

Added in dpac v1.1.1. The restricted file holds one pseudonymised row for each
of the 596 scientists of the analysis: within-field ranks under four counting
rules, and three ratios (see README.md, "The restricted file"). It is
deposited on Zenodo with restricted files; access is given on request, for
the purpose of verification.

This script stands on its own: it needs the file, the released `results.json`
(by default the copy next to this script), and numpy, pandas and scipy. It
does not import dpac or the analysis script, so that the calculation can be
read here from beginning to end.

Usage:
    python recompute_from_restricted_file.py FILE [--results results.json]
                                             [--report report.txt]

What is recomputed, and how closely it must match `results.json`:
  * D = 1 - Spearman's rho, and Q, the share of scientists who change
    quintile, for the self-citation rule, equal shares and harmonic shares
    against full counting, in each field and in the random reference group
    pooled across fields. Both depend on ranks alone: they must match exactly.
  * The 95% percentile bootstrap intervals of D and Q (2,000 resamples) and
    the one-sided paired bootstrap tests of credit sharing against the
    self-citation rule, with Holm correction across the five fields. The rows
    of the file are in random order, so the resamples differ from those of the
    original run: these must match within resampling error (four standard
    errors of the difference between two runs of 2,000 resamples).
  * The field medians of the three ratios. The ratios are rounded in the
    file, so these must match within the rounding.

What cannot be recomputed from the file: the validation of the OpenAlex
self-citation rates against those of the list, which needs list values, and
the rules and hypotheses that are not in the file.

The script prints the comparison and exits with 0 if every value matches, 1
otherwise.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

HERE = Path(__file__).resolve().parent
SEED = 20261012       # the seeds of the released analysis (plus the field index; plus 99 for the pooled group)
N_BOOT = 2000

FIELDS = {            # name in the file -> code in results.json, in the order of the analysis
    "Engineering": "ENG",
    "Physics & Astronomy": "PHY",
    "Clinical Medicine": "MED",
    "Mathematics & Statistics": "MAT",
    "Economics & Business": "ECO",
}
BASELINE = "full"
RULES = {             # suffix of the rank columns -> (rule in results.json, label)
    "self_rule": ("self_list", "Self-citations removed (list's rule)"),
    "equal": ("credit_equal", "Citations shared equally"),
    "harmonic": ("credit_harmonic", "Citations shared by harmonic shares"),
}
RATIOS = {            # column -> (label, decimals kept in the file)
    "coauthor_share_of_self": ("Co-author share of self-citations", 3),
    "h_kept_all_or_nothing": ("h kept, list's all-or-nothing rule", 2),
    "h_kept_fractional": ("h kept, fractional (equal) rule", 2),
}
COLUMNS = (["id", "field", "reference_group"]
           + [f"rank_{s}" for s in (BASELINE, *RULES)]
           + [f"pooled_rank_{s}" for s in (BASELINE, *RULES)]
           + list(RATIOS))


# ----------------------------------------------------------------------
# The measures
# ----------------------------------------------------------------------

def reorder(base: np.ndarray, alt: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """D and Q for each row of two (resamples x scientists) arrays.

    Values are ranked within each row, with average ranks for ties.
    D = 1 - Spearman's rho, which is Pearson's correlation of the ranks.
    Quintile = ceil(5 * rank / n), so that tied scientists share a quintile;
    Q is the share of scientists whose quintile differs.
    """
    base, alt = np.atleast_2d(base), np.atleast_2d(alt)
    n = base.shape[1]
    rb, ra = stats.rankdata(base, axis=1), stats.rankdata(alt, axis=1)
    zb = rb - rb.mean(axis=1, keepdims=True)
    za = ra - ra.mean(axis=1, keepdims=True)
    rho = (zb * za).sum(axis=1) / np.sqrt((zb ** 2).sum(axis=1) * (za ** 2).sum(axis=1))
    quintile_b = np.minimum(5, np.ceil(5 * rb / n))
    quintile_a = np.minimum(5, np.ceil(5 * ra / n))
    return 1.0 - rho, (quintile_b != quintile_a).mean(axis=1)


def holm(pvalues: dict) -> dict:
    """Holm-adjusted p-values for {key: p}."""
    adjusted, running = {}, 0.0
    for i, (key, p) in enumerate(sorted(pvalues.items(), key=lambda kv: kv[1])):
        running = max(running, min(1.0, (len(pvalues) - i) * p))
        adjusted[key] = running
    return adjusted


def analyse(x: pd.DataFrame, prefix: str, seed: int) -> dict:
    """Point estimates, bootstrap distributions and paired tests for one set of scientists."""
    ranks = {s: x[prefix + s].to_numpy(float) for s in (BASELINE, *RULES)}
    n = len(x)
    # The same resampled scientists are used for every rule: the tests are paired.
    idx = np.random.default_rng(seed).integers(0, n, size=(N_BOOT, n))
    out = {"n": n, "point": {}, "boot": {}, "p": {}}
    for s in RULES:
        d, q = reorder(ranks[BASELINE], ranks[s])
        out["point"][s] = {"D": float(d[0]), "Q": float(q[0])}
        bd, bq = reorder(ranks[BASELINE][idx], ranks[s][idx])
        out["boot"][s] = {"D": bd, "Q": bq}
    for s in ("equal", "harmonic"):
        for m in ("D", "Q"):
            not_larger = np.sum(out["boot"][s][m] - out["boot"]["self_rule"][m] <= 0)
            out["p"][f"{m}:{s}"] = float((not_larger + 1) / (N_BOOT + 1))
    return out


def recompute(d: pd.DataFrame) -> dict:
    res = {"fields": {}, "medians": {}}
    for k, (field, code) in enumerate(FIELDS.items()):
        x = d[d["field"] == field]
        res["fields"][code] = analyse(x, "rank_", SEED + k)
        res["medians"][code] = {c: float(x[c].median()) for c in RATIOS}
    for key in next(iter(res["fields"].values()))["p"]:
        adjusted = holm({code: r["p"][key] for code, r in res["fields"].items()})
        for code, p in adjusted.items():
            res["fields"][code].setdefault("p_holm", {})[key] = p
    res["pooled"] = analyse(d[d["reference_group"] == 1], "pooled_rank_", SEED + 99)
    return res


# ----------------------------------------------------------------------
# Reading the file, and comparing with the released results
# ----------------------------------------------------------------------

def load(path: Path) -> pd.DataFrame:
    d = pd.read_csv(path, encoding="utf-8")
    if list(d.columns) != COLUMNS:
        raise SystemExit(f"{path.name} does not have the expected columns:\n  {', '.join(COLUMNS)}")
    unknown = sorted(set(d["field"]) - set(FIELDS))
    if unknown:
        raise SystemExit(f"{path.name} has unknown fields: {unknown}")
    if d["id"].duplicated().any():
        raise SystemExit(f"{path.name} has repeated identifiers")
    return d


def released_values(results: dict) -> dict:
    """The parts of results.json that the file allows to be checked."""
    def block(b):
        return {"n": b["n"],
                "rules": {s: b["rules"][name] for s, (name, _) in RULES.items()},
                "p": {f"{m}:{s}": b["ratios"][f"{m}:{RULES[s][0]}/self_list"]["p_one_sided"]
                      for m in ("D", "Q") for s in ("equal", "harmonic")},
                "p_holm": {f"{m}:{s}": b["ratios"][f"{m}:{RULES[s][0]}/self_list"].get("p_holm")
                           for m in ("D", "Q") for s in ("equal", "harmonic")}}
    kept = results["H5"]["kept"]
    return {"fields": {c: block(results["H1_primary"][c]) for c in FIELDS.values()},
            "pooled": block(results["H1_R_pooled"]),
            "medians": {c: {"coauthor_share_of_self": results["H2_H4"]["H2"][c]["median_coauthor_share_of_self"],
                            "h_kept_all_or_nothing": kept[c]["excl_shared"]["h_kept_median"],
                            "h_kept_fractional": kept[c]["frac_equal"]["h_kept_median"]}
                        for c in FIELDS.values()}}


def same(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=0.0, abs_tol=1e-9)


def within_resampling_error(share: float, released: float) -> bool:
    """Could two runs of N_BOOT resamples give these two shares?

    Compared on the arcsine scale, on which the standard error of a share is
    1 / (2 sqrt(N_BOOT)) whatever its size; four standard errors of the
    difference are allowed.
    """
    distance = abs(math.asin(math.sqrt(share)) - math.asin(math.sqrt(released)))
    return distance <= 4 * math.sqrt(1 / (2 * N_BOOT)) + 1e-12


def interval_matches(boot: np.ndarray, released: list) -> bool:
    """Does each released end cut off about 2.5% of the recomputed resamples?

    Q takes few distinct values, so an end can coincide with many resamples;
    the share nearest to the nominal one is then used.
    """
    for level, value in zip((0.025, 0.975), released):
        below, up_to = np.mean(boot < value - 1e-9), np.mean(boot <= value + 1e-9)
        nearest = min(max(level, below), up_to)
        if not within_resampling_error(float(nearest), level):
            return False
    return True


def point_differences(res: dict, rel: dict) -> list[str]:
    """Counts, D and Q that differ from the released ones (none: they agree exactly)."""
    out = []
    for name, new, old in [(c, res["fields"][c], rel["fields"][c]) for c in rel["fields"]] + \
                          [("pooled reference group", res["pooled"], rel["pooled"])]:
        if new["n"] != old["n"]:
            out.append(f"{name}: {new['n']} scientists, released {old['n']}")
        for s in RULES:
            for m in ("D", "Q"):
                a, b = new["point"][s][m], old["rules"][s][m]
                if not same(a, b):
                    out.append(f"{name}, {s}, {m}: recomputed {a}, released {b}")
    return out


def compare(res: dict, rel: dict) -> tuple[str, int, int]:
    """The report, the number of values checked and the number that do not match."""
    lines: list[str] = []
    checked = failed = 0

    def verdict(*oks: bool) -> str:
        nonlocal checked, failed
        checked += len(oks)
        failed += sum(not ok for ok in oks)
        return "ok" if all(oks) else "DIFFERS"

    def measure_rows(name, new, old):
        for s, (_, label) in RULES.items():
            for m in ("Q", "D"):
                value, boot = new["point"][s][m], new["boot"][s][m]
                lo, hi = np.percentile(boot, [2.5, 97.5])
                r = old["rules"][s]
                r_lo, r_hi = r[f"{m}_ci"]
                f = (lambda v: f"{100 * v:5.1f}%") if m == "Q" else (lambda v: f"{v:6.4f}")
                ok = verdict(same(value, r[m]), interval_matches(boot, r[f"{m}_ci"]))
                lines.append(f"  {label:<43}{m}  {f(r[m])} [{f(r_lo)}, {f(r_hi)}]   "
                             f"{f(value)} [{f(lo)}, {f(hi)}]   {ok}")

    def test_rows(new, old):
        for s in ("equal", "harmonic"):
            for m in ("Q", "D"):
                key = f"{m}:{s}"
                ok = verdict(within_resampling_error(new["p"][key], old["p"][key]))
                label = f"Test: {s} shares > self-citation rule"
                text = f"  {label:<43}{m}  "
                text += f"p {old['p'][key]:.4f}".ljust(9)
                holm_old, holm_new = old["p_holm"].get(key), new.get("p_holm", {}).get(key)
                text += (f" (Holm {holm_old:.4f})" if holm_old is not None else "").ljust(17)
                text += f"p {new['p'][key]:.4f}" + (f" (Holm {holm_new:.4f})" if holm_new is not None else "")
                lines.append(f"{text}   {ok}")

    lines.append(f"{'':<48}{'released':<26}recomputed from the file")
    for field, code in FIELDS.items():
        new, old = res["fields"][code], rel["fields"][code]
        lines.append(f"\n{field}, n = {new['n']} (released {old['n']})   {verdict(new['n'] == old['n'])}")
        measure_rows(code, new, old)
        test_rows(new, old)
    new, old = res["pooled"], rel["pooled"]
    lines.append(f"\nRandom reference group, pooled across fields, n = {new['n']} (released {old['n']})   "
                 f"{verdict(new['n'] == old['n'])}")
    measure_rows("pooled", new, old)
    test_rows(new, old)

    lines.append("\nMedians of the ratios (released / recomputed from the rounded values)")
    for c, (label, decimals) in RATIOS.items():
        lines.append(f"  {label}")
        for field, code in FIELDS.items():
            a, b = res["medians"][code][c], rel["medians"][code][c]
            ok = verdict(abs(a - b) <= 0.5 * 10 ** -decimals + 1e-9)
            lines.append(f"    {field:<26}{100 * b:5.1f}%  {100 * a:5.1f}%   {ok}")
    return "\n".join(lines), checked, failed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Recompute the Level 2 ranking results from the restricted file.")
    ap.add_argument("file", type=Path, help="the restricted file (.csv)")
    ap.add_argument("--results", type=Path, default=HERE / "results.json", help="released results.json")
    ap.add_argument("--report", type=Path, help="also write the comparison to this text file")
    args = ap.parse_args(argv)

    d = load(args.file)
    released = released_values(json.loads(args.results.read_text(encoding="utf-8")))
    text, checked, failed = compare(recompute(d), released)
    text += ("\n\nD and Q: exact match required. Intervals and p-values: match within resampling error.\n"
             "Medians: match within the rounding of the file.\n")
    text += (f"\nResult: OK, all {checked} values match {args.results.name}." if not failed
             else f"\nResult: {failed} of {checked} values DO NOT match {args.results.name}.")
    print(text)
    if args.report:
        args.report.write_text(text + "\n", encoding="utf-8")
        print(f"Written: {args.report}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
