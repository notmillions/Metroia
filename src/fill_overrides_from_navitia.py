import csv
import os
import re
import time
from pathlib import Path

import requests
from dotenv import dotenv_values, load_dotenv

REFERENTIEL_PATH = Path("data/raw/_cache/referentiel_des_lignes.csv")
NAVITIA_LINES_DIR = Path("data/raw")

BASE_URL = os.environ.get(
    "NAVITIA_BASE",
    "https://prim.iledefrance-mobilites.fr/marketplace/v2/navitia",
)
COVERAGE = os.environ.get("NAVITIA_COVERAGE", "idfm")
USE_API = os.environ.get("USE_NAVITIA_API", "0").strip().lower() in {"1", "true", "yes"}

CODE_RE = re.compile(r"^[A-Z]+_(.+)$")


def normalize_code(line_id: str) -> str | None:
    m = CODE_RE.match(line_id or "")
    if not m:
        return None
    code = m.group(1).strip()
    if code.endswith(".0"):
        code = code[:-2]
    if code in {"", "-", "nan", "ND"}:
        return None
    return code


def _normalize_key(value: str) -> str:
    if value is None:
        return ""
    value = str(value).strip().upper()
    return re.sub(r"[^A-Z0-9]", "", value)


def _find_col(columns: list[str], patterns: list[str]) -> str | None:
    for pat in patterns:
        rx = re.compile(pat, re.IGNORECASE)
        for col in columns:
            if rx.search(col):
                return col
    return None


def _load_referentiel_index() -> tuple[dict[str, dict], dict[str, dict], dict[str, dict], str, str] | None:
    if not REFERENTIEL_PATH.exists():
        return None
    try:
        with REFERENTIEL_PATH.open(encoding="utf-8") as f:
            reader = csv.DictReader(f, delimiter=";")
            rows = list(reader)
    except Exception:
        return None
    if not rows:
        return None

    cols = list(rows[0].keys())
    id_col = _find_col(cols, [r"^ID[_ ]?Line$", r"ID[_ ]?Ligne", r"^ID.*Line", r"^ID.*Ligne"])
    short_col = _find_col(cols, [r"Short.*Name.*Line", r"ShortName", r"Code.*ligne"])
    name_col = _find_col(cols, [r"Name.*Line", r"Nom.*ligne", r"Libell.*ligne", r"Long.*Name"])
    if not id_col or not name_col:
        return None

    id_index: dict[str, dict] = {}
    short_index: dict[str, dict] = {}
    name_index: dict[str, dict] = {}
    for row in rows:
        id_norm = _normalize_key(row.get(id_col, ""))
        if id_norm:
            id_index.setdefault(id_norm, row)
        if short_col:
            short_norm = _normalize_key(row.get(short_col, ""))
            if short_norm:
                short_index.setdefault(short_norm, row)
        name_norm = _normalize_key(row.get(name_col, ""))
        if name_norm:
            name_index.setdefault(name_norm, row)

    return id_index, short_index, name_index, id_col, name_col


def _match_referentiel(code: str, ref: tuple[dict[str, dict], dict[str, dict], dict[str, dict], str, str]) -> dict | None:
    id_index, short_index, name_index, id_col, name_col = ref
    key = _normalize_key(code)
    row = None
    if re.fullmatch(r"C\d{5}", key):
        row = id_index.get(key)
    if row is None and key in short_index:
        row = short_index.get(key)
    if row is None and key in name_index:
        row = name_index.get(key)
    if row is None:
        return None
    id_val = str(row.get(id_col, "")).strip()
    navitia_id = f"line:IDFM:{id_val}" if id_val else ""
    navitia_name = str(row.get(name_col, "")).strip()
    return {"id": navitia_id, "name": navitia_name, "source": "referentiel"}


def _find_latest_navitia_lines() -> Path | None:
    if not NAVITIA_LINES_DIR.exists():
        return None
    candidates = []
    for path in NAVITIA_LINES_DIR.glob("navitia_*/lines.csv"):
        candidates.append(path)
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


def _load_navitia_lines_index() -> tuple[dict[str, dict], dict[str, dict]] | None:
    path = _find_latest_navitia_lines()
    if not path or not path.exists():
        return None
    try:
        with path.open(encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
    except Exception:
        return None
    if not rows:
        return None
    code_index: dict[str, dict] = {}
    name_index: dict[str, dict] = {}
    for row in rows:
        code = _normalize_key(row.get("code", ""))
        name = _normalize_key(row.get("name", ""))
        if code:
            code_index.setdefault(code, row)
        if name:
            name_index.setdefault(name, row)
    return code_index, name_index


def _match_navitia_lines(code: str, nav: tuple[dict[str, dict], dict[str, dict]]) -> dict | None:
    code_index, name_index = nav
    key = _normalize_key(code)
    row = code_index.get(key) or name_index.get(key)
    if not row:
        return None
    return {"id": row.get("id", ""), "name": row.get("name", ""), "source": "navitia_lines"}


def fetch_by_code(session: requests.Session, code: str, sleep_s: float = 0.4) -> dict | None:
    # Try pt_objects first, then fallback to /lines?q=... if pt_objects is not available on PRIM.
    base_url = BASE_URL.rstrip("/")
    use_prim = "prim.iledefrance-mobilites.fr/marketplace" in base_url.lower()
    base_path = base_url if use_prim else f"{base_url}/coverage/{COVERAGE}"

    def request_with_backoff(url: str, params: dict) -> requests.Response:
        backoff = 1.0
        for _ in range(6):
            r = session.get(url, params=params, timeout=20)
            if r.status_code == 429:
                retry_after = r.headers.get("Retry-After")
                wait_s = float(retry_after) if retry_after and retry_after.isdigit() else backoff
                time.sleep(wait_s)
                backoff = min(backoff * 2, 30.0)
                continue
            return r
        return r

    url = f"{base_path}/pt_objects"
    params = {"q": code, "type[]": "line", "disable_disruption": "true"}
    r = request_with_backoff(url, params)
    if r.status_code == 404:
        # Fallback for PRIM: /lines?q=...
        url = f"{base_path}/lines"
        params = {"q": code, "disable_disruption": "true"}
        r = request_with_backoff(url, params)
    if r.status_code == 400:
        return None
    r.raise_for_status()

    data = r.json()
    if "pt_objects" in data:
        pt_objects = data.get("pt_objects") or []
        if not pt_objects:
            return None
        for obj in pt_objects:
            if obj.get("embedded_type") != "line":
                continue
            line = obj.get("line") or {}
            if str(line.get("code")) == str(code):
                return {"id": line.get("id", ""), "name": line.get("name", ""), "source": "api"}
        for obj in pt_objects:
            if obj.get("embedded_type") == "line" and obj.get("line"):
                line = obj["line"]
                return {"id": line.get("id", ""), "name": line.get("name", ""), "source": "api"}
        return None

    lines = data.get("lines") or []
    if not lines:
        return None
    for line in lines:
        if str(line.get("code")) == str(code):
            return {"id": line.get("id", ""), "name": line.get("name", ""), "source": "api"}
    return {"id": lines[0].get("id", ""), "name": lines[0].get("name", ""), "source": "api"}


def main() -> int:
    base_dir = Path(__file__).resolve().parents[1]
    env_path = base_dir / ".env"
    load_dotenv(dotenv_path=env_path)
    token = os.environ.get("NAVITIA_TOKEN") or os.environ.get("PRIM_NAVITIA_TOKEN")
    if not token and env_path.exists():
        env_vals = dotenv_values(env_path, encoding="utf-8-sig")
        token = env_vals.get("NAVITIA_TOKEN") or env_vals.get("PRIM_NAVITIA_TOKEN")
    if not token:
        print("NAVITIA_TOKEN is missing in environment or .env")
        return 1

    overrides_path = Path("data/processed/line_id_overrides.csv")
    output_path = Path("data/processed/line_id_overrides.filled.csv")

    if not overrides_path.exists():
        print(f"Not found: {overrides_path}")
        return 1

    with overrides_path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    # Resume from previous filled file if present
    if output_path.exists():
        with output_path.open(newline="", encoding="utf-8") as f:
            filled_rows = {r["line_id"]: r for r in csv.DictReader(f)}
        for row in rows:
            prev = filled_rows.get(row.get("line_id", ""))
            if prev and prev.get("navitia_line_id"):
                row["navitia_line_id"] = prev.get("navitia_line_id", "")
                row["navitia_name"] = prev.get("navitia_name", "")
                if prev.get("match_source"):
                    row["match_source"] = prev.get("match_source", "")

    session = None
    if USE_API:
        session = requests.Session()
        session.headers.update({"apiKey": token})

    filled = 0
    skipped = 0

    cache: dict[str, dict | None] = {}
    total = len(rows)
    processed = 0
    def write_output() -> None:
        with output_path.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(
                f,
                fieldnames=["line_id", "navitia_line_id", "navitia_name", "match_source"],
            )
            w.writeheader()
            w.writerows(rows)

    ref_index = _load_referentiel_index()
    nav_lines_index = _load_navitia_lines_index()
    for row in rows:
        if row.get("navitia_line_id"):
            processed += 1
            continue
        line_id = row.get("line_id", "")
        code = normalize_code(line_id)
        if not code:
            skipped += 1
            processed += 1
            continue
        if code in cache:
            line = cache[code]
        else:
            # 1) API, 2) referentiel, 3) navitia lines.csv, else empty
            line = None
            if USE_API and session is not None:
                try:
                    line = fetch_by_code(session, code)
                except Exception as e:
                    line = None
                    print(f"ERROR {line_id}: {e}")
            if not line and ref_index:
                line = _match_referentiel(code, ref_index)
            if not line and nav_lines_index:
                line = _match_navitia_lines(code, nav_lines_index)
            if not line and USE_API and session is not None:
                try:
                    line = fetch_by_code(session, code)
                except Exception as e:
                    line = None
                    print(f"ERROR {line_id}: {e}")
            cache[code] = line
        if not line:
            processed += 1
            continue
        row["navitia_line_id"] = line.get("id", "")
        row["navitia_name"] = line.get("name", "")
        row["match_source"] = line.get("source", "")
        filled += 1
        processed += 1
        if processed % 10 == 0 or processed == total:
            print(f"Progress: {processed}/{total} (filled={filled}, skipped={skipped})")
            write_output()
        time.sleep(0.2)

    write_output()

    print(f"Filled: {filled}")
    print(f"Skipped (no code): {skipped}")
    print(f"Wrote: {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
