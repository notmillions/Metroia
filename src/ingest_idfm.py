"""
Ingest historical validations from IDFM Open Data.

This script talks to the IDFM Open Data side of the project for historized
datasets such as `histo-validations-reseau-ferre` and
`histo-validations-reseau-surface`.

Do not use `PRIM_NAVITIA_TOKEN` here.
If an API key is needed for IDFM Open Data, use `IDFM_API_KEY`.
"""

import json
import zipfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import pandas as pd
import requests

from utils import (
    CACHE_DIR,
    RAW_DIR,
    env,
    ensure_dirs,
    load_env,
    now_stamp,
    cache_get,
    cache_put,
    save_csv,
    save_json,
)


def _get_json(url: str, params: Dict[str, Any], cache_key: str, ttl_hours: int = 6) -> Dict[str, Any]:
    cache_path = CACHE_DIR / f"{cache_key}.json"
    cached = cache_get(cache_path, ttl_hours)
    if cached is not None:
        print(f"[IDFM] Cache hit for {cache_key}")
        return cached
    print(f"[IDFM] GET {url}")
    resp = requests.get(url, params=params, timeout=30)
    if resp.status_code >= 400:
        raise RuntimeError(f"IDFM HTTP {resp.status_code}: {resp.text[:300]}")
    data = resp.json()
    cache_put(cache_path, data)
    return data


def _iter_urls(obj: Any) -> Iterable[str]:
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _iter_urls(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _iter_urls(v)
    elif isinstance(obj, str):
        if obj.startswith("http://") or obj.startswith("https://"):
            yield obj


def _download_files(records: List[Dict[str, Any]], out_dir: Path) -> None:
    files_dir = out_dir / "files"
    files_dir.mkdir(parents=True, exist_ok=True)
    seen = set()

    def _is_zip(p: Path) -> bool:
        try:
            with p.open("rb") as f:
                return f.read(4) == b"PK\x03\x04"
        except Exception:
            return False

    for rec in records:
        for url in _iter_urls(rec):
            if url in seen:
                continue
            seen.add(url)
            name = url.split("/")[-1].split("?")[0]
            target = files_dir / name
            if target.exists():
                continue
            print(f"[IDFM] Download {url}")
            resp = requests.get(url, timeout=60)
            if resp.status_code >= 400:
                print(f"[IDFM] Skip {url} (HTTP {resp.status_code})")
                continue
            target.write_bytes(resp.content)
            if target.suffix.lower() == ".zip" or _is_zip(target):
                try:
                    with zipfile.ZipFile(target, "r") as zf:
                        zf.extractall(files_dir)
                except zipfile.BadZipFile:
                    print(f"[IDFM] Bad zip: {target}")


def _fetch_dataset(base: str, dataset_id: str, max_rows: Optional[int]) -> List[Dict[str, Any]]:
    limit = 100
    offset = 0
    records: List[Dict[str, Any]] = []

    while True:
        if max_rows and len(records) >= max_rows:
            break
        params = {"limit": limit, "offset": offset}
        data = _get_json(
            f"{base}/api/explore/v2.1/catalog/datasets/{dataset_id}/records",
            params,
            f"idfm_{dataset_id}_o{offset}",
        )
        chunk = data.get("records") or data.get("results") or []
        if not chunk:
            break
        records.extend(chunk)
        total_count = data.get("total_count") or data.get("total") or None
        if total_count is not None and len(records) >= int(total_count):
            break
        if len(chunk) < limit:
            break
        offset += limit

    return records


def ingest_idfm(max_rows: Optional[int] = None) -> Path:
    load_env()
    ensure_dirs()

    base = env("IDFM_ODATA_BASE", "https://data.iledefrance-mobilites.fr")
    dataset_id_env = env("IDFM_DATASET_ID", "")
    max_rows_env = env("IDFM_MAX_ROWS")
    if max_rows is None and max_rows_env:
        try:
            max_rows = int(max_rows_env)
        except ValueError:
            print("[IDFM] IDFM_MAX_ROWS is not an integer; ignoring")
    if not dataset_id_env:
        raise RuntimeError("IDFM_DATASET_ID is not set in .env")

    dataset_ids = [d.strip() for d in dataset_id_env.split(",") if d.strip()]

    stamp = now_stamp()
    out_dir = RAW_DIR / f"idfm_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)

    for dataset_id in dataset_ids:
        records = _fetch_dataset(base, dataset_id, max_rows)
        save_json(out_dir / f"{dataset_id}.json", records)
        if records:
            df = pd.json_normalize(records)
            save_csv(out_dir / f"{dataset_id}.csv", df)

        if dataset_id.startswith("histo-validations-reseau-"):
            _download_files(records, out_dir)

    print(f"[IDFM] Saved to {out_dir}")
    return out_dir


def main() -> None:
    try:
        ingest_idfm()
    except Exception as exc:
        print(f"[IDFM] Error: {exc}")
        raise


if __name__ == "__main__":
    main()
