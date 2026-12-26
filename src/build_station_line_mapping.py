from pathlib import Path
from typing import Optional

import pandas as pd

from station_line_utils import (
    INTERMEDIATE_DIR,
    ensure_intermediate_dir,
    extract_station_id,
    latest_navitia_dir,
)
from utils import PROCESSED_DIR, load_env


def _load_stop_areas(navitia_dir: Path) -> pd.DataFrame:
    stop_areas_path = navitia_dir / "stop_areas.csv"
    if not stop_areas_path.exists():
        raise FileNotFoundError(f"Missing Navitia stop_areas.csv: {stop_areas_path}")

    stop_areas = pd.read_csv(stop_areas_path, dtype=str).fillna("")
    required = {"id", "name", "codes"}
    missing = required - set(stop_areas.columns)
    if missing:
        raise RuntimeError(f"stop_areas.csv missing columns: {', '.join(sorted(missing))}")

    stop_areas = stop_areas.rename(columns={"id": "stop_area_id", "name": "station_name"})
    stop_areas["station_id"] = stop_areas.apply(
        lambda row: extract_station_id(row.get("stop_area_id", ""), row.get("codes", "")),
        axis=1,
    )
    stop_areas["station_id"] = stop_areas["station_id"].fillna("").astype(str).str.strip()
    stop_areas = stop_areas[stop_areas["station_id"] != ""].copy()
    stop_areas = stop_areas[["station_id", "stop_area_id", "station_name"]].drop_duplicates()
    return stop_areas


def _load_station_line_pairs(stop_areas: pd.DataFrame) -> pd.DataFrame:
    official_path = PROCESSED_DIR / "idfm_stop_line_mapping.csv"
    stop_area_lines_path = PROCESSED_DIR / "stop_area_lines.csv"

    if official_path.exists():
        official = pd.read_csv(official_path, dtype=str).fillna("")
        required = {"code_type", "code_value", "stop_area_id", "navitia_line_id", "navitia_line_name"}
        if required.issubset(official.columns):
            official = official[
                (official["code_type"].astype(str) == "ID_REFA_LDA")
                & (official["navitia_line_id"].astype(str).str.strip() != "")
            ].copy()
            if not official.empty:
                official = official.rename(
                    columns={
                        "code_value": "station_id",
                        "navitia_line_id": "line_id",
                        "navitia_line_name": "line_name",
                    }
                )
                merged = official.merge(
                    stop_areas[["stop_area_id", "station_name"]],
                    on="stop_area_id",
                    how="left",
                )
                merged["station_name"] = merged["station_name"].fillna("")
                return merged[["station_id", "station_name", "line_id", "line_name"]].drop_duplicates()

    if not stop_area_lines_path.exists():
        raise FileNotFoundError(
            "Missing stop_area_lines.csv. Run build_stop_area_line_mapping.py first."
        )

    stop_area_lines = pd.read_csv(stop_area_lines_path, dtype=str).fillna("")
    required = {"stop_area_id", "navitia_line_id", "navitia_line_name"}
    missing = required - set(stop_area_lines.columns)
    if missing:
        raise RuntimeError(f"stop_area_lines.csv missing columns: {', '.join(sorted(missing))}")

    stop_area_lines = stop_area_lines.rename(
        columns={"navitia_line_id": "line_id", "navitia_line_name": "line_name"}
    )
    stop_area_lines = stop_area_lines[stop_area_lines["line_id"].astype(str).str.strip() != ""].copy()
    merged = stop_areas.merge(stop_area_lines, on="stop_area_id", how="inner")
    return merged[["station_id", "station_name", "line_id", "line_name"]].drop_duplicates()


def build_station_line_mapping() -> pd.DataFrame:
    load_env()
    ensure_intermediate_dir()

    navitia_dir = latest_navitia_dir()
    if not navitia_dir:
        raise RuntimeError("No Navitia dump found in data/raw")

    stop_areas = _load_stop_areas(navitia_dir)
    mapping = _load_station_line_pairs(stop_areas)
    mapping = mapping[mapping["station_id"].astype(str).str.strip() != ""].copy()
    mapping = mapping[mapping["line_id"].astype(str).str.strip() != ""].copy()
    mapping = mapping.sort_values(["station_id", "line_id"]).drop_duplicates().reset_index(drop=True)

    output_path = INTERMEDIATE_DIR / "station_line_mapping.csv"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    mapping.to_csv(output_path, index=False)

    print(
        "[Station->Line] "
        f"stations={mapping['station_id'].nunique()} "
        f"lines={mapping['line_id'].nunique()} "
        f"pairs={len(mapping)}"
    )
    print(f"[Station->Line] Wrote: {output_path}")
    return mapping


def main() -> None:
    try:
        build_station_line_mapping()
    except Exception as exc:
        print(f"[Station->Line] Error: {exc}")
        raise


if __name__ == "__main__":
    main()
