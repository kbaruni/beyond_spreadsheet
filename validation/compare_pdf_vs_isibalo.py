#!/usr/bin/env python3
# =========================================================
# compare_pdf_vs_isibalo.py
# Level 3 check: published QLFS figures (as extracted by the pipeline)
# against weighted estimates from the QLFS unit-record microdata.
# =========================================================
# Reproduces Table 2 of the paper (QLFS Q1 2025, labour market status,
# South Africa, men, women and total: 16 comparisons).
#
# The PDF publishes values in thousands. If a published figure is the
# microdata estimate rounded to the nearest thousand, the two can differ by
# at most 500 persons. The script reports every comparison and whether it is
# within that bound.
#
# Inputs (relative to the repository root):
#   data/sample_output/all_tables_Q1_2025.csv
#       pipeline output for Q1 2025 (pipeline/outputs/per_quarter/ after a run)
#   microdata/sample_output/qlfs_indicators_2025Q1.csv
#       survey-weight sums from the iSIbalo microdata (microdata/run_engine.py)
#
# Usage (from the repository root):
#   python validation/compare_pdf_vs_isibalo.py
# =========================================================
import sys
from pathlib import Path
import pandas as pd

PDF_OUTPUT_CSV = Path("data/sample_output/all_tables_Q1_2025.csv")
ISIBALO_CSV = Path("microdata/sample_output/qlfs_indicators_2025Q1.csv")
YEAR, QUARTER = 2025, 1
BOUND = 500          # persons: rounding to the nearest thousand

# iSIbalo labour market status codes (indicator_type 1); measure codes 1=Men, 2=Women
CODES = {"Employed": [1], "Unemployed": [2], "Discouraged work-seekers": [3],
         "Other not economically active": [4],
         "Labour force": [1, 2],                       # employed + unemployed
         "Not economically active": [3, 4]}            # PDF total includes discouraged
SEXES = {"Men": 1, "Women": 2}

ROWS = [(ind, g) for ind in ["Employed", "Unemployed", "Labour force",
                             "Not economically active", "Discouraged work-seekers"]
        for g in ["Men", "Women", "Total"]] + [("Other not economically active", "Total")]


def published(df, indicator, group):
    """Published value in thousands from PDF Table 2 (South Africa)."""
    name = "Other (not economically active)" if indicator.startswith("Other") else indicator
    sub = df[(df.table_key == "table2") & (df.region == "South Africa") &
             (df.year == YEAR) & (df.quarter == QUARTER) & (df.indicator == name)]
    if group == "Total":
        return sub[sub.measure.isin(["Men", "Women"])].value.sum()
    return sub[sub.measure == group].value.sum()


def estimate(mi, indicator, group):
    """Weighted microdata estimate (persons)."""
    sub = mi[(mi.year == YEAR) & (mi.quarter == QUARTER) &
             (mi.indicator_type == 1) & (mi.measure_type_id == 1) &
             (mi.indicator_code.isin(CODES[indicator]))]
    if group != "Total":
        sub = sub[sub.measure_code == SEXES[group]]
    return int(sub.value.sum())


def main():
    pdf = pd.read_csv(PDF_OUTPUT_CSV)
    mi = pd.read_csv(ISIBALO_CSV)
    print(f"QLFS Q{QUARTER} {YEAR}: published values vs iSIbalo microdata estimates")
    print(f"{'Indicator':32} {'Group':6} {'Published':>10} {'Microdata':>12} {'Diff':>6}  Within {BOUND}")
    worst, ok = 0, True
    for ind, grp in ROWS:
        p = published(pdf, ind, grp)
        e = estimate(mi, ind, grp)
        diff = abs(p * 1000 - e)
        within = diff <= BOUND
        ok &= within
        worst = max(worst, diff)
        print(f"{ind:32} {grp:6} {p:>10,.0f} {e:>12,} {diff:>6,.0f}  {'yes' if within else 'NO'}")
    print(f"\n{len(ROWS)} comparisons; largest difference {worst:,.0f} persons; "
          f"{'all' if ok else 'NOT all'} within the rounding bound.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
