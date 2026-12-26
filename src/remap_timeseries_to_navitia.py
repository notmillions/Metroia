from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Tuple

import pandas as pd

from utils import PROCESSED_DIR


def _load_mapping(mapping_path: Path) -> Dict[str, str]:
    if not mapping_path.exists():
        raise FileNotFoundError(f"Missing mapping: {mapping_path}")
    mapping = pd.read_csv(mapping_path, dtype=str)
    if "line_id" not in mapping.columns or "navitia_line_id" not in mapping.columns:
        raise ValueError("Mapping file missing required columns: line_id, navitia_line_id")
    mapping = mapping[["line_id", "navitia_line_id"]].dropna()
    mapping = mapping[mapping["navitia_line_id"] != ""]
    return dict(zip(mapping["line_id"].astype(str), mapping["navitia_line_id"].astype(str)))


def _build_features(ts: pd.DataFrame) -> pd.DataFrame:
    if ts.empty:
        return pd.DataFrame(
            columns=["line_id", "nb_stop_areas", "nb_stop_points", "mean", "volatility", "growth_rate"]
        )
    ts_group = ts.groupby("line_id")
    stats = pd.DataFrame({
        "line_id": ts_group.size().index,
        "mean": ts_group["y"].mean().values,
        "volatility": ts_group["y"].std(ddof=0).fillna(0).values,
    })
    last_first = ts_group["y"].agg(["first", "last"]).reset_index()
    last_first["growth_rate"] = (last_first["last"] - last_first["first"]) / last_first["first"].replace(0, pd.NA)
    stats = stats.merge(last_first[["line_id", "growth_rate"]], on="line_id", how="left")
    stats["nb_stop_areas"] = 0
    stats["nb_stop_points"] = 0
    return stats[["line_id", "nb_stop_areas", "nb_stop_points", "mean", "volatility", "growth_rate"]]


def main() -> int:
    ts_path = PROCESSED_DIR / "line_timeseries.csv"
    mapping_path = PROCESSED_DIR / "line_id_mapping.csv"
    out_ts = PROCESSED_DIR / "line_timeseries_navitia.csv"
    out_feat = PROCESSED_DIR / "line_features_navitia.csv"
    report_path = PROCESSED_DIR / "navitia_timeseries_report.md"

    if not ts_path.exists():
        print(f"Missing: {ts_path}")
        return 1

    try:
        mapping = _load_mapping(mapping_path)
    except Exception as exc:
        print(f"Mapping error: {exc}")
        return 1

    agg: Dict[Tuple[str, str], float] = defaultdict(float)
    rows_total = 0
    rows_mapped = 0
    rows_skipped = 0

    for chunk in pd.read_csv(ts_path, chunksize=2_000_000, low_memory=False):
        if not {"line_id", "date", "y"}.issubset(chunk.columns):
            print("line_timeseries.csv missing required columns: line_id, date, y")
            return 1
        rows_total += len(chunk)
        chunk["line_id"] = chunk["line_id"].astype(str)
        chunk["navitia_line_id"] = chunk["line_id"].map(mapping)
        mapped = chunk.dropna(subset=["navitia_line_id"]).copy()
        rows_mapped += len(mapped)
        rows_skipped += len(chunk) - len(mapped)

        mapped["y"] = pd.to_numeric(mapped["y"], errors="coerce").fillna(0)
        grouped = mapped.groupby(["navitia_line_id", "date"], as_index=False)["y"].sum()
        for row in grouped.itertuples(index=False):
            agg[(row.navitia_line_id, row.date)] += float(row.y)

    if not agg:
        print("No rows mapped. Check line_id_mapping.csv vs line_timeseries.csv.")
        return 1

    ts_nav = pd.DataFrame(
        [(k[0], k[1], v) for k, v in agg.items()],
        columns=["line_id", "date", "y"],
    )
    ts_nav["source"] = "navitia_mapped"
    ts_nav.to_csv(out_ts, index=False)

    features = _build_features(ts_nav)
    features.to_csv(out_feat, index=False)

    report = [
        "# Navitia Timeseries Remap Report",
        "",
        f"- Timestamp (UTC): {datetime.now(timezone.utc).isoformat()}",
        f"- Input: {ts_path.as_posix()}",
        f"- Mapping: {mapping_path.as_posix()}",
        f"- Output timeseries: {out_ts.as_posix()}",
        f"- Output features: {out_feat.as_posix()}",
        "",
        f"- Rows total: {rows_total}",
        f"- Rows mapped: {rows_mapped}",
        f"- Rows skipped (no mapping): {rows_skipped}",
        f"- Unique navitia lines: {ts_nav['line_id'].nunique()}",
    ]
    report_path.write_text("\n".join(report) + "\n", encoding="utf-8")
    print(f"Wrote: {out_ts}")
    print(f"Wrote: {out_feat}")
    print(f"Wrote: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
