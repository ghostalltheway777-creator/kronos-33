import os
from pathlib import Path

SUPPORTED = {".pdf", ".docx", ".xlsx", ".pptx", ".html", ".csv", ".jpg", ".jpeg", ".png"}


def to_markdown(path: str) -> str:
    """Konverter fil til markdown med MarkItDown — sparer op til 75% tokens."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Fil ikke fundet: {path}")
    if p.suffix.lower() not in SUPPORTED:
        return p.read_text(encoding="utf-8", errors="ignore")
    try:
        from markitdown import MarkItDown
        md = MarkItDown()
        result = md.convert(str(p))
        return result.text_content
    except ImportError:
        raise RuntimeError("markitdown ikke installeret: pip install markitdown")


def inject_files(task: str, file_paths: list[str]) -> str:
    """Tilføj filindhold til en task-prompt som markdown."""
    if not file_paths:
        return task
    parts = [task, "\n\n--- Vedhæftede filer ---"]
    for path in file_paths:
        try:
            content = to_markdown(path)
            parts.append(f"\n### {Path(path).name}\n{content}")
        except Exception as e:
            parts.append(f"\n### {Path(path).name}\n[Fejl: {e}]")
    return "\n".join(parts)
