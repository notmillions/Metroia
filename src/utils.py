import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from pathlib import Path
from dotenv import load_dotenv, dotenv_values

ROOT_DIR = Path(__file__).resolve().parents[1]
load_dotenv(dotenv_path=ROOT_DIR / ".env", override=True)




ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
CACHE_DIR = RAW_DIR / "_cache"


def load_env() -> None:
    env_path = ROOT / ".env"
    load_dotenv(dotenv_path=env_path, override=True)
    # Handle UTF-8 BOM in keys (Windows can add BOM to first key)
    values = dotenv_values(env_path)
    for k, v in values.items():
        if k and k.startswith("\ufeff"):
            os.environ[k.lstrip("\ufeff")] = v or ""


def env(name: str, default: Optional[str] = None) -> Optional[str]:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    return value


def ensure_dirs() -> None:
    for p in [DATA_DIR, RAW_DIR, PROCESSED_DIR, CACHE_DIR]:
        p.mkdir(parents=True, exist_ok=True)


def now_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")


def save_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def save_csv(path: Path, df) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)


def cache_get(cache_path: Path, ttl_hours: int) -> Optional[Any]:
    if not cache_path.exists():
        return None
    age_seconds = time.time() - cache_path.stat().st_mtime
    if age_seconds > ttl_hours * 3600:
        return None
    try:
        with cache_path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def cache_put(cache_path: Path, obj: Any) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with cache_path.open("w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


__all__ = [
    "load_env",
    "env",
    "ensure_dirs",
    "save_json",
    "save_csv",
    "cache_get",
    "cache_put",
    "now_stamp",
    "ROOT",
    "DATA_DIR",
    "RAW_DIR",
    "PROCESSED_DIR",
    "CACHE_DIR",
]
