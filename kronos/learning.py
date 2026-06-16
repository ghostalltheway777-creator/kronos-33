"""
Kronos lærings-lag — systemet bliver klogere for hver opgave.

For hver (rolle, agent) husker vi hvor ofte agenten lykkes, og hvor hurtig den er.
Routeren bruger det til at foretrække de agenter der historisk har klaret en
given rolle bedst — i stedet for kun en fast prioritetsliste. Et virkelig
verdensklasse multi-agent system lærer af sin egen erfaring.

Persisteres til disk, så læringen overlever genstart.
"""
import json
import os
import time
from pathlib import Path

_STATE_DIR = Path(__file__).resolve().parent.parent / ".kronos_state"
_FILE = _STATE_DIR / "agent_learning.json"

# {role: {agent: {"ok": int, "fail": int, "latency": float(ema), "last": ts}}}
_stats: dict = {}
_loaded = False


def _load():
    global _stats, _loaded
    if _loaded:
        return
    _loaded = True
    try:
        if _FILE.exists():
            _stats = json.loads(_FILE.read_text(encoding="utf-8"))
    except Exception:
        # Beskadiget fil: gem den til side i stedet for stilt at smide al data,
        # så vi kan inspicere den senere — og start på en ren tavle.
        try:
            _FILE.replace(_FILE.with_suffix(".corrupt"))
        except Exception:
            pass
        _stats = {}


def _save():
    """Atomar skrivning: skriv til temp-fil i samme mappe og rename på plads.
    os.replace er atomisk på NTFS, så en samtidig skrivning aldrig kan efterlade
    en halvskrevet/korrupt JSON-fil (flere parallelle agenter kalder record())."""
    try:
        _STATE_DIR.mkdir(exist_ok=True)
        tmp = _FILE.with_suffix(f".tmp.{os.getpid()}")
        tmp.write_text(json.dumps(_stats, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, _FILE)
    except Exception:
        pass


def record(role: str, agent: str, success: bool, latency: float = 0.0):
    """Registrér resultatet af et agent-kald for en rolle."""
    _load()
    r = _stats.setdefault(role, {})
    a = r.setdefault(agent, {"ok": 0, "fail": 0, "latency": 0.0, "last": 0.0})
    if success:
        a["ok"] += 1
        if latency > 0:
            a["latency"] = latency if a["latency"] == 0 else 0.7 * a["latency"] + 0.3 * latency
    else:
        a["fail"] += 1
    a["last"] = time.time()
    _save()


def _score(stat: dict) -> float:
    """Højere = bedre. Vægter succesrate højest, latency som let tiebreaker.
    Få datapunkter trækkes mod neutral (0.5) så én tilfældig succes ikke dominerer."""
    n = stat["ok"] + stat["fail"]
    if n == 0:
        return 0.5
    # Laplace-udjævning: (ok+1)/(n+2) — undgår 0% / 100% på lille data
    rate = (stat["ok"] + 1) / (n + 2)
    lat = stat.get("latency", 0.0)
    lat_bonus = 0.0 if lat <= 0 else max(0.0, 0.1 * (1.0 - min(lat, 20.0) / 20.0))
    return rate + lat_bonus


def best_order(role: str, names: list[str]) -> list[str]:
    """Sortér kandidat-agentnavne efter historisk performance for rollen.
    Stabil: agenter uden data beholder deres indbyrdes rækkefølge (neutral score),
    så den eksisterende prioritetsliste stadig gælder hvor vi intet har lært endnu."""
    _load()
    r = _stats.get(role, {})
    indexed = list(enumerate(names))
    indexed.sort(key=lambda t: (-_score(r.get(t[1], {"ok": 0, "fail": 0})), t[0]))
    return [n for _, n in indexed]


def summary(role: str | None = None) -> dict:
    """Læringsdata til dashboard/inspektion."""
    _load()
    if role:
        return _stats.get(role, {})
    return _stats
