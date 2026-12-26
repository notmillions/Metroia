"""
Metro IA — Dashboard Streamlit.

Usage:
    streamlit run dashboard/app.py
"""
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
PROCESSED_DIR = ROOT / "data" / "processed"

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
st.set_page_config(page_title="Metro IA Dashboard", layout="wide")
st.title("Metro IA — Dashboard")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
@st.cache_data(ttl=300)
def load_csv(name: str) -> pd.DataFrame:
    path = PROCESSED_DIR / name
    if not path.exists():
        return pd.DataFrame()
    return pd.read_csv(path)


def format_number(n: float) -> str:
    if abs(n) >= 1_000_000:
        return f"{n/1_000_000:.1f}M"
    if abs(n) >= 1_000:
        return f"{n/1_000:.0f}k"
    return f"{n:.0f}"


# ---------------------------------------------------------------------------
# Load data
# ---------------------------------------------------------------------------
ts = load_csv("line_timeseries.csv")
forecasts = load_csv("forecasts.csv")
scores = load_csv("automation_scores.csv")
risk = load_csv("risk_index.csv")
features = load_csv("line_features.csv")

if ts.empty:
    st.error("Aucune donnée. Exécutez le pipeline d'abord : `python run_pipeline.py`")
    st.stop()

# ---------------------------------------------------------------------------
# Sidebar — line selector
# ---------------------------------------------------------------------------
lines_df = ts[["line_id", "line_name"]].drop_duplicates().sort_values("line_id")
line_options = {f"{row['line_name']} ({row['line_id']})": row["line_id"] for _, row in lines_df.iterrows()}

selected_label = st.sidebar.selectbox("Ligne", list(line_options.keys()))
selected_id = line_options[selected_label]

# ---------------------------------------------------------------------------
# KPIs
# ---------------------------------------------------------------------------
st.sidebar.markdown("---")
st.sidebar.markdown("### Données globales")
st.sidebar.markdown(f"- **{ts['line_id'].nunique()}** lignes")
st.sidebar.markdown(f"- **{format_number(len(ts))}** observations")
st.sidebar.markdown(f"- **{ts['date'].min()}** → **{ts['date'].max()}**")

# ---------------------------------------------------------------------------
# Line info
# ---------------------------------------------------------------------------
line_ts = ts[ts["line_id"] == selected_id].copy()
line_ts["date"] = pd.to_datetime(line_ts["date"])
line_ts = line_ts.sort_values("date")

line_fc = forecasts[forecasts["line_id"] == selected_id].copy() if not forecasts.empty else pd.DataFrame()
if not line_fc.empty:
    line_fc["date"] = pd.to_datetime(line_fc["date"])
    line_fc = line_fc.sort_values("date")

line_score = scores[scores["line_id"] == selected_id] if not scores.empty else pd.DataFrame()
line_risk = risk[risk["line_id"] == selected_id] if not risk.empty else pd.DataFrame()

col1, col2, col3, col4 = st.columns(4)
col1.metric("Observations", format_number(len(line_ts)))
col2.metric("Moy. validations/jour", format_number(line_ts["y"].mean()))
if not line_score.empty:
    col3.metric("Score automatisation", f"{line_score['automation_score_0_100'].iloc[0]:.1f}")
else:
    col3.metric("Score automatisation", "—")
if not line_risk.empty:
    col4.metric("Risk index", f"{line_risk['risk_0_100'].iloc[0]:.1f}")
else:
    col4.metric("Risk index", "—")

# ---------------------------------------------------------------------------
# Tab: Historique + Forecast
# ---------------------------------------------------------------------------
tab_hist, tab_trend = st.tabs(["Historique & Forecast", "Tendances"])

with tab_hist:
    # Monthly aggregation for cleaner chart
    monthly = line_ts.set_index("date").resample("MS")["y"].sum().reset_index()
    monthly.columns = ["date", "validations"]

    chart_data = monthly.rename(columns={"validations": "Historique"}).set_index("date")

    if not line_fc.empty:
        fc_chart = line_fc[["date", "yhat"]].copy()
        fc_chart = fc_chart.rename(columns={"yhat": "Forecast"}).set_index("date")
        chart_data = chart_data.join(fc_chart, how="outer")

    st.line_chart(chart_data)

    if not line_fc.empty and "yhat_lower" in line_fc.columns:
        with st.expander("Détail forecast"):
            st.dataframe(line_fc[["date", "yhat", "yhat_lower", "yhat_upper"]].reset_index(drop=True))

with tab_trend:
    # Rolling average
    st.subheader("Moyenne mobile (30j)")
    rolling = line_ts.set_index("date")["y"].rolling(30, min_periods=7).mean().reset_index()
    rolling.columns = ["date", "rolling_30d"]
    st.line_chart(rolling.set_index("date"))

    # Year-over-year comparison
    st.subheader("Comparaison annuelle (mensuel)")
    monthly_full = line_ts.copy()
    monthly_full["year"] = monthly_full["date"].dt.year
    monthly_full["month"] = monthly_full["date"].dt.month
    yearly_monthly = monthly_full.groupby(["year", "month"])["y"].sum().reset_index()
    pivot = yearly_monthly.pivot(index="month", columns="year", values="y")
    st.line_chart(pivot)
