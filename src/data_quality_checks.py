"""
Vérification qualité des données du pipeline Metro IA.

Usage:
    python src/data_quality_checks.py
"""
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
PROCESSED_DIR = ROOT / "data" / "processed"
INTERMEDIATE_DIR = ROOT / "data" / "intermediate"


def check() -> int:
    errors = 0

    print("=" * 60)
    print("  Data Quality Checks")
    print("=" * 60)

    # --- line_timeseries.csv ---
    ts_path = PROCESSED_DIR / "line_timeseries.csv"
    if not ts_path.exists():
        print("\n  FAIL: line_timeseries.csv missing")
        return 1

    ts = pd.read_csv(ts_path)
    n_lines = ts["line_id"].nunique()
    n_obs = len(ts)
    n_stations = 0
    date_min = ts["date"].min()
    date_max = ts["date"].max()

    print(f"\n  Lignes:        {n_lines}")
    print(f"  Observations:  {n_obs:,}")
    print(f"  Période:       {date_min} → {date_max}")

    # Nulls
    nulls = ts.isnull().sum()
    total_nulls = int(nulls.sum())
    if total_nulls > 0:
        print(f"\n  WARN: {total_nulls} valeurs nulles dans line_timeseries.csv")
        for col, cnt in nulls[nulls > 0].items():
            print(f"    {col}: {cnt}")
        errors += 1
    else:
        print(f"  Nulls:         0")

    # Negative values
    neg = (ts["y"] < 0).sum()
    if neg > 0:
        print(f"  WARN: {neg} validations négatives")
        errors += 1

    # Date coherence
    ts["date_parsed"] = pd.to_datetime(ts["date"], errors="coerce")
    bad_dates = ts["date_parsed"].isna().sum()
    if bad_dates > 0:
        print(f"  WARN: {bad_dates} dates invalides")
        errors += 1

    # --- station_validations.csv ---
    sv_path = INTERMEDIATE_DIR / "station_validations.csv"
    if sv_path.exists():
        sv = pd.read_csv(sv_path)
        n_stations = sv["station_id"].nunique() if "station_id" in sv.columns else 0
        print(f"  Stations:      {n_stations}")
    else:
        print("  Stations:      (station_validations.csv absent)")

    # --- stations without mapping ---
    unmap_path = INTERMEDIATE_DIR / "stations_without_line_mapping.csv"
    if unmap_path.exists():
        unmap = pd.read_csv(unmap_path)
        n_unmap = len(unmap)
        if n_unmap > 0:
            print(f"\n  INFO: {n_unmap} stations sans mapping ligne")
    else:
        print("  Stations sans mapping: (fichier absent)")

    # --- lines without validations ---
    no_val_path = INTERMEDIATE_DIR / "lines_without_validations.csv"
    if no_val_path.exists():
        no_val = pd.read_csv(no_val_path)
        n_no_val = len(no_val)
        if n_no_val > 0:
            print(f"  WARN: {n_no_val} lignes sans validation")
            errors += 1
        else:
            print(f"  Lignes sans validation: 0")

    # --- scores ---
    scores_path = PROCESSED_DIR / "automation_scores.csv"
    if scores_path.exists():
        sc = pd.read_csv(scores_path)
        sc_ids = set(sc["line_id"].unique())
        ts_ids = set(ts["line_id"].unique())
        missing = ts_ids - sc_ids
        if missing:
            print(f"\n  WARN: {len(missing)} lignes sans score")
            errors += 1
        else:
            print(f"  Scores:        {len(sc_ids)}/{len(ts_ids)} lignes OK")
    else:
        print("  Scores:        (fichier absent)")

    # --- forecasts ---
    fc_path = PROCESSED_DIR / "forecasts.csv"
    if fc_path.exists():
        fc = pd.read_csv(fc_path)
        fc_ids = set(fc["line_id"].unique())
        ts_ids = set(ts["line_id"].unique())
        missing = ts_ids - fc_ids
        if missing:
            print(f"  WARN: {len(missing)} lignes sans forecast")
            errors += 1
        else:
            print(f"  Forecasts:     {len(fc_ids)}/{len(ts_ids)} lignes OK")
    else:
        print("  Forecasts:     (fichier absent)")

    # --- summary ---
    print(f"\n{'='*60}")
    if errors == 0:
        print("  Qualité OK — aucun problème détecté")
    else:
        print(f"  {errors} problème(s) détecté(s)")
    print(f"{'='*60}")

    return errors


if __name__ == "__main__":
    sys.exit(check())
