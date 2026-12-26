import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import pandas as pd

from utils import PROCESSED_DIR, RAW_DIR, env, load_env


def _latest_idfm_dir() -> Optional[Path]:
    candidates = sorted([p for p in RAW_DIR.glob("idfm_*") if p.is_dir()])
    return candidates[-1] if candidates else None


def _iter_zip_members(files_dir: Path, suffix: str) -> Iterable[Tuple[Path, str]]:
    for zip_path in files_dir.iterdir():
        if not zipfile.is_zipfile(zip_path):
            continue
        with zipfile.ZipFile(zip_path, "r") as z:
            for name in z.namelist():
                if name.upper().endswith(suffix.upper()):
                    yield zip_path, name


def _read_header(zip_path: Path, member: str) -> List[str]:
    with zipfile.ZipFile(zip_path, "r") as z:
        with z.open(member) as f:
            head = f.readline()
    for enc in ("utf-8", "latin-1"):
        try:
            return head.decode(enc).strip().split("\t")
        except UnicodeDecodeError:
            continue
    return head.decode("latin-1", errors="ignore").strip().split("\t")


def _detect_encoding(zip_path: Path, member: str) -> str:
    with zipfile.ZipFile(zip_path, "r") as z:
        with z.open(member) as f:
            sample = f.read(4096)
    for enc in ("utf-8", "latin-1"):
        try:
            sample.decode(enc)
            return enc
        except UnicodeDecodeError:
            continue
    return "latin-1"


def _load_line_mapping() -> Dict[str, str]:
    mapping_path = PROCESSED_DIR / "line_id_mapping.csv"
    if not mapping_path.exists():
        return {}
    mapping = pd.read_csv(mapping_path, dtype=str)
    if "line_id" not in mapping.columns or "navitia_line_id" not in mapping.columns:
        return {}
    mapping = mapping[["line_id", "navitia_line_id"]].dropna()
    mapping = mapping[mapping["navitia_line_id"] != ""]
    return dict(zip(mapping["line_id"].astype(str), mapping["navitia_line_id"].astype(str)))


def _load_stop_line_mapping() -> Dict[Tuple[str, str], List[str]]:
    stop_line_path = PROCESSED_DIR / "idfm_stop_line_mapping.csv"
    if not stop_line_path.exists():
        raise FileNotFoundError(f"Missing: {stop_line_path}")
    df = pd.read_csv(stop_line_path, dtype=str)
    mapping: Dict[Tuple[str, str], List[str]] = defaultdict(list)
    for _, row in df.iterrows():
        key = (row.get("code_type", ""), row.get("code_value", ""))
        line_id = row.get("navitia_line_id", "")
        if key[1] and line_id:
            mapping[key].append(line_id)
    return mapping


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
    load_env()
    idfm_dir = _latest_idfm_dir()
    if not idfm_dir:
        print("No idfm_* directory found under data/raw.")
        return 1
    files_dir = idfm_dir / "files"
    if not files_dir.exists():
        print(f"Missing: {files_dir}")
        return 1

    line_map = _load_line_mapping()
    stop_line_map = _load_stop_line_mapping()
    if not stop_line_map:
        print("Stop->line mapping is empty. Run build_stop_area_line_mapping.py first.")
        return 1

    dist_mode = env("FERRE_DISTRIBUTION", "equal").strip().lower()
    dist_mode = "full" if dist_mode == "full" else "equal"

    agg: Dict[Tuple[str, str], float] = defaultdict(float)
    rows_total = 0
    rows_mapped = 0
    rows_skipped = 0

    # Surface (line-level)
    for zip_path, member in _iter_zip_members(files_dir, "NB_SURFACE.txt"):
        header = _read_header(zip_path, member)
        cols = [c.strip() for c in header]
        required = {"JOUR", "CODE_STIF_LIGNE", "NB_VALD"}
        if not required.issubset(set(cols)):
            continue
        enc = _detect_encoding(zip_path, member)
        with zipfile.ZipFile(zip_path, "r") as z:
            with z.open(member) as f:
                for chunk in pd.read_csv(
                    f,
                    sep="\t",
                    usecols=["JOUR", "CODE_STIF_LIGNE", "NB_VALD"],
                    dtype=str,
                    chunksize=1_000_000,
                    low_memory=False,
                    encoding=enc,
                ):
                    rows_total += len(chunk)
                    chunk["line_id"] = "SUR_" + chunk["CODE_STIF_LIGNE"].astype(str).str.strip()
                    chunk["line_id"] = chunk["line_id"].map(line_map)
                    mapped = chunk.dropna(subset=["line_id"]).copy()
                    rows_mapped += len(mapped)
                    rows_skipped += len(chunk) - len(mapped)
                    mapped["date"] = pd.to_datetime(
                        mapped["JOUR"], format="%d/%m/%Y", errors="coerce"
                    ).dt.strftime("%Y-%m-%d")
                    mapped["y"] = pd.to_numeric(mapped["NB_VALD"], errors="coerce").fillna(0)
                    grouped = mapped.groupby(["line_id", "date"], as_index=False)["y"].sum()
                    for row in grouped.itertuples(index=False):
                        agg[(row.line_id, row.date)] += float(row.y)

    # Ferré (station-level)
    for zip_path, member in _iter_zip_members(files_dir, "NB_FER.txt"):
        header = _read_header(zip_path, member)
        cols = [c.strip() for c in header]
        required = {"JOUR", "NB_VALD"}
        if not required.issubset(set(cols)):
            continue
        usecols = [c for c in cols if c in ("JOUR", "NB_VALD", "ID_REFA_LDA", "CODE_STIF_ARRET")]
        enc = _detect_encoding(zip_path, member)
        with zipfile.ZipFile(zip_path, "r") as z:
            with z.open(member) as f:
                for chunk in pd.read_csv(
                    f,
                    sep="\t",
                    usecols=usecols,
                    dtype=str,
                    chunksize=1_000_000,
                    low_memory=False,
                    encoding=enc,
                ):
                    rows_total += len(chunk)
                    chunk["date"] = pd.to_datetime(
                        chunk["JOUR"], format="%d/%m/%Y", errors="coerce"
                    ).dt.strftime("%Y-%m-%d")
                    chunk["y"] = pd.to_numeric(chunk["NB_VALD"], errors="coerce").fillna(0)
                    for row in chunk.itertuples(index=False):
                        line_ids: List[str] = []
                        if hasattr(row, "ID_REFA_LDA") and row.ID_REFA_LDA:
                            line_ids = stop_line_map.get(("ID_REFA_LDA", str(row.ID_REFA_LDA).strip()), [])
                        if not line_ids and hasattr(row, "CODE_STIF_ARRET") and row.CODE_STIF_ARRET:
                            line_ids = stop_line_map.get(("CODE_STIF_ARRET", str(row.CODE_STIF_ARRET).strip()), [])
                        if not line_ids:
                            rows_skipped += 1
                            continue
                        rows_mapped += 1
                        share = float(row.y)
                        if dist_mode == "equal":
                            share = share / max(len(line_ids), 1)
                        for line_id in line_ids:
                            agg[(line_id, row.date)] += share

    if not agg:
        print("No data mapped. Check mapping files.")
        return 1

    ts_nav = pd.DataFrame(
        [(k[0], k[1], v) for k, v in agg.items()],
        columns=["line_id", "date", "y"],
    )
    ts_nav["source"] = "navitia_full"

    out_ts = PROCESSED_DIR / "line_timeseries_navitia_full.csv"
    out_feat = PROCESSED_DIR / "line_features_navitia_full.csv"
    ts_nav.to_csv(out_ts, index=False)
    _build_features(ts_nav).to_csv(out_feat, index=False)

    report = [
        "# Navitia Full Timeseries Report",
        "",
        f"- Timestamp (UTC): {datetime.now(timezone.utc).isoformat()}",
        f"- IDFM dir: {idfm_dir.name}",
        f"- Output: {out_ts.as_posix()}",
        f"- Output features: {out_feat.as_posix()}",
        f"- Rows total read: {rows_total}",
        f"- Rows mapped: {rows_mapped}",
        f"- Rows skipped: {rows_skipped}",
        f"- Unique navitia lines: {ts_nav['line_id'].nunique()}",
        f"- Ferré distribution: {dist_mode}",
    ]
    (PROCESSED_DIR / "navitia_timeseries_full_report.md").write_text(
        "\n".join(report) + "\n", encoding="utf-8"
    )
    print(f"Wrote: {out_ts}")
    print(f"Wrote: {out_feat}")
    print("Wrote: data/processed/navitia_timeseries_full_report.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
