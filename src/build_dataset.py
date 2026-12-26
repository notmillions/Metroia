import ast
import re
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import json
from datetime import datetime, timezone

import pandas as pd
import requests

from utils import (
    CACHE_DIR,
    PROCESSED_DIR,
    RAW_DIR,
    env,
    ensure_dirs,
    load_env,
    save_csv,
)
from station_line_utils import INTERMEDIATE_DIR

REFERENTIEL_LIGNES_URL = (
    "https://data.iledefrance-mobilites.fr/explore/dataset/referentiel-des-lignes/"
    "download/?format=csv&timezone=Europe/Paris&lang=fr&use_labels_for_header=true&csv_separator=%3B"
)


def _latest_dir(prefix: str) -> Optional[Path]:
    candidates = sorted([p for p in RAW_DIR.glob(f"{prefix}_*") if p.is_dir()])
    return candidates[-1] if candidates else None


def _pick_col(df: pd.DataFrame, env_key: str, fallback: str) -> Optional[str]:
    col = env(env_key, fallback)
    return col if col in df.columns else None


def _build_timeseries_from_records(idfm_dir: Path) -> pd.DataFrame:
    dataset_files = list(idfm_dir.glob("*.csv"))
    if not dataset_files:
        raise RuntimeError("No IDFM CSV found in latest dump")
    df = pd.read_csv(dataset_files[0])

    col_date = _pick_col(df, "IDFM_COL_DATE", "date")
    col_line = _pick_col(df, "IDFM_COL_LINE", "line_id")
    col_value = _pick_col(df, "IDFM_COL_VALUE", "validations")

    missing = [
        k
        for k, v in [
            ("IDFM_COL_DATE", col_date),
            ("IDFM_COL_LINE", col_line),
            ("IDFM_COL_VALUE", col_value),
        ]
        if v is None
    ]
    if missing:
        raise RuntimeError(f"Missing columns. Configure: {', '.join(missing)}")

    out = df[[col_line, col_date, col_value]].copy()
    out.columns = ["line_id", "date", "y"]
    out["line_id"] = out["line_id"].astype(str)
    out["y"] = pd.to_numeric(out["y"], errors="coerce").fillna(0)
    out["source"] = "records"
    return out


def _extract_period_date(name: str) -> Optional[str]:
    name = name.upper()
    if "_T" in name:
        m = pd.Series([name]).str.extract(r"(\d{4})_T([1-4])").iloc[0]
        if pd.isna(m[0]):
            return None
        year = int(m[0])
        q = int(m[1])
        month = {1: 1, 2: 4, 3: 7, 4: 10}[q]
        return f"{year:04d}-{month:02d}-01"
    if "_S" in name:
        m = pd.Series([name]).str.extract(r"(\d{4})_S([1-2])").iloc[0]
        if pd.isna(m[0]):
            return None
        year = int(m[0])
        s = int(m[1])
        month = {1: 1, 2: 7}[s]
        return f"{year:04d}-{month:02d}-01"
    return None


def _read_txt(path: Path) -> pd.DataFrame:
    try:
        return pd.read_csv(path, sep="\t", encoding="utf-8", low_memory=False)
    except UnicodeDecodeError:
        return pd.read_csv(path, sep="\t", encoding="latin-1", low_memory=False)


def _parse_surface_file(path: Path) -> Optional[pd.DataFrame]:
    df = _read_txt(path)
    required = {"JOUR", "CODE_STIF_LIGNE", "NB_VALD"}
    if not required.issubset(set(df.columns)):
        return None
    out = df[["CODE_STIF_LIGNE", "JOUR", "NB_VALD"]].copy()
    out.columns = ["line_id", "date", "y"]
    out["line_id"] = "SUR_" + out["line_id"].astype(str).str.strip()
    out["date"] = pd.to_datetime(out["date"], format="%d/%m/%Y", errors="coerce").dt.strftime("%Y-%m-%d")
    out["y"] = pd.to_numeric(out["y"], errors="coerce").fillna(0)
    out["source"] = "surface"
    return out


def _parse_ferre_nb_file(path: Path) -> Optional[pd.DataFrame]:
    df = _read_txt(path)
    required = {"CODE_STIF_RES", "JOUR", "NB_VALD"}
    if not required.issubset(set(df.columns)):
        return None
    out = df[["CODE_STIF_RES", "JOUR", "NB_VALD"]].copy()
    out.columns = ["line_id", "date", "y"]
    out["line_id"] = "FER_" + out["line_id"].astype(str).str.strip()
    out["date"] = pd.to_datetime(out["date"], format="%d/%m/%Y", errors="coerce").dt.strftime("%Y-%m-%d")
    out["y"] = pd.to_numeric(out["y"], errors="coerce").fillna(0)
    out["source"] = "ferre"
    return out


def _parse_ferre_profile_file(path: Path) -> Optional[pd.DataFrame]:
    df = _read_txt(path)
    required = {"CODE_STIF_RES", "Pourcentage_validations"}
    if not required.issubset(set(df.columns)):
        return None
    date = _extract_period_date(path.name)
    if not date:
        return None
    out = df[["CODE_STIF_RES", "Pourcentage_validations"]].copy()
    out.columns = ["line_id", "y"]
    out["line_id"] = "FER_" + out["line_id"].astype(str).str.strip()
    out["y"] = (
        out["y"].astype(str).str.replace(",", ".", regex=False)
    )
    out["y"] = pd.to_numeric(out["y"], errors="coerce").fillna(0)
    out["date"] = date
    out["source"] = "ferre_profile"
    return out[["line_id", "date", "y", "source"]]


def _build_timeseries_from_files(idfm_dir: Path) -> Optional[pd.DataFrame]:
    files_dir = idfm_dir / "files"
    if not files_dir.exists():
        return None
    txt_files = list(files_dir.rglob("*.txt"))
    if not txt_files:
        return None

    frames = []
    for path in txt_files:
        name = path.name.upper()
        surface = _parse_surface_file(path)
        if surface is not None:
            frames.append(surface)
            continue
        if "NB_FER" in name:
            fer_nb = _parse_ferre_nb_file(path)
            if fer_nb is not None:
                frames.append(fer_nb)
                continue
        fer_profile = _parse_ferre_profile_file(path)
        if fer_profile is not None:
            frames.append(fer_profile)

    if not frames:
        return None
    return pd.concat(frames, ignore_index=True)


def _build_features_from_timeseries(ts: pd.DataFrame) -> pd.DataFrame:
    if ts.empty:
        return pd.DataFrame(columns=["line_id", "nb_stop_areas", "nb_stop_points", "mean", "volatility", "growth_rate"])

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


def _parse_sample_config() -> Tuple[Optional[float], Optional[int]]:
    ratio_raw = env("SAMPLE_RATIO", "").strip()
    n_raw = env("SAMPLE_N", "").strip()

    ratio = None
    n = None
    if n_raw:
        try:
            n_val = int(n_raw)
            if n_val > 0:
                n = n_val
        except ValueError:
            pass
    if n is None and ratio_raw:
        try:
            r_val = float(ratio_raw)
            if 0 < r_val < 1:
                ratio = r_val
        except ValueError:
            pass
    return ratio, n


def _build_samples(ts: pd.DataFrame, features: pd.DataFrame) -> Optional[Tuple[pd.DataFrame, pd.DataFrame]]:
    ratio, n = _parse_sample_config()
    if ratio is None and n is None:
        return None

    line_ids = features["line_id"].astype(str).unique()
    if line_ids.size == 0:
        return None

    if n is not None:
        sample_n = min(n, line_ids.size)
        sampled = pd.Series(line_ids).sample(n=sample_n, random_state=42)
    else:
        sampled = pd.Series(line_ids).sample(frac=ratio, random_state=42)

    sampled_ids = set(sampled.astype(str))
    ts_sample = ts[ts["line_id"].astype(str).isin(sampled_ids)].copy()
    features_sample = features[features["line_id"].astype(str).isin(sampled_ids)].copy()
    return ts_sample, features_sample


def _normalize_key(value: str) -> str:
    if value is None:
        return ""
    value = str(value).strip().upper()
    return re.sub(r"[^A-Z0-9]", "", value)


def _extract_code_values(codes_field: str) -> List[str]:
    if not isinstance(codes_field, str):
        return []
    try:
        data = ast.literal_eval(codes_field)
    except Exception:
        return []
    values = []
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict):
                v = item.get("value")
                if v:
                    values.append(str(v))
    return values


def _download_with_cache(url: str, dest: Path, ttl_hours: int = 168) -> Optional[Path]:
    if dest.exists():
        age_seconds = time.time() - dest.stat().st_mtime
        if age_seconds < ttl_hours * 3600:
            return dest
    try:
        resp = requests.get(url, timeout=60)
        if resp.status_code >= 400:
            print(f"[Build] Failed to download referentiel-des-lignes (HTTP {resp.status_code})")
            return dest if dest.exists() else None
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(resp.content)
        return dest
    except Exception as exc:
        print(f"[Build] Download error: {exc}")
        return dest if dest.exists() else None


def _find_col(cols: List[str], patterns: List[str]) -> Optional[str]:
    for pat in patterns:
        rgx = re.compile(pat, re.IGNORECASE)
        for c in cols:
            if rgx.search(c):
                return c
    return None


def _load_referentiel_lignes() -> Optional[pd.DataFrame]:
    cache_path = CACHE_DIR / "referentiel_des_lignes.csv"
    path = _download_with_cache(REFERENTIEL_LIGNES_URL, cache_path)
    if not path or not path.exists():
        return None
    try:
        return pd.read_csv(path, sep=";", encoding="utf-8", low_memory=False)
    except Exception as exc:
        print(f"[Build] Failed to read referentiel-des-lignes: {exc}")
        return None


def _build_navitia_mapping(ts: pd.DataFrame) -> pd.DataFrame:
    ref = _load_referentiel_lignes()
    if ref is None or ref.empty:
        return pd.DataFrame(columns=["line_id", "navitia_line_id", "navitia_name", "match_method"])

    cols = list(ref.columns)
    id_col = _find_col(cols, [r"^ID[_ ]?Line$", r"ID[_ ]?Ligne", r"^ID.*Line", r"^ID.*Ligne"]) 
    short_col = _find_col(cols, [r"Short.*Name.*Line", r"Nom.*court.*ligne", r"ShortName", r"Code.*ligne", r"Short.*Name"]) 
    name_col = _find_col(cols, [r"Name.*Line", r"Nom.*ligne", r"Libell.*ligne", r"Long.*Name"]) 

    if not id_col:
        print("[Build] referentiel-des-lignes: ID column not found")
        return pd.DataFrame(columns=["line_id", "navitia_line_id", "navitia_name", "match_method"])

    ref["id_norm"] = ref[id_col].apply(_normalize_key)
    ref["short_norm"] = ref[short_col].apply(_normalize_key) if short_col else ""
    ref["name_norm"] = ref[name_col].apply(_normalize_key) if name_col else ""

    id_index: Dict[str, int] = {}
    short_index: Dict[str, int] = {}
    name_index: Dict[str, int] = {}

    for idx, row in ref.iterrows():
        if row["id_norm"]:
            id_index.setdefault(row["id_norm"], idx)
        if short_col and row["short_norm"]:
            short_index.setdefault(row["short_norm"], idx)
        if name_col and row["name_norm"]:
            name_index.setdefault(row["name_norm"], idx)

    mappings: List[Tuple[str, str, str, str]] = []
    for line_id in sorted(ts["line_id"].dropna().unique()):
        raw = str(line_id)
        raw_code = raw.split("_", 1)[1] if "_" in raw else raw
        key = _normalize_key(raw_code)
        idx = None
        method = ""
        if re.fullmatch(r"C\d{5}", key):
            idx = id_index.get(key)
            method = "referentiel_id"
        if idx is None and key in short_index:
            idx = short_index[key]
            method = "referentiel_shortname"
        if idx is None and key in name_index:
            idx = name_index[key]
            method = "referentiel_name"

        if idx is not None:
            id_val = str(ref.at[idx, id_col]).strip()
            navitia_id = f"line:IDFM:{id_val}" if id_val else ""
            navitia_name = str(ref.at[idx, name_col]).strip() if name_col else ""
            mappings.append((raw, navitia_id, navitia_name, method))
        else:
            mappings.append((raw, "", "", "unmatched"))

    return pd.DataFrame(mappings, columns=["line_id", "navitia_line_id", "navitia_name", "match_method"])


def _apply_manual_overrides(mapping: pd.DataFrame) -> pd.DataFrame:
    overrides_path = PROCESSED_DIR / "line_id_overrides.csv"
    if not overrides_path.exists():
        return mapping
    try:
        ov = pd.read_csv(overrides_path)
    except Exception as exc:
        print(f"[Build] Failed to read overrides: {exc}")
        return mapping

    if "line_id" not in ov.columns:
        print("[Build] Overrides missing column: line_id")
        return mapping

    ov = ov.copy()
    if "navitia_line_id" not in ov.columns:
        ov["navitia_line_id"] = ""
    if "navitia_name" not in ov.columns:
        ov["navitia_name"] = ""

    ov["line_id"] = ov["line_id"].astype(str)
    mapping["line_id"] = mapping["line_id"].astype(str)

    mapping = mapping.set_index("line_id")
    for _, row in ov.iterrows():
        lid = row["line_id"]
        mapping.loc[lid, "navitia_line_id"] = row.get("navitia_line_id", "")
        mapping.loc[lid, "navitia_name"] = row.get("navitia_name", "")
        mapping.loc[lid, "match_method"] = "manual"

    return mapping.reset_index()


def _try_station_line_pipeline() -> Optional[pd.DataFrame]:
    """Try to build line_timeseries via station→line remapping pipeline."""
    station_line_mapping_path = INTERMEDIATE_DIR / "station_line_mapping.csv"
    station_validations_path = INTERMEDIATE_DIR / "station_validations.csv"

    if not station_line_mapping_path.exists() or not station_validations_path.exists():
        print("[Build] Station→Line pipeline: intermediate files missing, running sub-steps...")
        try:
            from build_station_line_mapping import build_station_line_mapping
            from build_station_validations import build_station_validations
            build_station_line_mapping()
            build_station_validations()
        except Exception as exc:
            print(f"[Build] Station→Line pipeline sub-steps failed: {exc}")
            return None

    if not station_line_mapping_path.exists() or not station_validations_path.exists():
        return None

    try:
        from build_line_validations import build_line_validations
        ts = build_line_validations()
        if ts is not None and not ts.empty:
            # Rename 'validations' to 'y' for consistency with rest of pipeline
            ts = ts.rename(columns={"validations": "y"})
            return ts
    except Exception as exc:
        print(f"[Build] Station→Line pipeline join failed: {exc}")
    return None


def build_dataset() -> None:
    load_env()
    ensure_dirs()
    INTERMEDIATE_DIR.mkdir(parents=True, exist_ok=True)

    idfm_dir = _latest_dir("idfm")

    if not idfm_dir:
        raise RuntimeError("No IDFM dump found in data/raw")

    # Try station→line remapping pipeline first (proper line-level validations)
    ts = _try_station_line_pipeline()
    use_new_pipeline = ts is not None

    if ts is None:
        print("[Build] Falling back to legacy timeseries builder (CODE_STIF_RES)")
        ts = _build_timeseries_from_files(idfm_dir)
        if ts is None:
            ts = _build_timeseries_from_records(idfm_dir)

    features = _build_features_from_timeseries(ts)

    if use_new_pipeline:
        # line_ids are already navitia IDs — build identity mapping
        unique_lines = ts[["line_id", "line_name"]].drop_duplicates()
        mapping = pd.DataFrame({
            "line_id": unique_lines["line_id"],
            "navitia_line_id": unique_lines["line_id"],
            "navitia_name": unique_lines["line_name"],
            "match_method": "station_line_pipeline",
        })
    else:
        mapping = _build_navitia_mapping(ts)
        mapping = _apply_manual_overrides(mapping)

    if not mapping.empty:
        features = features.merge(mapping, on="line_id", how="left")

    save_csv(PROCESSED_DIR / "line_timeseries.csv", ts)
    save_csv(PROCESSED_DIR / "line_features.csv", features)
    save_csv(PROCESSED_DIR / "line_id_mapping.csv", mapping)

    samples = _build_samples(ts, features)
    if samples:
        ts_sample, features_sample = samples
        save_csv(PROCESSED_DIR / "sample_line_timeseries.csv", ts_sample)
        save_csv(PROCESSED_DIR / "sample_line_features.csv", features_sample)

    dataset_id = env("IDFM_DATASET_ID", "").strip() or idfm_dir.name
    version_payload = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "dataset_id": dataset_id,
        "nb_lines": int(len(ts)),
    }
    (PROCESSED_DIR / "DATA_VERSION.json").write_text(
        json.dumps(version_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("[Build] Saved processed datasets to data/processed")


def main() -> None:
    try:
        build_dataset()
    except Exception as exc:
        print(f"[Build] Error: {exc}")
        raise


if __name__ == "__main__":
    main()
