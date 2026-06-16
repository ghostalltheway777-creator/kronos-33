"""
Kronos Ledger — anti-kollision for parallelt arbejde.

To problemer når 25 agenter kører på én gang:
  1. DOBBELTARBEJDE  — to opgaver der reelt løser det samme.
  2. KOLLISION       — to agenter der redigerer samme fil samtidigt og
                       overskriver hinanden.

Ledger'en løser begge:
  • dedup()              fjerner opgaver med identisk (normaliseret) indhold.
  • serialize_conflicts()  kæder opgaver der rører SAMME fil sammen med
                           depends_on, så de aldrig havner i samme parallel-batch
                           (executor kører kun depends_on-frie opgaver samtidigt).
  • claim()/release()    runtime-lås på enkeltfiler (tråd-sikker), som en agent
                           kan tage før den skriver — backup hvis planen ikke
                           fangede overlappet.

Trådsikker: claims bruger en threading.Lock fordi executor offloader I/O til
tråde via asyncio.to_thread.
"""
import re
import threading
from dataclasses import dataclass, field


def normalize(task: str) -> str:
    """Reducér en opgavebeskrivelse til en sammenlignelig nøgle."""
    return re.sub(r"\s+", " ", task.strip().lower())


def dedup(items: list) -> tuple[list, list]:
    """Fjern opgaver med identisk normaliseret task.
    Antager hvert item har .id og .task. Returnerer (beholdte, fjernede)."""
    seen: dict[str, object] = {}
    kept, dropped = [], []
    for it in items:
        key = normalize(getattr(it, "task", ""))
        if key in seen:
            dropped.append(it)
        else:
            seen[key] = it
            kept.append(it)
    return kept, dropped


def _norm_file(path: str) -> str:
    return path.strip().replace("\\", "/").lower()


def serialize_conflicts(items: list) -> list:
    """Kæd opgaver der rører samme fil, så de ikke kører parallelt.

    Hvert item kan have .files (liste af stier) og .depends_on (liste af ids).
    For hver fil bruges items i deres nuværende rækkefølge: nr. 2 får depends_on
    nr. 1, nr. 3 får nr. 2 osv. — så de afvikles serielt, men uafhængige opgaver
    (ingen fælles fil) kører stadig fuldt parallelt. Returnerer samme liste
    (muteret in-place for nemheds skyld).
    """
    last_writer: dict[str, str] = {}
    for it in items:
        files = getattr(it, "files", None) or []
        deps = getattr(it, "depends_on", None)
        if deps is None:
            continue
        for f in files:
            key = _norm_file(f)
            prev = last_writer.get(key)
            if prev and prev != it.id and prev not in deps:
                deps.append(prev)
            last_writer[key] = it.id
    return items


@dataclass
class Ledger:
    """Runtime fil-låse. Én instans per kørsel (eller global singleton)."""
    _held: dict[str, str] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def claim(self, path: str, owner: str) -> bool:
        """Tag låsen på en fil. True hvis fri (eller allerede ejet af owner)."""
        key = _norm_file(path)
        with self._lock:
            cur = self._held.get(key)
            if cur is None or cur == owner:
                self._held[key] = owner
                return True
            return False

    def release(self, path: str, owner: str) -> None:
        key = _norm_file(path)
        with self._lock:
            if self._held.get(key) == owner:
                del self._held[key]

    def release_all(self, owner: str) -> None:
        with self._lock:
            for k in [k for k, v in self._held.items() if v == owner]:
                del self._held[k]

    def held_by(self, path: str) -> str | None:
        with self._lock:
            return self._held.get(_norm_file(path))


# Proces-global ledger — deles af alle samtidige opgaver/planer.
GLOBAL = Ledger()
