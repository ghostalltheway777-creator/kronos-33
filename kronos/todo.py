"""
Persistent planning context — inspireret af Manus/OpenManus.
Gemmer en levende todo.md på disk der overlever sessions.
Agenter læser den i starten og opdaterer den løbende.
"""
from __future__ import annotations
import re
import time
from pathlib import Path
from dataclasses import dataclass, field
from typing import Literal

TODO_PATH = Path(__file__).parent.parent / ".kronos_todo.md"

Status = Literal["pending", "in_progress", "done", "failed", "cancelled"]

STATUS_ICON = {
    "pending":     "[ ]",
    "in_progress": "[~]",
    "done":        "[x]",
    "failed":      "[!]",
    "cancelled":   "[-]",
}
ICON_STATUS = {v: k for k, v in STATUS_ICON.items()}


@dataclass
class TodoItem:
    id: str
    task: str
    status: Status = "pending"
    agent: str = ""
    role: str = ""
    note: str = ""
    ts: float = field(default_factory=time.time)


def _load() -> list[TodoItem]:
    if not TODO_PATH.exists():
        return []
    items = []
    for line in TODO_PATH.read_text(encoding="utf-8").splitlines():
        m = re.match(
            r"^(\[.?\])\s+`([^`]+)`\s+(.*?)(?:\s+→\s+(\w+))?(?:\s+\[(\w+)\])?(?:\s+_(.*)_)?$",
            line.strip(),
        )
        if m:
            icon, tid, task, agent, role, note = m.groups()
            items.append(TodoItem(
                id=tid,
                task=task,
                status=ICON_STATUS.get(icon, "pending"),
                agent=agent or "",
                role=role or "",
                note=note or "",
            ))
    return items


def _save(items: list[TodoItem]) -> None:
    TODO_PATH.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Kronos — Persistent Planning Context",
        f"_Sidst opdateret: {time.strftime('%Y-%m-%d %H:%M:%S')}_\n",
    ]
    # Grupér efter status
    for status in ("in_progress", "pending", "done", "failed", "cancelled"):
        group = [i for i in items if i.status == status]
        if not group:
            continue
        labels = {"in_progress": "I gang", "pending": "Afventer",
                  "done": "Færdig", "failed": "Fejlet", "cancelled": "Annulleret"}
        lines.append(f"## {labels[status]}")
        for item in group:
            icon = STATUS_ICON[item.status]
            parts = [f"{icon} `{item.id}` {item.task}"]
            if item.agent:
                parts.append(f"→ {item.agent}")
            if item.role:
                parts.append(f"[{item.role}]")
            if item.note:
                parts.append(f"_{item.note}_")
            lines.append(" ".join(parts))
        lines.append("")
    TODO_PATH.write_text("\n".join(lines), encoding="utf-8")


# ── Public API ────────────────────────────────────────────────────────────────

def add(task: str, role: str = "general", task_id: str | None = None) -> TodoItem:
    """Tilføj en ny opgave til den persistente plan."""
    items = _load()
    if task_id is None:
        existing_ids = [i.id for i in items]
        n = 1
        while f"t{n}" in existing_ids:
            n += 1
        task_id = f"t{n}"
    item = TodoItem(id=task_id, task=task, role=role)
    items.append(item)
    _save(items)
    return item


def update(task_id: str, status: Status, agent: str = "", note: str = "") -> bool:
    """Opdater status på en opgave."""
    items = _load()
    for item in items:
        if item.id == task_id:
            item.status = status
            if agent:
                item.agent = agent
            if note:
                item.note = note
            _save(items)
            return True
    return False


def get_context() -> str:
    """Returner en kort tekstrepræsentation til agent-prompts."""
    items = _load()
    if not items:
        return ""
    active = [i for i in items if i.status in ("pending", "in_progress")]
    done   = [i for i in items if i.status == "done"]
    lines  = ["--- Persistent Planning Context ---"]
    if done:
        lines.append(f"Afsluttede opgaver: {len(done)}")
    if active:
        lines.append("Aktive/ventende opgaver:")
        for i in active[:10]:
            lines.append(f"  {STATUS_ICON[i.status]} [{i.id}] {i.task[:80]}")
    lines.append("---")
    return "\n".join(lines)


def start_session(top_level_task: str) -> None:
    """Registrer en ny top-level opgave og nulstil in_progress → pending."""
    items = _load()
    for item in items:
        if item.status == "in_progress":
            item.status = "pending"
    items.append(TodoItem(id=f"s{int(time.time())}", task=top_level_task, role="top"))
    _save(items)


def summary() -> str:
    """Kort overblik til brug i UI og logging."""
    items = _load()
    if not items:
        return "Ingen persistente opgaver"
    counts = {}
    for i in items:
        counts[i.status] = counts.get(i.status, 0) + 1
    parts = [f"{v} {k}" for k, v in counts.items()]
    return f"{len(items)} opgaver: {', '.join(parts)}"
