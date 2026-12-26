import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional, Tuple

import pandas as pd

from utils import PROCESSED_DIR, RAW_DIR


def _latest_navitia_dir(raw_dir: Path) -> Optional[Path]:
    candidates = sorted(p for p in raw_dir.glob("navitia_*") if p.is_dir())
    return candidates[-1] if candidates else None


def _pick_col(cols, preferred, fallback_idx=0) -> Optional[str]:
    for name in preferred:
        if name in cols:
            return name
    if cols:
        return cols[min(fallback_idx, len(cols) - 1)]
    return None


def _infer_line_col(cols) -> Optional[str]:
    for c in cols:
        if c.lower() in ("line_id", "line", "lineid", "line_code", "line_name"):
            return c
    return cols[0] if cols else None


def _load_navitia_lines(lines_path: Path) -> pd.DataFrame:
    df = pd.read_csv(lines_path, low_memory=False, dtype=str)
    cols = list(df.columns)
    id_col = _pick_col(cols, ["id"])
    name_col = _pick_col(cols, ["name", "label", "short_name", "shortName"], fallback_idx=1)
    code_col = _pick_col(cols, ["code", "short_code", "shortCode"], fallback_idx=2)
    if id_col is None:
        raise ValueError("Navitia lines.csv: missing id column")
    nav = pd.DataFrame(
        {
            "navitia_id": df[id_col].fillna("").astype(str),
            "navitia_name": df[name_col].fillna("").astype(str) if name_col else "",
            "navitia_code": df[code_col].fillna("").astype(str) if code_col else "",
        }
    )
    nav = nav[nav["navitia_id"] != ""]
    return nav


def _load_hist_counts(ts_path: Path) -> Tuple[pd.DataFrame, str]:
    if not ts_path.exists():
        raise FileNotFoundError(f"Missing: {ts_path}")

    cols = list(pd.read_csv(ts_path, nrows=0).columns)
    line_col = _infer_line_col(cols)
    if not line_col:
        raise ValueError("line_timeseries.csv: cannot infer line_id column")

    counts: Counter = Counter()
    for chunk in pd.read_csv(ts_path, usecols=[line_col], chunksize=2_000_000, low_memory=False):
        vc = chunk[line_col].dropna().astype(str).value_counts()
        counts.update({k: int(v) for k, v in vc.items()})

    hist = pd.DataFrame({"line_id": list(counts.keys()), "nb_points": list(counts.values())})
    return hist, line_col


def _map_to_navitia(hist: pd.DataFrame) -> Tuple[pd.DataFrame, str]:
    mapping_path = PROCESSED_DIR / "line_id_mapping.csv"
    if not mapping_path.exists():
        return hist.rename(columns={"line_id": "navitia_id"}), "direct_line_id"

    mapping = pd.read_csv(mapping_path, dtype=str)
    if "line_id" not in mapping.columns or "navitia_line_id" not in mapping.columns:
        return hist.rename(columns={"line_id": "navitia_id"}), "direct_line_id"

    mapping = mapping[["line_id", "navitia_line_id"]].dropna()
    merged = hist.merge(mapping, on="line_id", how="left")
    merged = merged[merged["navitia_line_id"].notna() & (merged["navitia_line_id"] != "")]

    if merged.empty:
        return hist.rename(columns={"line_id": "navitia_id"}), "direct_line_id"

    nav_hist = (
        merged.groupby("navitia_line_id", as_index=False)["nb_points"]
        .sum()
        .rename(columns={"navitia_line_id": "navitia_id"})
    )
    return nav_hist, "line_id_mapping.csv"


def _build_report(df: pd.DataFrame, mapping_source: str) -> str:
    total = int(df.shape[0])
    with_hist = int(df["has_history"].sum())
    without_hist = total - with_hist
    pct = (with_hist / total * 100.0) if total else 0.0

    top20 = df.sort_values("nb_points", ascending=False).head(20)
    lines = [
        "# Navitia ↔ IDFM Coverage Report",
        "",
        f"- Timestamp (UTC): {datetime.now(timezone.utc).isoformat()}",
        f"- Mapping source: {mapping_source}",
        f"- Total Navitia lines: {total}",
        f"- With history: {with_hist}",
        f"- Without history: {without_hist}",
        f"- Coverage: {pct:.2f}%",
        "",
        "## Top 20 lines by history points",
    ]
    if top20.empty or top20["nb_points"].max() == 0:
        lines.append("- None")
    else:
        for _, row in top20.iterrows():
            name = row.get("navitia_name", "")
            label = f"{row['navitia_id']}"
            if name:
                label = f"{label} — {name}"
            lines.append(f"- {label}: {int(row['nb_points'])}")

    return "\n".join(lines) + "\n"


def main() -> int:
    nav_dir = _latest_navitia_dir(RAW_DIR)
    if not nav_dir:
        print("Navitia directory not found under data/raw (navitia_*).")
        return 1

    lines_path = nav_dir / "lines.csv"
    if not lines_path.exists():
        print(f"Missing: {lines_path}")
        return 1

    try:
        nav_lines = _load_navitia_lines(lines_path)
    except Exception as exc:
        print(f"Failed to read {lines_path}: {exc}")
        return 1

    try:
        hist_counts, _ = _load_hist_counts(PROCESSED_DIR / "line_timeseries.csv")
    except Exception as exc:
        print(f"Failed to read line_timeseries.csv: {exc}")
        return 1

    hist_nav, mapping_source = _map_to_navitia(hist_counts)

    merged = nav_lines.merge(hist_nav, on="navitia_id", how="left")
    merged["nb_points"] = merged["nb_points"].fillna(0).astype(int)
    merged["has_history"] = merged["nb_points"] > 0
    merged["source"] = merged["has_history"].map(
        lambda v: "IDFM_timeseries" if v else "no_history"
    )

    out_csv = PROCESSED_DIR / "navitia_idfm_mapping_view.csv"
    out_md = PROCESSED_DIR / "navitia_idfm_coverage_report.md"
    merged[
        ["navitia_id", "navitia_code", "navitia_name", "has_history", "nb_points"]
    ].to_csv(out_csv, index=False)

    out_md.write_text(_build_report(merged, mapping_source), encoding="utf-8")

    print(f"Wrote: {out_csv}")
    print(f"Wrote: {out_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
