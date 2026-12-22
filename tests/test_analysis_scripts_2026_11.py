"""
Tests of the three scripts added to analyses/selfcite_2026-11 in v1.1.1:
level1_public_table.py, make_restricted_file.py and
recompute_from_restricted_file.py.

All data are invented. The scripts need numpy, pandas and scipy (and openpyxl
for the workbook test), which dpac itself does not; the tests are skipped
where these are missing.
"""

from __future__ import annotations

import importlib
import json
import re
import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pd = pytest.importorskip("pandas")
pytest.importorskip("scipy", minversion="1.10")          # needed by the released analysis script

FOLDER = Path(__file__).resolve().parents[1] / "analyses" / "selfcite_2026-11"
sys.path.insert(0, str(FOLDER))
A = importlib.import_module("analyse_selfcite_2026-11")
R = importlib.import_module("recompute_from_restricted_file")
M = importlib.import_module("make_restricted_file")
L1 = importlib.import_module("level1_public_table")

BOOT = 200


@pytest.fixture(autouse=True)
def _fewer_resamples(monkeypatch):
    monkeypatch.setattr(A, "N_BOOT", BOOT)
    monkeypatch.setattr(R, "N_BOOT", BOOT)


def invented_summary(seed: int = 1) -> pd.DataFrame:
    """A summary table with the columns the scripts read; sizes not divisible by five."""
    rng = np.random.default_rng(seed)
    rows = []
    for k, code in enumerate(A.FIELDS):
        for group, size in {"S": 13, "B": 12, "C": 13, "R": 9 + k}.items():
            for i in range(size):
                cites = int(rng.integers(20, 400)) * 10                      # ties occur
                own, co = int(cites * rng.uniform(0, 0.1)), int(cites * rng.uniform(0, 0.2))
                h = int(rng.integers(12, 60))
                rows.append({
                    "label": f"TST-{code}-{group}-{i:03d}", "field_code": code, "group_code": group,
                    "status": "ok", "match_flag": "high", "nc9625": cites,
                    "all_cites": cites, "excl_shared_cites": cites - own - co,
                    "excl_network_cites": cites - own - 2 * co,
                    "frac_equal_cites": round(cites - 0.4 * (own + co), 6),
                    "all_credit_equal": round(cites * rng.uniform(0.1, 0.7), 6),
                    "all_credit_harmonic": round(cites * rng.uniform(0.1, 0.7), 6),
                    "all_h": h, "excl_shared_h": h - int(rng.integers(0, 6)),
                    "frac_equal_h": h - int(rng.integers(0, 3)), "all_hm": round(h * rng.uniform(0.2, 0.9), 6),
                    "coauthor_share_of_self": round(co / (own + co), 6) if own + co else float("nan"),
                })
    d = pd.DataFrame(rows)
    d.loc[5, "coauthor_share_of_self"] = float("nan")
    excluded = d.iloc[[0]].assign(label="TST-X", status="skipped_over_80000_citations")
    far_off = d.iloc[[1]].assign(label="TST-Y", nc9625=d["all_cites"].iloc[1] * 10)
    return pd.concat([d, excluded, far_off], ignore_index=True)


def released_from(d: pd.DataFrame) -> dict:
    """What the released analysis would write to results.json for these rows."""
    kept = {c: {} for c in A.FIELDS}
    h2 = {}
    for c in A.FIELDS:
        x = d[d.field_code == c]
        for rule in ("excl_shared", "frac_equal"):
            kept[c][rule] = {"h_kept_median": float((x[f"{rule}_h"] / x["all_h"]).median())}
        h2[c] = {"median_coauthor_share_of_self": float(x["coauthor_share_of_self"].median())}
    return {"H1_primary": A.run_h1(d, "primary"),
            "H1_R_pooled": A.h1_block(d[d.group_code == "R"], np.random.default_rng(A.SEED + 99), test=True),
            "H2_H4": {"H2": h2}, "H5": {"kept": kept}}


@pytest.fixture()
def run(tmp_path):
    summary, results = tmp_path / "selfcite_summary.csv", tmp_path / "results.json"
    invented_summary().to_csv(summary, index=False)
    d, _, _ = A.load_level2(summary)
    results.write_text(json.dumps(released_from(d)), encoding="utf-8")
    return summary, results, d, tmp_path / "restricted"


# ----------------------------------------------------------------------
# recompute_from_restricted_file.py against the released analysis
# ----------------------------------------------------------------------

def test_same_rows_and_seeds_give_the_released_analysis(run):
    """In the original row order, ranks give the same estimates, intervals and p-values."""
    _, _, d, _ = run
    ranks = pd.DataFrame({"field": d["field_code"].map(A.FIELDS),
                          "reference_group": (d["group_code"] == "R").astype(int)})
    for s, column in M.VALUES.items():
        ranks[f"rank_{s}"] = d.groupby("field_code")[column].rank()
        ranks[f"pooled_rank_{s}"] = d.loc[d.group_code == "R", column].rank()
    for c in R.RATIOS:
        ranks[c] = 0.0
    new, old = R.recompute(ranks), released_from(d)
    pairs = [(new["fields"][c], old["H1_primary"][c]) for c in A.FIELDS] + [(new["pooled"], old["H1_R_pooled"])]
    for a, b in pairs:
        assert a["n"] == b["n"]
        for s, (rule, _) in R.RULES.items():
            for m in ("D", "Q"):
                assert a["point"][s][m] == pytest.approx(b["rules"][rule][m], abs=1e-12)
                assert np.percentile(a["boot"][s][m], [2.5, 97.5]) == pytest.approx(b["rules"][rule][f"{m}_ci"], abs=1e-12)
        for s in ("equal", "harmonic"):
            for m in ("D", "Q"):
                ref = b["ratios"][f"{m}:{R.RULES[s][0]}/self_list"]
                assert a["p"][f"{m}:{s}"] == pytest.approx(ref["p_one_sided"])
                if "p_holm" in ref:
                    assert a["p_holm"][f"{m}:{s}"] == pytest.approx(ref["p_holm"])


def test_field_codes_agree_with_the_analysis():
    assert {v: k for k, v in R.FIELDS.items()} == A.FIELDS
    assert (R.SEED, list(R.FIELDS.values())) == (A.SEED, list(A.FIELDS))


def test_released_results_hold_what_the_script_checks():
    rel = R.released_values(json.loads((FOLDER / "results.json").read_text(encoding="utf-8")))
    assert sum(b["n"] for b in rel["fields"].values()) == 596
    assert rel["pooled"]["n"] == 102


# ----------------------------------------------------------------------
# make_restricted_file.py
# ----------------------------------------------------------------------

def test_file_is_made_and_reproduces_the_results(run, capsys):
    summary, results, d, outdir = run
    assert M.main([str(summary), str(outdir), "--results", str(results)]) == 0
    printed = capsys.readouterr().out
    assert "TST" not in printed
    assert sorted(p.name for p in outdir.iterdir()) == sorted(
        [M.FILE_NAME, M.README_NAME, "recompute_from_restricted_file.py", "results.json"])
    sha = re.search(r"SHA-256 of the file: (\w{64})", printed).group(1)
    assert sha in (outdir / M.README_NAME).read_text(encoding="utf-8")

    assert R.main([str(outdir / M.FILE_NAME), "--results", str(results)]) == 0
    assert "Result: OK" in capsys.readouterr().out


def test_file_holds_only_what_it_should(run):
    summary, results, d, outdir = run
    M.main([str(summary), str(outdir), "--results", str(results)])
    text = (outdir / M.FILE_NAME).read_text(encoding="utf-8")
    t = pd.read_csv(outdir / M.FILE_NAME)
    assert list(t.columns) == R.COLUMNS
    assert len(t) == len(d) and t["id"].is_unique
    assert "TST" not in text and t["id"].str.fullmatch(r"r[0-9a-f]{8}").all()
    # ranks, not counts
    for s in M.VALUES:
        for field, x in t.groupby("field"):
            assert x[f"rank_{s}"].between(1, len(x)).all()
            assert x[f"rank_{s}"].sum() == len(x) * (len(x) + 1) / 2
        ref = t[t.reference_group == 1][f"pooled_rank_{s}"]
        assert ref.between(1, len(ref)).all()
        assert t[t.reference_group == 0][f"pooled_rank_{s}"].isna().all()
    # ratios are rounded in the file itself
    for c, (_, decimals) in R.RATIOS.items():
        values = [row.split(",")[R.COLUMNS.index(c)] for row in text.splitlines()[1:]]
        assert max(len(v.partition(".")[2]) for v in values) <= decimals


def test_identifiers_and_order_are_new_each_time(run):
    _, _, d, _ = run
    a, b = M.build(d), M.build(d)
    assert not set(a["id"]) & set(b["id"])
    assert a["rank_full"].tolist() != b["rank_full"].tolist()
    assert a["field"].tolist() != d["field_code"].map(A.FIELDS).tolist()
    key = R.COLUMNS[1:]
    assert a[key].sort_values(key).reset_index(drop=True).equals(b[key].sort_values(key).reset_index(drop=True))


def test_wrong_input_writes_nothing(run, tmp_path, capsys):
    _, results, _, outdir = run
    other = tmp_path / "other_summary.csv"
    invented_summary(seed=2).to_csv(other, index=False)
    assert M.main([str(other), str(outdir), "--results", str(results)]) == 1
    assert "nothing written" in capsys.readouterr().out
    assert not outdir.exists()


def test_refuses_a_git_repository_and_an_existing_file(run, tmp_path):
    summary, results, _, outdir = run
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    assert M.main([str(summary), str(repo / "sub" / "out"), "--results", str(results)]) == 2
    assert not (repo / "sub").exists()
    assert M.main([str(summary), str(outdir), "--results", str(results)]) == 0
    before = (outdir / M.FILE_NAME).read_bytes()
    assert M.main([str(summary), str(outdir), "--results", str(results)]) == 2
    assert (outdir / M.FILE_NAME).read_bytes() == before


def test_changed_file_is_reported(run, capsys):
    summary, results, _, outdir = run
    M.main([str(summary), str(outdir), "--results", str(results)])
    path = outdir / M.FILE_NAME
    t = pd.read_csv(path)
    t["rank_equal"] = t["rank_equal"].where(t.field != "Engineering", t["rank_full"])
    t.to_csv(path, index=False)
    assert R.main([str(path), "--results", str(results)]) == 1
    out = capsys.readouterr().out
    assert "DIFFERS" in out and "DO NOT match" in out
    t.drop(columns="h_kept_fractional").to_csv(path, index=False)
    with pytest.raises(SystemExit):
        R.main([str(path), "--results", str(results)])


# ----------------------------------------------------------------------
# level1_public_table.py
# ----------------------------------------------------------------------

def invented_list(n: int = 400) -> tuple[pd.DataFrame, pd.DataFrame]:
    rng = np.random.default_rng(3)
    ns = ["hm25 (ns)", "ncs (ns)", "ncsf (ns)", "ncsfl (ns)"]
    t = pd.DataFrame({c: rng.integers(1, 5000, n) for c in ns})
    t["sm-field"] = rng.choice(list(A.FIELDS.values()) + ["Chemistry"], n)
    t["c"], t["c (ns)"] = rng.uniform(2, 5, n), rng.uniform(2, 5, n)
    t["rank"], t["rank (ns)"] = rng.permutation(n) * 500 + 1, rng.permutation(n) * 500 + 1
    t["rank sm-subfield-1"], t["rank sm-subfield-1 (ns)"] = rng.integers(1, 90, n), rng.integers(1, 90, n)
    t["sm-subfield-1 count"], t["self%"] = 2000, rng.uniform(0, 40, n)
    t["h25"] = rng.integers(20, 90, n)
    t["hm25"] = t["h25"] * 0.5
    return t, pd.DataFrame({c: [9.0] for c in ns})


def test_level1_from_the_public_tables_alone(tmp_path, capsys):
    pytest.importorskip("openpyxl")
    t1, t3 = invented_list()
    with pd.ExcelWriter(tmp_path / "t1.xlsx") as w:
        t1.to_excel(w, sheet_name="Data", index=False)
    t3.to_excel(tmp_path / "t3.xlsx", index=False)
    released = {"level1": A.level1(t1, {c: float(t3[c].iloc[0]) for c in t3})}
    results = tmp_path / "results.json"
    results.write_text(json.dumps(released), encoding="utf-8")
    args = [str(tmp_path / "t1.xlsx"), str(tmp_path / "t3.xlsx"), "--results", str(results)]
    assert L1.main(args + ["--output", str(tmp_path / "out.json")]) == 0
    assert "Result: OK" in capsys.readouterr().out
    assert json.loads((tmp_path / "out.json").read_text(encoding="utf-8")).keys() == released["level1"].keys()

    released["level1"]["ENG"]["Q_credit"] += 0.001
    results.write_text(json.dumps(released), encoding="utf-8")
    assert L1.main(args) == 1
    assert "ENG.Q_credit" in capsys.readouterr().out
