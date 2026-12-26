from email.mime import base
import json
from pathlib import Path
import token
from typing import Any, Dict, List, Optional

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


def _pick_coverage(coverages: List[Dict[str, Any]]) -> Optional[str]:
    if not coverages:
        return None
    keywords = ["ile", "idf", "paris", "ile-de-france", "ile de france"]
    for cov in coverages:
        name = str(cov.get("name", "")).lower()
        if any(k in name for k in keywords):
            return cov.get("id") or cov.get("name")
    return coverages[0].get("id") or coverages[0].get("name")


def _get_json(session: requests.Session, url: str, params: Dict[str, Any], cache_key: str, ttl_hours: int = 6) -> Dict[str, Any]:
    cache_path = CACHE_DIR / f"{cache_key}.json"
    cached = cache_get(cache_path, ttl_hours)
    if cached is not None:
        print(f"[Navitia] Cache hit for {cache_key}")
        return cached
    print(f"[Navitia] GET {url}")
    resp = session.get(url, params=params, timeout=30)
    if resp.status_code >= 400:
        raise RuntimeError(f"Navitia HTTP {resp.status_code}: {resp.text[:300]}")
    data = resp.json()
    cache_put(cache_path, data)
    return data


def _collect_all(session: requests.Session, base_url: str, endpoint: str, params: Dict[str, Any]) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    start_page = 0
    while True:
        paged = dict(params)
        paged["start_page"] = start_page
        data = _get_json(session, f"{base_url}/{endpoint}", paged, f"navitia_{endpoint}_p{start_page}")
        key = endpoint.split("?")[0]
        key = key.split("/")[-1]
        chunk = data.get(key, [])
        if not chunk:
            break
        items.extend(chunk)
        pagination = data.get("pagination", {})
        if pagination and pagination.get("items_on_page") and pagination.get("total_result") is not None:
            total = pagination.get("total_result", 0)
            items_on_page = pagination.get("items_on_page", len(chunk))
            if len(items) >= total:
                break
            start_page += 1
            continue
        if len(chunk) < params.get("count", 1000):
            break
        start_page += 1
    return items


def ingest_navitia() -> Path:
    load_env()
    ensure_dirs()

    token = env("PRIM_NAVITIA_TOKEN")
    base = env("NAVITIA_BASE", "https://prim.iledefrance-mobilites.fr/marketplace/v2/navitia")
    if not token:
        raise RuntimeError("PRIM_NAVITIA_TOKEN is not set in .env")

    session = requests.Session()
    # PRIM expects the API token in the HTTP header "apiKey"
    session.headers.update({"apiKey": token})

    use_prim = "prim.iledefrance-mobilites.fr/marketplace" in base
    if use_prim:
        coverage = env("NAVITIA_COVERAGE", "idfm")
    else:
        cov_data = _get_json(session, f"{base}/coverage", {}, "navitia_coverage", ttl_hours=24)
        coverages = cov_data.get("coverages", [])
        coverage = _pick_coverage(coverages)
        if not coverage:
            raise RuntimeError("No coverage found from Navitia")

    print(f"[Navitia] Using coverage: {coverage}")
    params = {"count": 1000}
    if use_prim:
        base_path = base
    else:
        base_path = f"{base}/coverage/{coverage}"
    lines = _collect_all(session, base_path, "lines", params)
    stop_areas = _collect_all(session, base_path, "stop_areas", params)
    stop_points = _collect_all(session, base_path, "stop_points", params)

    stamp = now_stamp()
    out_dir = RAW_DIR / f"navitia_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)

    save_json(out_dir / "lines.json", lines)
    save_json(out_dir / "stop_areas.json", stop_areas)
    save_json(out_dir / "stop_points.json", stop_points)

    if lines:
        save_csv(out_dir / "lines.csv", pd.json_normalize(lines))
    if stop_areas:
        save_csv(out_dir / "stop_areas.csv", pd.json_normalize(stop_areas))
    if stop_points:
        save_csv(out_dir / "stop_points.csv", pd.json_normalize(stop_points))

    print(f"[Navitia] Saved to {out_dir}")
    return out_dir


def main() -> None:
    try:
        ingest_navitia()
    except Exception as exc:
        print(f"[Navitia] Error: {exc}")
        raise


if __name__ == "__main__":
    main()


print("TOKEN loaded:", bool(token))
print("BASE:", base)
print("HEADERS:", list(requests.session.headers.keys()))