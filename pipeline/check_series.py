#!/usr/bin/env python3
"""
Run extraction + cleaning for one series and print the cleaning report.
Use this first when adding a new PDF series.

    python check_series.py series.qfs path/to/P0044June2025.pdf [--no-profile] [--out DIR]
"""
import argparse, importlib, logging, warnings
from pathlib import Path

from src.extractor import extract_table
from src.cleaner import clean_table, format_report

warnings.filterwarnings("ignore")
logging.basicConfig(level=logging.WARNING, format="%(message)s")

ap = argparse.ArgumentParser()
ap.add_argument("series"); ap.add_argument("pdf")
ap.add_argument("--no-profile", action="store_true", help="use cleaner defaults only")
ap.add_argument("--out", default=None, help="folder for cleaned CSVs")
a = ap.parse_args()

mod = importlib.import_module(a.series)
profile = {} if a.no_profile else getattr(mod, "PROFILE", {})
out = Path(a.out) if a.out else None
if out: out.mkdir(parents=True, exist_ok=True)

print(f"series={a.series}  profile={profile or 'defaults only'}\n")
ok = 0
for key, pages in mod.TABLES.items():
    raw = extract_table(a.pdf, key, {"pages": pages})
    clean, cur, q, y = clean_table(raw, profile=profile)
    status = "OK " if not clean.empty else "-- "
    ok += not clean.empty
    print(f"{status}{key}  (pages {pages})  current={cur or 'n/a'}")
    if not clean.empty:
        print("    " + format_report(clean.attrs['report']).replace("\n", "\n    "))
        if out: clean.to_csv(out / f"{key}_clean.csv", index=False, encoding="utf-8-sig")
    print()
print(f"{ok}/{len(mod.TABLES)} tables cleaned")
