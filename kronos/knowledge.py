"""
Kronos Knowledge Engine — projektindeks + fokuseret kontekstudtræk.
Svarer på "hvad er i dette projekt?" uden at læse hele filer.
Samme effekt som graphify i Claude Code: 80-90% token-besparelse.
"""
import ast
import json
import re
import hashlib
from pathlib import Path
from typing import Optional

INDEX_FILE = ".kronos/index.json"
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv",
             "dist", "build", ".kronos", ".next", "coverage"}
SKIP_EXT = {".pyc", ".pyo", ".map", ".lock", ".min.js", ".min.css",
            ".png", ".jpg", ".jpeg", ".gif", ".ico", ".woff", ".woff2",
            ".ttf", ".eot", ".svg", ".pdf", ".zip", ".tar", ".gz"}
TEXT_EXT = {".py", ".js", ".ts", ".tsx", ".jsx", ".html", ".css",
            ".json", ".md", ".txt", ".yaml", ".yml", ".toml", ".env",
            ".sh", ".ps1", ".sql", ".go", ".rs", ".java", ".c", ".cpp",
            ".h", ".cs", ".rb", ".php", ".swift", ".kt"}


# ── Extractors ─────────────────────────────────────────────────────────────

def _extract_python(src: str) -> dict:
    symbols = {"functions": [], "classes": [], "imports": [], "variables": []}
    try:
        tree = ast.parse(src)
        _fn_types = (ast.FunctionDef, ast.AsyncFunctionDef)
        for node in ast.walk(tree):
            if isinstance(node, _fn_types):
                if node.col_offset == 0:  # top-level only
                    doc = ast.get_docstring(node) or ""
                    symbols["functions"].append({
                        "name": node.name,
                        "line": node.lineno,
                        "doc": doc[:120],
                    })
            elif isinstance(node, ast.ClassDef):
                symbols["classes"].append({
                    "name": node.name,
                    "line": node.lineno,
                    "methods": [m.name for m in node.body
                                if isinstance(m, _fn_types)],
                })
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                if isinstance(node, ast.ImportFrom) and node.col_offset == 0:
                    symbols["imports"].append(f"from {node.module or '?'} import ...")
                elif isinstance(node, ast.Import) and node.col_offset == 0:
                    for alias in node.names:
                        symbols["imports"].append(f"import {alias.name}")
            elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.col_offset == 0:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for t in targets:
                    if isinstance(t, ast.Name) and node.value is not None:
                        try:
                            val = ast.unparse(node.value)
                        except Exception:
                            val = ""
                        symbols["variables"].append({
                            "name": t.id,
                            "line": node.lineno,
                            "value": val[:60],
                        })
    except SyntaxError:
        pass
    symbols["imports"] = list(dict.fromkeys(symbols["imports"]))[:20]
    symbols["variables"] = symbols["variables"][:30]
    return symbols


def _extract_js(src: str) -> dict:
    symbols = {"functions": [], "classes": [], "exports": []}
    for m in re.finditer(r'(?:export\s+)?(?:async\s+)?function\s+(\w+)', src):
        symbols["functions"].append({"name": m.group(1), "line": src[:m.start()].count('\n') + 1})
    for m in re.finditer(r'(?:export\s+)?class\s+(\w+)', src):
        symbols["classes"].append({"name": m.group(1), "line": src[:m.start()].count('\n') + 1})
    for m in re.finditer(r'export\s+(?:default\s+)?(?:const|let|function|class)\s+(\w+)', src):
        symbols["exports"].append(m.group(1))
    return symbols


def _extract_generic(src: str, ext: str) -> dict:
    lines = src.splitlines()
    # Find likely "definition" lines (functions, routes, classes)
    defs = []
    patterns = [
        r'^\s*(?:def |async def |class |func |fn |function |route |app\.\w+\()',
        r'^\s*(?:export |module\.exports|@\w+)',
    ]
    for i, line in enumerate(lines[:500], 1):
        for pat in patterns:
            if re.match(pat, line):
                defs.append({"line": i, "text": line.strip()[:100]})
                break
    return {"definitions": defs[:40]}


def _extract_symbols(path: Path, src: str) -> dict:
    ext = path.suffix.lower()
    if ext == ".py":
        return _extract_python(src)
    elif ext in {".js", ".ts", ".jsx", ".tsx"}:
        return _extract_js(src)
    else:
        return _extract_generic(src, ext)


# ── Indexer ────────────────────────────────────────────────────────────────

def _file_sig(path: Path) -> str:
    stat = path.stat()
    return f"{stat.st_size}-{stat.st_mtime_ns}"


def build_index(project_dir: Path, force: bool = False) -> dict:
    """
    Scan project_dir, extract symbols from each file, save to .kronos/index.json.
    Returns the index dict. Incremental: skips unchanged files.
    """
    kronos_dir = project_dir / ".kronos"
    kronos_dir.mkdir(exist_ok=True)
    index_path = project_dir / INDEX_FILE

    # Load existing index
    existing: dict = {}
    if index_path.exists() and not force:
        try:
            existing = json.loads(index_path.read_text(encoding="utf-8"))
        except Exception:
            existing = {}

    files: dict = existing.get("files", {})
    changed = 0

    for path in sorted(project_dir.rglob("*")):
        if path.is_dir():
            continue
        if any(s in path.parts for s in SKIP_DIRS):
            continue
        if path.suffix.lower() in SKIP_EXT:
            continue
        if path.suffix.lower() not in TEXT_EXT:
            continue

        rel = str(path.relative_to(project_dir)).replace("\\", "/")
        sig = _file_sig(path)

        # Skip if unchanged
        if rel in files and files[rel].get("sig") == sig and not force:
            continue

        try:
            src = path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue

        size = len(src)
        symbols = _extract_symbols(path, src)
        files[rel] = {
            "sig": sig,
            "size": size,
            "lines": src.count("\n") + 1,
            "ext": path.suffix.lower(),
            **symbols,
        }
        changed += 1

    # Remove deleted files
    existing_keys = list(files.keys())
    for rel in existing_keys:
        if not (project_dir / rel).exists():
            del files[rel]

    index = {"files": files, "project": project_dir.name, "changed": changed}
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    return index


def load_index(project_dir: Path) -> Optional[dict]:
    p = project_dir / INDEX_FILE
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


# ── Query / Summary ────────────────────────────────────────────────────────

def project_tree(project_dir: Path, max_files: int = 150) -> str:
    """Return compact file tree with sizes."""
    lines = [f"📁 {project_dir.name}/"]
    count = 0
    for path in sorted(project_dir.rglob("*")):
        if any(s in path.parts for s in SKIP_DIRS):
            continue
        if path.suffix.lower() in SKIP_EXT:
            continue
        rel = path.relative_to(project_dir)
        depth = len(rel.parts) - 1
        indent = "  " * depth
        if path.is_dir():
            lines.append(f"{indent}📂 {path.name}/")
        else:
            size = path.stat().st_size
            sz = f"{size//1024}K" if size > 1024 else f"{size}B"
            lines.append(f"{indent}📄 {path.name} ({sz})")
            count += 1
            if count >= max_files:
                lines.append("  ... (afkortet)")
                break
    return "\n".join(lines)


def project_summary(project_dir: Path) -> str:
    """Compact project overview: tree + key symbols. Token-effektiv."""
    index = load_index(project_dir)
    if not index:
        index = build_index(project_dir)

    files = index.get("files", {})
    if not files:
        return f"Tomt projekt: {project_dir.name}"

    parts = [f"=== {project_dir.name} ===", f"{len(files)} filer\n"]

    # Group by extension
    by_ext: dict[str, list] = {}
    for rel, meta in files.items():
        ext = meta.get("ext", "")
        by_ext.setdefault(ext, []).append((rel, meta))

    for ext in sorted(by_ext):
        group = by_ext[ext]
        parts.append(f"--- {ext or 'ingen'} ({len(group)} filer) ---")
        for rel, meta in group[:20]:
            line = f"  {rel}"
            fns = meta.get("functions", [])
            cls = meta.get("classes", [])
            defs = meta.get("definitions", [])
            if fns:
                names = ", ".join(f["name"] for f in fns[:6])
                line += f"\n    fn: {names}"
            if cls:
                names = ", ".join(c["name"] for c in cls[:4])
                line += f"\n    class: {names}"
            varz = meta.get("variables", [])
            if varz:
                names = ", ".join(v["name"] for v in varz[:8])
                line += f"\n    var: {names}"
            if defs and not fns and not cls:
                texts = " | ".join(d["text"][:40] for d in defs[:3])
                line += f"\n    → {texts}"
            parts.append(line)

    return "\n".join(parts)


def search_code(project_dir: Path, query: str, max_results: int = 30) -> str:
    """
    Søg efter query i projektfiler — returnerer matchende linjer med kontekst.
    Bruges i stedet for at læse hele filer.
    """
    query_lower = query.lower()
    results = []

    for path in sorted(project_dir.rglob("*")):
        if path.is_dir():
            continue
        if any(s in path.parts for s in SKIP_DIRS):
            continue
        if path.suffix.lower() not in TEXT_EXT:
            continue

        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except Exception:
            continue

        rel = str(path.relative_to(project_dir)).replace("\\", "/")
        for i, line in enumerate(lines, 1):
            if query_lower in line.lower():
                ctx_start = max(0, i - 2)
                ctx_end = min(len(lines), i + 3)
                snippet = "\n".join(
                    f"{'→' if j == i-1 else ' '} {j+1}: {lines[j]}"
                    for j in range(ctx_start, ctx_end)
                )
                results.append(f"[{rel}:{i}]\n{snippet}")
                if len(results) >= max_results:
                    break
        if len(results) >= max_results:
            break

    if not results:
        return f"Ingen resultater for: {query}"
    return f"Søgeresultater for '{query}' ({len(results)} fund):\n\n" + "\n\n".join(results)
