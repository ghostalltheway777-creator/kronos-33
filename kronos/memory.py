"""
Shared memory — agenter kan læse og skrive delt kontekst på tværs af en session.
Bruges til at sende resultater videre uden at gentage tokens.
"""
import json
from pathlib import Path
from datetime import datetime

MEMORY_FILE = Path(__file__).parent.parent / ".kronos_memory.json"


def _load() -> dict:
    if MEMORY_FILE.exists():
        return json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
    return {"sessions": {}, "current": None}


def _save(data: dict) -> None:
    MEMORY_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def new_session(task: str) -> str:
    data = _load()
    session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    data["sessions"][session_id] = {"task": task, "results": {}, "files": []}
    data["current"] = session_id
    _save(data)
    return session_id


def store(session_id: str, key: str, value: str) -> None:
    data = _load()
    data["sessions"].setdefault(session_id, {}).setdefault("results", {})[key] = value
    _save(data)


def get(session_id: str, key: str) -> str | None:
    data = _load()
    return data["sessions"].get(session_id, {}).get("results", {}).get(key)


def summary(session_id: str, max_chars: int = 3000) -> str:
    """Kompakt sammenfatning af session — sendes som kontekst til agenter."""
    data = _load()
    session = data["sessions"].get(session_id, {})
    results = session.get("results", {})
    if not results:
        return ""
    parts = [f"Opgave: {session.get('task', '')}"]
    total = 0
    for key, val in results.items():
        chunk = f"\n[{key}]: {val[:500]}"
        if total + len(chunk) > max_chars:
            break
        parts.append(chunk)
        total += len(chunk)
    return "\n".join(parts)
