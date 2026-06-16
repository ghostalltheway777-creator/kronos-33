"""
Kronos execution tools — fil- og kommandoadgang med niveau-håndhævelse.
Level 2: kun inden for projektmappe. Level 3: fuld adgang.
"""
import subprocess
from dataclasses import dataclass
from pathlib import Path
from .knowledge import (
    build_index, project_summary, search_code,
    project_tree, load_index,
)

PROJECTS_ROOT = Path.home() / "kronos-projects"


@dataclass
class ToolResult:
    success: bool
    output: str
    error: str = ""


def _resolve(path: str, level: int, project_dir: Path):
    p = Path(path)
    if not p.is_absolute():
        p = project_dir / p
    p = p.resolve()
    if level == 2:
        try:
            p.relative_to(project_dir.resolve())
        except ValueError:
            return None, f"Level 2: sti skal være inden for {project_dir.name}/"
    return p, ""


def write_file(path: str, content: str, level: int, project_dir: Path) -> ToolResult:
    resolved, err = _resolve(path, level, project_dir)
    if err:
        return ToolResult(False, "", err)
    try:
        resolved.parent.mkdir(parents=True, exist_ok=True)
        resolved.write_text(content, encoding="utf-8")
        return ToolResult(True, f"Skrev {resolved.relative_to(project_dir) if level == 2 else resolved}")
    except Exception as e:
        return ToolResult(False, "", str(e))


def edit_file(path: str, old_string: str, new_string: str, level: int,
              project_dir: Path, replace_all: bool = False) -> ToolResult:
    """Søg/erstat i en fil — langt hurtigere og billigere end at omskrive hele filen."""
    resolved, err = _resolve(path, level, project_dir)
    if err:
        return ToolResult(False, "", err)
    if not old_string:
        return ToolResult(False, "", "old_string må ikke være tom")
    try:
        text = resolved.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ToolResult(False, "", f"{path} findes ikke — brug write_file til nye filer")
    except Exception as e:
        return ToolResult(False, "", str(e))
    count = text.count(old_string)
    if count == 0:
        return ToolResult(False, "", f"old_string blev ikke fundet i {path} — den skal matche PRÆCIST (inkl. indrykning og linjeskift)")
    if count > 1 and not replace_all:
        return ToolResult(False, "", f"old_string findes {count} steder i {path} — gør den mere unik, eller sæt \"replace_all\": true")
    try:
        text = text.replace(old_string, new_string) if replace_all else text.replace(old_string, new_string, 1)
        resolved.write_text(text, encoding="utf-8")
        rel = resolved.relative_to(project_dir) if level == 2 else resolved
        return ToolResult(True, f"Rettede {rel} ({count} sted{'er' if count > 1 else ''})")
    except Exception as e:
        return ToolResult(False, "", str(e))


def read_file(path: str, level: int, project_dir: Path) -> ToolResult:
    resolved, err = _resolve(path, level, project_dir)
    if err:
        return ToolResult(False, "", err)
    try:
        return ToolResult(True, resolved.read_text(encoding="utf-8"))
    except Exception as e:
        return ToolResult(False, "", str(e))


def run_command(cmd: str, cwd: str, level: int, project_dir: Path, timeout: int = 120) -> ToolResult:
    work_dir = Path(cwd) if cwd else project_dir
    if not work_dir.is_absolute():
        work_dir = project_dir / work_dir
    work_dir = work_dir.resolve()
    if level == 2:
        try:
            work_dir.relative_to(project_dir.resolve())
        except ValueError:
            return ToolResult(False, "", f"Level 2: cwd skal være inden for {project_dir.name}/")
    try:
        r = subprocess.run(
            cmd, shell=True, cwd=str(work_dir),
            capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace"
        )
        out = r.stdout
        if r.stderr:
            out += f"\n[stderr]\n{r.stderr}"
        return ToolResult(r.returncode == 0, out[:4000], r.stderr[:1000] if r.returncode != 0 else "")
    except subprocess.TimeoutExpired:
        return ToolResult(False, "", f"Timeout efter {timeout}s")
    except Exception as e:
        return ToolResult(False, "", str(e))


def list_files(path: str, level: int, project_dir: Path) -> ToolResult:
    resolved, err = _resolve(path or ".", level, project_dir)
    if err:
        return ToolResult(False, "", err)
    try:
        skip = {".git", "__pycache__", "node_modules", ".venv", "venv", "dist", "build"}
        lines = []
        for f in sorted(resolved.rglob("*")):
            if any(s in f.parts for s in skip):
                continue
            rel = f.relative_to(resolved)
            prefix = "📁 " if f.is_dir() else "📄 "
            lines.append(prefix + str(rel))
        return ToolResult(True, "\n".join(lines[:300]))
    except Exception as e:
        return ToolResult(False, "", str(e))


def search_code_tool(query: str, level: int, project_dir: Path) -> ToolResult:
    try:
        out = search_code(project_dir, query, max_results=25)
        return ToolResult(True, out)
    except Exception as e:
        return ToolResult(False, "", str(e))


def project_summary_tool(project_dir: Path) -> ToolResult:
    try:
        out = project_summary(project_dir)
        return ToolResult(True, out)
    except Exception as e:
        return ToolResult(False, "", str(e))


def project_tree_tool(project_dir: Path) -> ToolResult:
    try:
        out = project_tree(project_dir)
        return ToolResult(True, out)
    except Exception as e:
        return ToolResult(False, "", str(e))


def reindex_tool(project_dir: Path) -> ToolResult:
    try:
        idx = build_index(project_dir, force=True)
        n = len(idx.get("files", {}))
        return ToolResult(True, f"Indeks bygget: {n} filer")
    except Exception as e:
        return ToolResult(False, "", str(e))


def execute_tool(call: dict, level: int, project_dir: Path) -> str:
    action = call.get("action", "")
    if action == "write_file":
        r = write_file(call.get("path", ""), call.get("content", ""), level, project_dir)
    elif action == "edit_file":
        r = edit_file(call.get("path", ""), call.get("old_string", ""),
                      call.get("new_string", ""), level, project_dir,
                      bool(call.get("replace_all", False)))
    elif action == "read_file":
        r = read_file(call.get("path", ""), level, project_dir)
    elif action == "run_command":
        r = run_command(call.get("cmd", ""), call.get("cwd", ""), level, project_dir)
    elif action == "list_files":
        r = list_files(call.get("path", "."), level, project_dir)
    elif action == "search_code":
        r = search_code_tool(call.get("query", ""), level, project_dir)
    elif action == "project_summary":
        r = project_summary_tool(project_dir)
    elif action == "project_tree":
        r = project_tree_tool(project_dir)
    elif action == "reindex":
        r = reindex_tool(project_dir)
    elif action == "web_search":
        from .web import web_search
        r = ToolResult(True, web_search(call.get("query", "")))
    elif action == "fetch_page":
        from .web import fetch_page
        r = ToolResult(True, fetch_page(call.get("url", "")))
    else:
        return f"[ukendt action: {action}]"
    icon = "✓" if r.success else "✗"
    body = r.output if r.success else r.error
    # read_file får mere plads — agenten skal kunne se nok af filen til at lave præcise edits
    limit = 8000 if action == "read_file" else 3000
    return f"[{action}] {icon}\n{body[:limit]}" if body else f"[{action}] {icon}"
