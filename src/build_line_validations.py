from pathlib import Path

import pandas as pd

from station_line_utils import INTERMEDIATE_DIR, ensure_intermediate_dir
from utils import PROCESSED_DIR, load_env


def build_line_validations() -> pd.DataFrame:
    load_env()
    ensure_intermediate_dir()

    station_validations_path = INTERMEDIATE_DIR / "station_validations.csv"
    station_line_mapping_path = INTERMEDIATE_DIR / "station_line_mapping.csv"

    if not station_validations_path.exists():
        raise FileNotFoundError(f"Missing: {station_validations_path}")
    if not station_line_mapping_path.exists():
        raise FileNotFoundError(f"Missing: {station_line_mapping_path}")

    station_validations = pd.read_csv(station_validations_path, dtype={"station_id": str}).fillna("")
    station_line_mapping = pd.read_csv(station_line_mapping_path, dtype={"station_id": str}).fillna("")

    station_validations["validations"] = pd.to_numeric(
        station_validations["validations"], errors="coerce"
    ).fillna(0)

    station_validations["station_id"] = station_validations["station_id"].astype(str).str.strip()
    station_line_mapping["station_id"] = station_line_mapping["station_id"].astype(str).str.strip()
    station_line_mapping["line_id"] = station_line_mapping["line_id"].astype(str).str.strip()

    valid_mapping = station_line_mapping[station_line_mapping["line_id"] != ""].copy()
    merged = station_validations.merge(valid_mapping, on="station_id", how="left")

    stations_without_mapping = station_validations[
        ~station_validations["station_id"].isin(valid_mapping["station_id"])
    ].copy()
    lines_without_validations = valid_mapping[
        ~valid_mapping["line_id"].isin(merged["line_id"].dropna().astype(str))
    ][["line_id", "line_name"]].drop_duplicates()

    output_unmapped = INTERMEDIATE_DIR / "stations_without_line_mapping.csv"
    output_lines_wo_val = INTERMEDIATE_DIR / "lines_without_validations.csv"
    stations_without_mapping.to_csv(output_unmapped, index=False)
    lines_without_validations.to_csv(output_lines_wo_val, index=False)

    matched = merged[merged["line_id"].notna() & (merged["line_id"].astype(str).str.strip() != "")].copy()
    matched["line_name"] = matched["line_name"].fillna("")

    line_timeseries = (
        matched.groupby(["date", "line_id", "line_name"], as_index=False)["validations"]
        .sum()
        .sort_values(["date", "line_id"])
        .reset_index(drop=True)
    )

    output_path = PROCESSED_DIR / "line_timeseries.csv"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    line_timeseries.to_csv(output_path, index=False)

    station_total = float(station_validations["validations"].sum()) if not station_validations.empty else 0.0
    duplicated_total = float(line_timeseries["validations"].sum()) if not line_timeseries.empty else 0.0
    duplication_ratio = (duplicated_total / station_total) if station_total else 0.0

    print(
        "[Line Validations] "
        f"stations={station_validations['station_id'].nunique() if not station_validations.empty else 0} "
        f"lines={line_timeseries['line_id'].nunique() if not line_timeseries.empty else 0} "
        f"station_total={station_total:.0f} "
        f"line_total={duplicated_total:.0f} "
        f"duplication_ratio={duplication_ratio:.2f}"
    )
    print(
        "[Line Validations] "
        f"stations_without_mapping={stations_without_mapping['station_id'].nunique() if not stations_without_mapping.empty else 0} "
        f"lines_without_validations={len(lines_without_validations)}"
    )
    print(f"[Line Validations] Wrote: {output_path}")
    return line_timeseries


def main() -> None:
    try:
        build_line_validations()
    except Exception as exc:
        print(f"[Line Validations] Error: {exc}")
        raise


if __name__ == "__main__":
    main()
