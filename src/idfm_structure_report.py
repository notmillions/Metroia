import csv
import json
import re
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import pandas as pd

from utils import PROCESSED_DIR, RAW_DIR


def _latest_idfm_dir() -> Optional[Path]:
    candidates = sorted([p for p in RAW_DIR.glob("idfm_*") if p.is_dir()])
    return candidates[-1] if candidates else None


def _read_header_from_zip(zip_path: Path, member: str) -> List[str]:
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


def _iter_zip_members(files_dir: Path, suffix: str) -> Iterable[Tuple[Path, str]]:
    for zip_path in files_dir.iterdir():
        if not zipfile.is_zipfile(zip_path):
            continue
        with zipfile.ZipFile(zip_path, "r") as z:
            for name in z.namelist():
                if name.upper().endswith(suffix.upper()):
                    yield zip_path, name


def _load_stop_area_code_map(cache_dir: Path) -> Dict[str, Tuple[str, str]]:
    code_map: Dict[str, Tuple[str, str]] = {}
    json_files = sorted(cache_dir.glob("navitia_stop_areas_p*.json"))
    if not json_files:
        return code_map

    src_re = re.compile(r"multimodalStopPlace:(\d+)")
    for path in json_files:
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        for sa in obj.get("stop_areas", []):
            stop_id = sa.get("id")
            if not stop_id:
                continue
            for code in sa.get("codes") or []:
                ctype = code.get("type") or ""
                val = str(code.get("value") or "").strip()
                if not val:
                    continue
                if ctype == "TN_PA":
                    code_map.setdefault(val, (stop_id, "TN_PA"))
                elif ctype == "source":
                    m = src_re.search(val)
                    if m:
                        code_map.setdefault(m.group(1), (stop_id, "source_multimodalStopPlace"))
    return code_map


def _coverage_from_nb_fer(files_dir: Path, code_map: Dict[str, Tuple[str, str]]) -> Tuple[pd.DataFrame, Dict[str, int]]:
    id_refa_counts: Counter = Counter()
    code_arret_counts: Counter = Counter()

    for zip_path, member in _iter_zip_members(files_dir, "NB_FER.txt"):
        header = _read_header_from_zip(zip_path, member)
        cols = [c.strip() for c in header]
        usecols = [c for c in cols if c in ("ID_REFA_LDA", "CODE_STIF_ARRET")]
        if not usecols:
            continue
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
                    if "ID_REFA_LDA" in chunk.columns:
                        id_refa_counts.update(
                            chunk["ID_REFA_LDA"].dropna().astype(str).str.strip().tolist()
                        )
                    if "CODE_STIF_ARRET" in chunk.columns:
                        code_arret_counts.update(
                            chunk["CODE_STIF_ARRET"].dropna().astype(str).str.strip().tolist()
                        )

    rows = []
    for key, cnt in id_refa_counts.items():
        mapped = code_map.get(key)
        rows.append(
            {
                "id_refa_lda": key,
                "code_stif_arret": "",
                "nb_rows": int(cnt),
                "navitia_stop_area_id": mapped[0] if mapped else "",
                "match_source": mapped[1] if mapped else "",
                "match_key": "ID_REFA_LDA",
            }
        )
    for key, cnt in code_arret_counts.items():
        mapped = code_map.get(key)
        rows.append(
            {
                "id_refa_lda": "",
                "code_stif_arret": key,
                "nb_rows": int(cnt),
                "navitia_stop_area_id": mapped[0] if mapped else "",
                "match_source": mapped[1] if mapped else "",
                "match_key": "CODE_STIF_ARRET",
            }
        )

    summary = {
        "id_refa_total": len(id_refa_counts),
        "id_refa_mapped": sum(1 for k in id_refa_counts if k in code_map),
        "code_arret_total": len(code_arret_counts),
        "code_arret_mapped": sum(1 for k in code_arret_counts if k in code_map),
    }

    return pd.DataFrame(rows), summary


def _format_cols(cols: List[str]) -> str:
    return ", ".join(cols) if cols else "(none)"


def main() -> int:
    idfm_dir = _latest_idfm_dir()
    if not idfm_dir:
        print("No idfm_* directory found under data/raw.")
        return 1

    files_dir = idfm_dir / "files"
    if not files_dir.exists():
        print(f"Missing: {files_dir}")
        return 1

    ferre_files = list(_iter_zip_members(files_dir, "NB_FER.txt"))
    surf_files = list(_iter_zip_members(files_dir, "NB_SURFACE.txt"))

    ferre_cols = _read_header_from_zip(*ferre_files[0]) if ferre_files else []
    surf_cols = _read_header_from_zip(*surf_files[0]) if surf_files else []

    code_map = _load_stop_area_code_map(RAW_DIR / "_cache")
    coverage_df, summary = _coverage_from_nb_fer(files_dir, code_map)

    out_csv = PROCESSED_DIR / "idfm_ferre_stop_coverage.csv"
    coverage_df.to_csv(out_csv, index=False)

    id_refa_cov = (
        (summary["id_refa_mapped"] / summary["id_refa_total"]) * 100
        if summary["id_refa_total"]
        else 0.0
    )
    code_arret_cov = (
        (summary["code_arret_mapped"] / summary["code_arret_total"]) * 100
        if summary["code_arret_total"]
        else 0.0
    )

    report_lines = [
        "# IDFM Structure Report",
        "",
        f"- Timestamp (UTC): {datetime.now(timezone.utc).isoformat()}",
        f"- IDFM dir: {idfm_dir.name}",
        "",
        "## NB_FER columns (sample)",
        _format_cols(ferre_cols),
        "",
        "## NB_SURFACE columns (sample)",
        _format_cols(surf_cols),
        "",
        "## Station / Line Signals",
        "- Ferré (NB_FER): station-level columns include CODE_STIF_ARRET, ID_REFA_LDA, LIBELLE_ARRET.",
        "- Ferré (NB_FER): line/network columns include CODE_STIF_RES and CODE_STIF_TRNS.",
        "- Surface (NB_SURFACE): line-level columns include CODE_STIF_LIGNE, LIBELLE_LIGNE, ID_GROUPOFLINES.",
        "",
        "## Navitia stop_area coverage (Ferré)",
        f"- ID_REFA_LDA unique: {summary['id_refa_total']}",
        f"- ID_REFA_LDA mapped to stop_area: {summary['id_refa_mapped']} ({id_refa_cov:.2f}%)",
        f"- CODE_STIF_ARRET unique: {summary['code_arret_total']}",
        f"- CODE_STIF_ARRET mapped to stop_area: {summary['code_arret_mapped']} ({code_arret_cov:.2f}%)",
        "",
        f"- Coverage file: {out_csv.as_posix()}",
        "",
        "## Notes",
        "- Surface data is already at line level (CODE_STIF_LIGNE).",
        "- Ferré data is at station level; line reconstruction requires a stop_area → line mapping (not present in local cache).",
    ]

    out_md = PROCESSED_DIR / "idfm_structure_report.md"
    out_md.write_text("\n".join(report_lines) + "\n", encoding="utf-8")

    print(f"Wrote: {out_csv}")
    print(f"Wrote: {out_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
