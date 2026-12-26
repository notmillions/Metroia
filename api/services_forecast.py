"""Service layer — loads processed data and serves forecast queries."""
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd

PROCESSED_DIR = Path(__file__).resolve().parents[1] / "data" / "processed"

_cache: Dict[str, pd.DataFrame] = {}


def _load(name: str) -> pd.DataFrame:
    if name not in _cache:
        path = PROCESSED_DIR / name
        if not path.exists():
            raise FileNotFoundError(f"Missing: {path}")
        _cache[name] = pd.read_csv(path)
    return _cache[name]


def reload() -> None:
    """Clear cache to force reload on next access."""
    _cache.clear()


def list_lines() -> List[Dict]:
    """Return list of available lines with metadata."""
    feat = _load("line_features.csv")
    scores = _load("automation_scores.csv")
    merged = feat.merge(scores, on="line_id", how="left")

    lines = []
    for _, row in merged.iterrows():
        lines.append({
            "line_id": row["line_id"],
            "name": row.get("navitia_name", ""),
            "mean_validations": round(float(row.get("mean", 0)), 2),
            "volatility": round(float(row.get("volatility", 0)), 2),
            "growth_rate": round(float(row.get("growth_rate", 0)), 4),
            "automation_score": round(float(row.get("automation_score_0_100", 0)), 2),
        })
    return sorted(lines, key=lambda x: x["line_id"])


def get_forecast(line_id: str, date: Optional[str] = None) -> Dict:
    """Return forecast for a line, optionally filtered by date."""
    fc = _load("forecasts.csv")
    ts = _load("line_timeseries.csv")
    risk = _load("risk_index.csv")

    fc_line = fc[fc["line_id"] == line_id]
    if fc_line.empty:
        return {"error": f"No forecast found for line_id={line_id}"}

    ts_line = ts[ts["line_id"] == line_id].sort_values("date")
    risk_row = risk[risk["line_id"] == line_id]
    risk_val = float(risk_row["risk_0_100"].iloc[0]) if not risk_row.empty else None

    line_name = ""
    if "line_name" in ts_line.columns and not ts_line.empty:
        line_name = str(ts_line["line_name"].iloc[0])

    if date:
        fc_line = fc_line[fc_line["date"] == date]
        if fc_line.empty:
            return {"error": f"No forecast for date={date}"}

    forecast_rows = []
    for _, row in fc_line.iterrows():
        entry = {"date": row["date"], "yhat": round(float(row["yhat"]), 2)}
        if "yhat_lower" in row and pd.notna(row["yhat_lower"]):
            entry["yhat_lower"] = round(float(row["yhat_lower"]), 2)
        if "yhat_upper" in row and pd.notna(row["yhat_upper"]):
            entry["yhat_upper"] = round(float(row["yhat_upper"]), 2)
        forecast_rows.append(entry)

    return {
        "line_id": line_id,
        "name": line_name,
        "risk_index": round(risk_val, 2) if risk_val is not None else None,
        "history_points": len(ts_line),
        "history_start": str(ts_line["date"].min()) if not ts_line.empty else None,
        "history_end": str(ts_line["date"].max()) if not ts_line.empty else None,
        "forecast": forecast_rows,
    }
