"""
Kronos auth — login + brugeroprettelse med admin-godkendelse.
Første bruger der oprettes bliver automatisk admin (det er dig).
Alle efterfølgende skal godkendes af admin før de kan logge ind.
"""
import json
import hashlib
import secrets
import time
from pathlib import Path

USERS_FILE = Path(__file__).parent.parent / "users.json"
SESSIONS_FILE = Path(__file__).parent.parent / "sessions.json"
_ITERATIONS = 200_000

# token -> {"username": str, "created": float}
# Persisteres til disk så server-genstart ikke logger alle ud
_sessions: dict[str, dict] = {}
SESSION_TTL = 60 * 60 * 24 * 30  # 30 dage


def _load_sessions():
    global _sessions
    if SESSIONS_FILE.exists():
        try:
            data = json.loads(SESSIONS_FILE.read_text(encoding="utf-8"))
            now = time.time()
            _sessions = {t: s for t, s in data.items() if now - s.get("created", 0) < SESSION_TTL}
        except Exception:
            _sessions = {}


def _save_sessions():
    try:
        SESSIONS_FILE.write_text(json.dumps(_sessions), encoding="utf-8")
    except Exception:
        pass


_load_sessions()

# Brute force-beskyttelse — nødvendig når appen er offentligt tilgængelig
_failed: dict[str, list[float]] = {}
MAX_ATTEMPTS = 5
LOCKOUT_SECONDS = 600


def _load() -> dict:
    if USERS_FILE.exists():
        try:
            return json.loads(USERS_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {"users": {}}
    return {"users": {}}


def _save(data: dict):
    USERS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _hash(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), _ITERATIONS
    ).hex()


def has_users() -> bool:
    return bool(_load()["users"])


def register(username: str, password: str) -> dict:
    """Opret bruger. Første bruger bliver admin + godkendt. Resten afventer."""
    username = username.strip().lower()
    if not username or len(username) < 2:
        return {"ok": False, "error": "Brugernavn skal være mindst 2 tegn"}
    if len(password) < 6:
        return {"ok": False, "error": "Adgangskode skal være mindst 6 tegn"}

    data = _load()
    if username in data["users"]:
        return {"ok": False, "error": "Brugernavnet er taget"}

    first = not data["users"]
    salt = secrets.token_hex(16)
    data["users"][username] = {
        "salt": salt,
        "hash": _hash(password, salt),
        "role": "admin" if first else "user",
        "approved": first,
        "created": time.time(),
    }
    _save(data)
    if first:
        return {"ok": True, "approved": True, "role": "admin"}
    return {"ok": True, "approved": False, "role": "user"}


def login(username: str, password: str) -> dict:
    username = username.strip().lower()

    now = time.time()
    attempts = [t for t in _failed.get(username, []) if now - t < LOCKOUT_SECONDS]
    _failed[username] = attempts
    if len(attempts) >= MAX_ATTEMPTS:
        return {"ok": False, "error": "For mange forsøg — prøv igen om 10 minutter"}

    data = _load()
    user = data["users"].get(username)
    if not user or _hash(password, user["salt"]) != user["hash"]:
        _failed.setdefault(username, []).append(now)
        return {"ok": False, "error": "Forkert brugernavn eller adgangskode"}
    _failed.pop(username, None)
    if not user["approved"]:
        return {"ok": False, "error": "Din konto afventer godkendelse af admin"}

    token = secrets.token_urlsafe(32)
    _sessions[token] = {"username": username, "created": time.time()}
    _save_sessions()
    return {"ok": True, "token": token, "username": username, "role": user["role"]}


def check_token(token: str) -> dict | None:
    """Returnerer {username, role} hvis token er gyldig, ellers None."""
    s = _sessions.get(token or "")
    if not s:
        return None
    if time.time() - s["created"] > SESSION_TTL:
        del _sessions[token]
        return None
    user = _load()["users"].get(s["username"])
    if not user or not user["approved"]:
        return None
    return {"username": s["username"], "role": user["role"]}


def logout(token: str):
    _sessions.pop(token or "", None)
    _save_sessions()


def pending_users() -> list[dict]:
    data = _load()
    return [
        {"username": u, "created": meta["created"]}
        for u, meta in data["users"].items()
        if not meta["approved"]
    ]


def approve_user(username: str, approve: bool) -> dict:
    username = username.strip().lower()
    data = _load()
    if username not in data["users"]:
        return {"ok": False, "error": "Bruger findes ikke"}
    if approve:
        data["users"][username]["approved"] = True
    else:
        del data["users"][username]
    _save(data)
    return {"ok": True}
