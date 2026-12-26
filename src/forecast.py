import json
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from utils import env, load_env, ensure_dirs


BASE_DIR = Path(__file__).resolve().parents[1]
PROCESSED_DIR = BASE_DIR / "data" / "processed"


def _infer_cols(df: pd.DataFrame, line_col: Optional[str], date_col: Optional[str], value_col: Optional[str]) -> Tuple[str, str, str]:
    cols = [c.lower() for c in df.columns]
    if line_col and line_col in df.columns:
        line = line_col
    else:
        line = df.columns[cols.index("line_id")] if "line_id" in cols else df.columns[0]
    if date_col and date_col in df.columns:
        date = date_col
    else:
        date = df.columns[cols.index("date")] if "date" in cols else df.columns[1]
    if value_col and value_col in df.columns:
        val = value_col
    else:
        val = df.columns[cols.index("y")] if "y" in cols else df.columns[2]
    return line, date, val


def _parse_dates(df: pd.DataFrame, date_col: str) -> Tuple[pd.Series, int]:
    # Pass 1: strict parse with UTC
    d1 = pd.to_datetime(df[date_col], errors="coerce", utc=True)
    na_count = int(d1.isna().sum())
    if na_count == 0:
        return d1.dt.tz_localize(None), 0

    # Pass 2: retry NaT with dayfirst=True
    d2 = pd.to_datetime(df.loc[d1.isna(), date_col], errors="coerce", utc=True, dayfirst=True)
    d1.loc[d1.isna()] = d2
    return d1.dt.tz_localize(None), int(d1.isna().sum())


def _to_monthly(df: pd.DataFrame, line_col: str, date_col: str, y_col: str, agg_mode: str) -> Tuple[pd.DataFrame, Dict[str, int]]:
    df = df.copy()
    parsed, na_left = _parse_dates(df, date_col)
    df[date_col] = parsed
    before_dates = int(len(df))
    df = df.dropna(subset=[date_col])
    after_dates = int(len(df))
    df = df.replace([np.inf, -np.inf], np.nan)
    df[y_col] = pd.to_numeric(df[y_col], errors="coerce")
    before_y = int(len(df))
    df = df.dropna(subset=[y_col])
    after_y = int(len(df))
    df = df.sort_values([line_col, date_col])
    df["ds"] = df[date_col].dt.to_period("M").dt.to_timestamp()

    agg = "mean" if agg_mode == "mean" else "sum"
    out = df.groupby([line_col, "ds"], as_index=False)[y_col].agg(agg)
    out = out.rename(columns={line_col: "line_id", "ds": "date", y_col: "y"})
    stats = {
        "raw_rows": before_dates,
        "rows_after_valid_dates": after_dates,
        "rows_before_y": before_y,
        "rows_after_y": after_y,
        "na_dates_remaining": int(na_left),
    }
    return out, stats


def _top_n_lines(df: pd.DataFrame, n: Optional[int]) -> pd.DataFrame:
    if not n or n <= 0:
        return df
    counts = df.groupby("line_id").size().sort_values(ascending=False)
    top_ids = counts.head(n).index
    return df[df["line_id"].isin(top_ids)]


def _try_prophet() -> Optional[object]:
    try:
        from prophet import Prophet  # type: ignore

        return Prophet
    except Exception:
        return None


def _forecast_prophet(series: pd.DataFrame, horizon: int) -> pd.DataFrame:
    from prophet import Prophet  # type: ignore

    df = series.rename(columns={"date": "ds", "y": "y"}).copy()
    m = Prophet()
    m.fit(df)
    future = m.make_future_dataframe(periods=horizon, freq="MS")
    fc = m.predict(future)[["ds", "yhat", "yhat_lower", "yhat_upper"]]
    fc = fc.rename(columns={"ds": "date"})
    return fc.tail(horizon)


def _forecast_arima(series: pd.DataFrame, horizon: int) -> pd.DataFrame:
    from statsmodels.tsa.arima.model import ARIMA  # type: ignore

    y = series["y"].astype(float).values
    # Simple ARIMA(1,1,1) with fallback to (1,0,0)
    try:
        model = ARIMA(y, order=(1, 1, 1))
        fitted = model.fit()
    except Exception:
        model = ARIMA(y, order=(1, 0, 0))
        fitted = model.fit()

    forecast = fitted.forecast(steps=horizon)
    last_date = series["date"].iloc[-1]
    dates = pd.date_range(last_date + pd.offsets.MonthBegin(1), periods=horizon, freq="MS")
    return pd.DataFrame({"date": dates, "yhat": forecast})


def _risk_index(hist: pd.DataFrame, fc: pd.DataFrame) -> float:
    if hist.empty or fc.empty:
        return 0.0
    p90 = np.percentile(hist["y"].values, 90)
    if p90 == 0:
        return 0.0
    exceed = (fc["yhat"] > p90).mean()
    return float(np.clip(exceed * 100.0, 0, 100))


def main() -> None:
    load_env()
    ensure_dirs()

    ts_path = Path(env("TIMESERIES_PATH", str(PROCESSED_DIR / "line_timeseries.csv")))
    if not ts_path.exists():
        raise FileNotFoundError(f"Missing: {ts_path}")

    horizon = int(env("FORECAST_MONTHS", "12"))
    top_n = env("FORECAST_TOP_N", "").strip()
    top_n_val = int(top_n) if top_n else None
    min_months = int(env("MIN_MONTHS", "6"))
    agg_mode = env("AGG_MODE", "sum").strip().lower()
    agg_mode = "mean" if agg_mode == "mean" else "sum"
    batch_size = int(env("FORECAST_BATCH_SIZE", "0") or 0)
    batch_index = int(env("FORECAST_BATCH_INDEX", "0") or 0)

    df = pd.read_csv(ts_path, low_memory=False)
    line_col_env = env("LINE_COL", "").strip() or None
    date_col_env = env("DATE_COL", "").strip() or None
    value_col_env = env("VALUE_COL", "").strip() or None

    line_col, date_col, y_col = _infer_cols(df, line_col_env, date_col_env, value_col_env)
    monthly, clean_stats = _to_monthly(df, line_col, date_col, y_col, agg_mode)
    monthly_rows = int(len(monthly))
    monthly = _top_n_lines(monthly, top_n_val)

    ProphetClass = _try_prophet()
    use_prophet = ProphetClass is not None

    forecasts: List[pd.DataFrame] = []
    risks: List[Dict[str, float]] = []
    errors: List[str] = []
    skipped: List[str] = []

    months_per_line = monthly.groupby("line_id").size()
    min_months_val = int(months_per_line.min()) if not months_per_line.empty else 0
    max_months_val = int(months_per_line.max()) if not months_per_line.empty else 0
    eligible_lines = int((months_per_line >= min_months).sum())

    # Optional batching over eligible lines, ordered by total traffic (descending)
    if batch_size > 0:
        totals = monthly.groupby("line_id")["y"].sum().sort_values(ascending=False)
        eligible_ids = totals.index[totals.index.isin(months_per_line[months_per_line >= min_months].index)]
        start = batch_index * batch_size
        end = start + batch_size
        batch_ids = set(eligible_ids[start:end])
        monthly = monthly[monthly["line_id"].isin(batch_ids)]

    for line_id, grp in monthly.groupby("line_id"):
        grp = grp.sort_values("date")
        if len(grp) < min_months:
            if len(skipped) < 10:
                skipped.append(f"{line_id}: only {len(grp)} months (<{min_months})")
            continue
        try:
            if use_prophet:
                fc = _forecast_prophet(grp[["date", "y"]], horizon)
            else:
                fc = _forecast_arima(grp[["date", "y"]], horizon)
        except Exception as exc:
            errors.append(f"{line_id}: {exc}")
            continue

        fc["line_id"] = line_id
        forecasts.append(fc)
        risks.append({"line_id": line_id, "risk_0_100": _risk_index(grp, fc)})

    out_suffix = f"_b{batch_index}" if batch_size > 0 else ""
    forecasts_path = PROCESSED_DIR / f"forecasts{out_suffix}.csv"
    risk_path = PROCESSED_DIR / f"risk_index{out_suffix}.csv"
    report_md_path = PROCESSED_DIR / f"forecast_report{out_suffix}.md"
    report_json_path = PROCESSED_DIR / f"forecast_report{out_suffix}.json"

    if forecasts:
        fc_all = pd.concat(forecasts, ignore_index=True)
        fc_all.to_csv(forecasts_path, index=False)
        risk_df = pd.DataFrame(risks)
        risk_df.to_csv(risk_path, index=False)
    else:
        fc_all = pd.DataFrame(columns=["line_id", "date", "yhat", "yhat_lower", "yhat_upper"])
        fc_all.to_csv(forecasts_path, index=False)
        risk_df = pd.DataFrame(columns=["line_id", "risk_0_100"])
        risk_df.to_csv(risk_path, index=False)

    report = {
        "timestamp_utc": datetime.utcnow().isoformat() + "Z",
        "forecasted_lines": int(risk_df.shape[0]),
        "errors": errors[:20],
        "skipped": skipped,
        "raw_rows": int(clean_stats["raw_rows"]),
        "rows_after_valid_dates": int(clean_stats["rows_after_valid_dates"]),
        "rows_after_y": int(clean_stats["rows_after_y"]),
        "na_dates_remaining": int(clean_stats["na_dates_remaining"]),
        "monthly_rows": monthly_rows,
        "min_months_per_line": min_months_val,
        "max_months_per_line": max_months_val,
        "eligible_lines": eligible_lines,
        "model": "prophet" if use_prophet else "arima",
        "horizon_months": horizon,
        "top_n": top_n_val,
        "min_months": min_months,
        "agg_mode": agg_mode,
        "batch_size": batch_size,
        "batch_index": batch_index,
        "timeseries_path": str(ts_path),
        "date_col": date_col,
        "line_col": line_col,
        "value_col": y_col,
    }
    report_md_path.write_text(
        "# Forecast Report\n\n"
        f"- Timestamp (UTC): {report['timestamp_utc']}\n"
        f"- Model: {report['model']}\n"
        f"- Horizon (months): {report['horizon_months']}\n"
        f"- Lines forecasted: {report['forecasted_lines']}\n"
        f"- Top N: {report['top_n']}\n"
        f"- Min months: {report['min_months']}\n"
        f"- Agg mode: {report['agg_mode']}\n"
        f"- Batch size/index: {report['batch_size']}/{report['batch_index']}\n"
        f"- Raw rows: {report['raw_rows']}\n"
        f"- Rows after valid dates: {report['rows_after_valid_dates']}\n"
        f"- Rows after y numeric: {report['rows_after_y']}\n"
        f"- NaT remaining after parse: {report['na_dates_remaining']}\n"
        f"- Monthly rows: {report['monthly_rows']}\n"
        f"- Min/Max months per line: {report['min_months_per_line']}/{report['max_months_per_line']}\n"
        f"- Eligible lines: {report['eligible_lines']}\n\n"
        "## Errors (first 20)\n"
        + ("\n".join([f"- {e}" for e in report["errors"]]) if report["errors"] else "- None")
        + "\n\n"
        "## Skipped (first 10)\n"
        + ("\n".join([f"- {s}" for s in report["skipped"]]) if report["skipped"] else "- None")
        + "\n",
        encoding="utf-8",
    )

    report_json_path.write_text(
        json.dumps(report, indent=2),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
