"""
Kronos svar-cache — samme spørgsmål to gange koster kun én gang.
Nøglen er hash af rolle + system + prompt, så selv små ændringer giver cache-miss.
"""
import json
import time
import hashlib
from pathlib import Path

CACHE_FILE = Path(__file__).parent.parent / ".kronos_cache.json"
TTL_SECONDS = 24 * 3600
MAX_ENTRIES = 200

_cache: dict | None = None


def _load() -> dict:
    global _cache
    if _cache is None:
        try:
            _cache = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        except Exception:
            _cache = {}
    return _cache


def _save():
    try:
        CACHE_FILE.write_text(json.dumps(_cache, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _key(role: str, system: str, task: str) -> str:
    return hashlib.sha256(f"{role}\x00{system}\x00{task}".encode("utf-8")).hexdigest()


def get(role: str, system: str, task: str) -> dict | None:
    """Returnerer {'content', 'name'} hvis der findes et friskt cachet svar."""
    c = _load()
    entry = c.get(_key(role, system, task))
    if entry and time.time() - entry.get("ts", 0) < TTL_SECONDS:
        return entry
    return None


def put(role: str, system: str, task: str, content: str, name: str):
    c = _load()
    c[_key(role, system, task)] = {"content": content, "name": name, "ts": time.time()}
    # Hold cachen lille: smid de ældste ud
    if len(c) > MAX_ENTRIES:
        for k in sorted(c, key=lambda k: c[k].get("ts", 0))[: len(c) - MAX_ENTRIES]:
            del c[k]
    _save()
