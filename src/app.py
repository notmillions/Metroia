import subprocess
import sys

import pandas as pd
import streamlit as st

from build_dataset import build_dataset
from ingest_idfm import ingest_idfm
from ingest_navitia import ingest_navitia
from utils import PROCESSED_DIR, ROOT


st.set_page_config(page_title="Metro IA MVP", layout="wide")

st.title("Metro IA API-first MVP")

tab_main, tab_cov = st.tabs(["Pipeline", "Coverage Navitia ↔ IDFM"])

with tab_main:
    col1, col2, col3 = st.columns(3)

    with col1:
        if st.button("Update Navitia data"):
            try:
                ingest_navitia()
                st.success("Navitia data updated")
            except Exception as exc:
                st.error(f"Navitia error: {exc}")

    with col2:
        if st.button("Update IDFM data"):
            try:
                ingest_idfm()
                st.success("IDFM data updated")
            except Exception as exc:
                st.error(f"IDFM error: {exc}")

    with col3:
        if st.button("Build dataset"):
            try:
                build_dataset()
                st.success("Datasets built")
            except Exception as exc:
                st.error(f"Build error: {exc}")

    st.divider()

    st.subheader("Processed data preview")

    line_ts = PROCESSED_DIR / "line_timeseries.csv"
    line_feat = PROCESSED_DIR / "line_features.csv"

    if line_ts.exists():
        st.write("line_timeseries.csv")
        st.dataframe(pd.read_csv(line_ts).head(20))
    else:
        st.info("line_timeseries.csv not generated yet")

    if line_feat.exists():
        st.write("line_features.csv")
        st.dataframe(pd.read_csv(line_feat).head(20))
    else:
        st.info("line_features.csv not generated yet")

with tab_cov:
    st.subheader("Coverage Navitia ↔ IDFM")
    view_path = PROCESSED_DIR / "navitia_idfm_mapping_view.csv"
    report_path = PROCESSED_DIR / "navitia_idfm_coverage_report.md"
    script_path = ROOT / "src" / "coverage_navitia_idfm.py"

    if st.button("Generate coverage report"):
        try:
            result = subprocess.run(
                [sys.executable, str(script_path)],
                capture_output=True,
                text=True,
                check=True,
            )
            if result.stdout:
                st.code(result.stdout)
            st.success("Coverage report generated")
        except subprocess.CalledProcessError as exc:
            st.error(f"Coverage error: {exc.stderr or exc}")

    if view_path.exists():
        df = pd.read_csv(view_path)
        total = int(df.shape[0])
        with_hist = int(df["has_history"].sum()) if "has_history" in df.columns else 0
        pct = (with_hist / total * 100.0) if total else 0.0

        k1, k2, k3 = st.columns(3)
        k1.metric("Total lines", total)
        k2.metric("With history", with_hist)
        k3.metric("Coverage %", f"{pct:.2f}%")

        only_hist = st.checkbox("Show only lines with history", value=False)
        if only_hist and "has_history" in df.columns:
            df = df[df["has_history"]]
        st.dataframe(df)

        if "nb_points" in df.columns and not df.empty:
            top20 = df.sort_values("nb_points", ascending=False).head(20)
            st.bar_chart(top20.set_index("navitia_id")["nb_points"])
    else:
        st.info("Coverage file not generated yet. Click the button above.")

    if report_path.exists():
        st.markdown(report_path.read_text(encoding="utf-8"))
