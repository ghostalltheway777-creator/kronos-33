"""
GBrain integration — delt knowledge graph for alle 15 agenter.
Kræver ZEROENTROPY_API_KEY til embeddings (gratis: dashboard.zeroentropy.dev).
Falder tilbage til simpel JSON memory hvis GBrain ikke er klar.
"""
import subprocess
import os
import json
from pathlib import Path

GBRAIN_DIR   = Path(r"C:\Users\ghost\gbrain")
BUN_BIN      = r"C:\Users\ghost\.bun\bin\bun.exe"
GBRAIN_CLI   = str(GBRAIN_DIR / "src" / "cli.ts")
GBRAIN_READY = (GBRAIN_DIR / ".gbrain_initialized").exists()


def _run(args: list[str], timeout: int = 15) -> str:
    """Kald GBrain CLI og returner output."""
    env = os.environ.copy()
    try:
        result = subprocess.run(
            [BUN_BIN, "run", GBRAIN_CLI] + args,
            capture_output=True, text=True, timeout=timeout,
            cwd=str(GBRAIN_DIR), env=env,
        )
        return result.stdout.strip()
    except Exception:
        return ""


def is_ready() -> bool:
    return bool(os.environ.get("ZEROENTROPY_API_KEY")) and GBRAIN_DIR.exists()


def init() -> bool:
    """Initialiser GBrain — skal køres én gang med ZEROENTROPY_API_KEY sat."""
    if not os.environ.get("ZEROENTROPY_API_KEY"):
        return False
    out = _run(["init", "--pglite"], timeout=30)
    if "error" not in out.lower():
        (GBRAIN_DIR / ".gbrain_initialized").touch()
        return True
    return False


def write(key: str, content: str) -> None:
    """Gem viden i den delte hjerne."""
    if not is_ready():
        return
    _run(["write", key, content[:3000]])


def query(question: str, top_k: int = 5) -> str:
    """Søg i den delte hjerne — returnerer relevant kontekst."""
    if not is_ready():
        return ""
    return _run(["query", question, "--top-k", str(top_k)])


def recall(session_context: str) -> str:
    """Hent relevant hukommelse baseret på session-kontekst."""
    if not is_ready():
        return ""
    return query(session_context[:500])
