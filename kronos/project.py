"""Kronos projektmappe-styring."""
import shutil
from pathlib import Path

PROJECTS_ROOT = Path.home() / "kronos-projects"


def get_or_create(name: str) -> Path:
    PROJECTS_ROOT.mkdir(exist_ok=True)
    p = PROJECTS_ROOT / name
    p.mkdir(exist_ok=True)
    return p


def list_projects() -> list[dict]:
    if not PROJECTS_ROOT.exists():
        return []
    return [
        {"name": p.name, "path": str(p), "modified": p.stat().st_mtime}
        for p in sorted(PROJECTS_ROOT.iterdir())
        if p.is_dir()
    ]


def delete_project(name: str) -> bool:
    """Slet en projektmappe permanent. Returnerer False hvis den ikke findes."""
    p = (PROJECTS_ROOT / name).resolve()
    if PROJECTS_ROOT.resolve() not in p.parents or not p.is_dir():
        return False
    shutil.rmtree(p)
    return True
