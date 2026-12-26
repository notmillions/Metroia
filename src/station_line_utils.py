import ast
import re
import zipfile
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

from utils import DATA_DIR, PROCESSED_DIR, RAW_DIR, load_env

INTERMEDIATE_DIR = DATA_DIR / "intermediate"

SOURCE_STOP_RE = re.compile(r"multimodalStopPlace:(\d+)")
STOP_AREA_ID_RE = re.compile(r"stop_area:IDFM:(\d+)")


def ensure_intermediate_dir() -> None:
    INTERMEDIATE_DIR.mkdir(parents=True, exist_ok=True)


def latest_dir(prefix: str) -> Optional[Path]:
    candidates = sorted([p for p in RAW_DIR.glob(f"{prefix}_*") if p.is_dir()])
    return candidates[-1] if candidates else None


def latest_navitia_dir() -> Optional[Path]:
    return latest_dir("navitia")


def latest_idfm_dir() -> Optional[Path]:
    return latest_dir("idfm")


def iter_zip_members(files_dir: Path, suffix: str) -> Iterable[Tuple[Path, str]]:
    for zip_path in files_dir.iterdir():
        if not zipfile.is_zipfile(zip_path):
            continue
        with zipfile.ZipFile(zip_path, "r") as archive:
            for name in archive.namelist():
                if name.upper().endswith(suffix.upper()):
                    yield zip_path, name


def detect_zip_member_encoding(zip_path: Path, member: str) -> str:
    with zipfile.ZipFile(zip_path, "r") as archive:
        with archive.open(member) as handle:
            sample = handle.read(4096)
    for encoding in ("utf-8", "latin-1"):
        try:
            sample.decode(encoding)
            return encoding
        except UnicodeDecodeError:
            continue
    return "latin-1"


def extract_station_id(stop_area_id: str, codes_field: str) -> Optional[str]:
    if isinstance(codes_field, str) and codes_field.strip():
        try:
            codes = ast.literal_eval(codes_field)
        except Exception:
            codes = []
        if isinstance(codes, list):
            for item in codes:
                if not isinstance(item, dict):
                    continue
                value = str(item.get("value", "")).strip()
                match = SOURCE_STOP_RE.search(value)
                if match:
                    return match.group(1)

    stop_area_match = STOP_AREA_ID_RE.search(str(stop_area_id))
    if stop_area_match:
        return stop_area_match.group(1)
    return None


def processed_path(name: str) -> Path:
    load_env()
    return PROCESSED_DIR / name
