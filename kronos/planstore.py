"""
Kronos plan-persistering — gemmer den aktive plan og hver subtasks status til
disk, så et forbindelsestab eller en genstart IKKE betyder at arbejdet er tabt.

Når KRONOS åbnes igen kan den læse den gemte plan og fortsætte hvor den slap
i stedet for at planlægge forfra. KRONOS kører én opgave ad gangen
(task_running-flaget), så vi gemmer netop én aktiv plan i én JSON-fil.

Status pr. subtask: pending → in_progress → done | failed
"""
import json
import time
from pathlib import Path

_STATE_DIR = Path(__file__).resolve().parent.parent / ".kronos_state"
_ACTIVE = _STATE_DIR / "active_plan.json"


def _ensure_dir():
    _STATE_DIR.mkdir(exist_ok=True)


def save(task: str, level: int, subtasks: list, project: str = "") -> str:
    """Gem en ny plan. subtasks er Subtask-objekter (id, task, role, depends_on).
    Returnerer plan_id (tidsstempel-baseret)."""
    _ensure_dir()
    plan_id = f"plan-{int(time.time())}"
    data = {
        "plan_id": plan_id,
        "task": task,
        "level": level,
        "project": project,
        "created": time.time(),
        "updated": time.time(),
        "complete": False,
        "subtasks": [
            {
                "id": s.id,
                "task": s.task,
                "role": s.role,
                "depends_on": list(s.depends_on),
                "status": "pending",
                "agent": "",
                "content": "",
            }
            for s in subtasks
        ],
    }
    _ACTIVE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return plan_id


def _read() -> dict | None:
    if not _ACTIVE.exists():
        return None
    try:
        return json.loads(_ACTIVE.read_text(encoding="utf-8"))
    except Exception:
        return None


def update_status(subtask_id: str, status: str, agent: str = "", content: str = ""):
    """Opdater én subtasks status på disk — kaldes ved start og slut af hver subtask."""
    data = _read()
    if not data:
        return
    for s in data["subtasks"]:
        if s["id"] == subtask_id:
            s["status"] = status
            if agent:
                s["agent"] = agent
            if content:
                s["content"] = content[:4000]  # nok til kontekst, ikke kæmpe filer
            break
    data["updated"] = time.time()
    _ACTIVE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def mark_complete():
    data = _read()
    if not data:
        return
    data["complete"] = True
    data["updated"] = time.time()
    _ACTIVE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_active() -> dict | None:
    """Returnér en uafsluttet plan hvis der findes en — ellers None.
    Bruges ved opstart til at tilbyde at fortsætte i stedet for at planlægge forfra."""
    data = _read()
    if not data or data.get("complete"):
        return None
    pending = [s for s in data["subtasks"] if s["status"] in ("pending", "in_progress", "failed")]
    if not pending:
        return None
    return data


def clear():
    if _ACTIVE.exists():
        _ACTIVE.unlink()
