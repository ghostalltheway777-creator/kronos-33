"""
Globale Kronos-indstillinger — f.eks. hastigheds-tilstand (hvor tunge modeller
bruges, og hvor ofte planneren deler opgaver op). Persisteres til settings.json.
"""
import json
from pathlib import Path

SETTINGS_FILE = Path(__file__).parent.parent / "settings.json"
VALID_MODES = ("fast", "normal", "heavy")
DEFAULT_MODE = "normal"

_cache: dict | None = None


def _load() -> dict:
    global _cache
    if _cache is not None:
        return _cache
    try:
        _cache = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except Exception:
        _cache = {}
    return _cache


def get_mode() -> str:
    mode = _load().get("mode", DEFAULT_MODE)
    return mode if mode in VALID_MODES else DEFAULT_MODE


def set_mode(mode: str) -> dict:
    if mode not in VALID_MODES:
        return {"ok": False, "error": f"Ugyldig mode: {mode}"}
    global _cache
    _cache = {"mode": mode}
    SETTINGS_FILE.write_text(json.dumps(_cache), encoding="utf-8")
    return {"ok": True, "mode": mode}
