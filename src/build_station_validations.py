import io
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import DefaultDict, List, Optional, Tuple

import pandas as pd

from station_line_utils import INTERMEDIATE_DIR, ensure_intermediate_dir, latest_idfm_dir
from utils import load_env

# All known aliases for the station ID column
_STATION_ID_ALIASES = {"ID_REFA_LDA", "lda", "ID_ZDC"}


def _iter_nb_fer_members(files_dir: Path):
    """Yield (zip_path, member_name) for all NB_FER files regardless of extension."""
    for zip_path in files_dir.iterdir():
        if not zipfile.is_zipfile(zip_path):
            continue
        with zipfile.ZipFile(zip_path, "r") as z:
            for name in z.namelist():
                # Match NB_FER in name regardless of .txt/.csv and extra spaces
                if "NB_FER" in name.upper():
                    yield zip_path, name


def _detect_encoding_and_sep(zip_path: Path, member: str) -> Tuple[str, str]:
    """Detect encoding and separator for a ZIP member."""
    with zipfile.ZipFile(zip_path, "r") as z:
        with z.open(member) as f:
            sample = f.read(4096)

    # Check for UTF-16 LE BOM (FF FE)
    if sample[:2] == b"\xff\xfe":
        text = sample.decode("utf-16-le")
        first_line = text.split("\n")[0]
        sep = ";" if ";" in first_line and "\t" not in first_line else "\t"
        return "utf-16-le", sep

    # Try UTF-8-sig, UTF-8, then Latin-1
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            text = sample.decode(enc)
            first_line = text.split("\n")[0]
            sep = ";" if ";" in first_line and "\t" not in first_line else "\t"
            return enc, sep
        except UnicodeDecodeError:
            continue

    return "latin-1", "\t"


def _find_station_id_col(columns: List[str]) -> Optional[str]:
    """Find the station ID column among known aliases."""
    for col in columns:
        if col.strip() in _STATION_ID_ALIASES:
            return col.strip()
    return None


def _normalize_chunk(chunk: pd.DataFrame, station_id_col: str) -> pd.DataFrame:
    out = chunk.copy()
    out["date"] = pd.to_datetime(out["JOUR"], dayfirst=True, errors="coerce").dt.strftime("%Y-%m-%d")
    out["station_id"] = out[station_id_col].astype(str).str.strip()
    out["validations"] = (
        out["NB_VALD"]
        .astype(str)
        .str.replace(",", ".", regex=False)
        .pipe(pd.to_numeric, errors="coerce")
        .fillna(0)
    )
    out = out[["date", "station_id", "validations"]]
    out = out.dropna(subset=["date"])
    out = out[out["station_id"] != ""]
    return out


def build_station_validations() -> pd.DataFrame:
    load_env()
    ensure_intermediate_dir()

    idfm_dir = latest_idfm_dir()
    if not idfm_dir:
        raise RuntimeError("No IDFM dump found in data/raw")

    files_dir = idfm_dir / "files"
    if not files_dir.exists():
        raise FileNotFoundError(f"Missing files directory: {files_dir}")

    totals: DefaultDict[Tuple[str, str], float] = defaultdict(float)
    files_found = 0
    files_skipped = 0
    seen_members: set = set()

    for zip_path, member in _iter_nb_fer_members(files_dir):
        # Deduplicate: same member name can appear in multiple ZIPs (original + extracted)
        member_key = member.upper().strip()
        if member_key in seen_members:
            continue
        seen_members.add(member_key)
        encoding, sep = _detect_encoding_and_sep(zip_path, member)

        with zipfile.ZipFile(zip_path, "r") as archive:
            raw_bytes = archive.read(member)

        # Decode entire file for utf-16 since pandas can't stream it well
        if "utf-16" in encoding:
            text = raw_bytes.decode(encoding)
            handle = io.StringIO(text)
            try:
                header_df = pd.read_csv(io.StringIO(text), sep=sep, nrows=0, dtype=str)
            except Exception:
                print(f"[Station Validations] Skip (bad header): {member}")
                files_skipped += 1
                continue
        else:
            handle = io.BytesIO(raw_bytes)
        # For non-utf16: try header with detected encoding, fall back to latin-1
        header_df = None
        for try_enc in ([encoding] if encoding == "latin-1" else [encoding, "latin-1"]):
            try:
                header_df = pd.read_csv(
                    io.BytesIO(raw_bytes), sep=sep, nrows=0, dtype=str, encoding=try_enc
                )
                encoding = try_enc  # use the encoding that worked
                break
            except Exception:
                continue
        if header_df is None:
            print(f"[Station Validations] Skip (bad header): {member}")
            files_skipped += 1
            continue

        cols = [c.strip() for c in header_df.columns]
        station_id_col = _find_station_id_col(cols)
        if station_id_col is None or "JOUR" not in cols or "NB_VALD" not in cols:
            print(f"[Station Validations] Skip (missing columns): {member} cols={cols}")
            files_skipped += 1
            continue

        files_found += 1
        usecols = ["JOUR", station_id_col, "NB_VALD"]

        if "utf-16" in encoding:
            text = raw_bytes.decode(encoding)
            for chunk in pd.read_csv(
                io.StringIO(text),
                sep=sep,
                usecols=usecols,
                dtype=str,
                chunksize=500_000,
            ):
                normalized = _normalize_chunk(chunk, station_id_col)
                grouped = normalized.groupby(["date", "station_id"], as_index=False)["validations"].sum()
                for _, row in grouped.iterrows():
                    totals[(row["date"], row["station_id"])] += float(row["validations"])
        else:
            with zipfile.ZipFile(zip_path, "r") as archive:
                with archive.open(member) as fh:
                    for chunk in pd.read_csv(
                        fh,
                        sep=sep,
                        usecols=usecols,
                        dtype=str,
                        chunksize=500_000,
                        low_memory=False,
                        encoding=encoding,
                    ):
                        normalized = _normalize_chunk(chunk, station_id_col)
                        grouped = normalized.groupby(["date", "station_id"], as_index=False)["validations"].sum()
                        for _, row in grouped.iterrows():
                            totals[(row["date"], row["station_id"])] += float(row["validations"])

        print(f"[Station Validations] Processed: {member} (enc={encoding}, sep={'TAB' if sep == chr(9) else sep}, id_col={station_id_col})")

    if files_found == 0:
        raise RuntimeError("No NB_FER file found in latest IDFM dump")

    rows = [
        {"date": date, "station_id": station_id, "validations": validations}
        for (date, station_id), validations in totals.items()
    ]
    station_validations = pd.DataFrame(rows)
    if station_validations.empty:
        station_validations = pd.DataFrame(columns=["date", "station_id", "validations"])
    else:
        station_validations = (
            station_validations.groupby(["date", "station_id"], as_index=False)["validations"].sum()
            .sort_values(["date", "station_id"])
            .reset_index(drop=True)
        )

    output_path = INTERMEDIATE_DIR / "station_validations.csv"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    station_validations.to_csv(output_path, index=False)

    total_validations = float(station_validations["validations"].sum()) if not station_validations.empty else 0.0
    print(
        "[Station Validations] "
        f"files_processed={files_found} "
        f"files_skipped={files_skipped} "
        f"stations={station_validations['station_id'].nunique() if not station_validations.empty else 0} "
        f"rows={len(station_validations)} "
        f"validations_total={total_validations:.0f}"
    )
    print(f"[Station Validations] Wrote: {output_path}")
    return station_validations


def main() -> None:
    try:
        build_station_validations()
    except Exception as exc:
        print(f"[Station Validations] Error: {exc}")
        raise


if __name__ == "__main__":
    main()
