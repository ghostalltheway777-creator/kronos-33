"""
Kronos Runner — lukker løkken: agenternes kode bliver FAKTISK kørt.

Forskellen mellem "ser rigtigt ud" og "ER rigtigt". I stedet for at lade en
anden agent læse koden og gætte om den virker, skriver vi den til en sandbox og
kører den rigtige værktøjskæde for hvert sprog:

  Python  py_compile + pytest
  JS      node --check + node --test
  TS      tsc --noEmit            (springes over hvis tsc ikke er installeret)
  Go      go vet + go test        (springes over hvis go ikke er installeret)
  Bash    bash -n

Manglende værktøj = "ikke kørt" (ikke en fejl) — vi blokerer aldrig fordi en
toolchain ikke er installeret. Resultatet (pass/fail + ægte fejlbesked) fodres
tilbage til underchefens redo-loop som GROUND TRUTH.

Multi-fil: én opgave kan producere flere filer. Vi matcher hver kodeblok til sin
fil via filnavn-hints (# sti / // sti / fence-info / overskrift), ellers efter
sprog/rækkefølge.

Bygger på den eksisterende sandbox: tools.write_file/run_command (level 2 =
spærret inde i projektmappen) og project.get_or_create.
"""
import re
import shutil
import time
from pathlib import Path
from dataclasses import dataclass, field

from . import tools
from .project import get_or_create

_FENCE = re.compile(r"```([^\n]*)\n(.*?)```", re.DOTALL)
_PATHISH = re.compile(r"([\w./\\-]+\.[A-Za-z]{1,6})")


# ── Sprog-konfiguration ──────────────────────────────────────────────────────
# tool = binær der skal være tilgængelig; syntax = kommando der tjekker én fil;
# test_cmd(test_files) = kommando der kører tests (None = sproget har ingen).
LANGS: dict[str, dict] = {
    ".py":  {"tool": "python", "label": "python",
             "syntax": lambda f: f'python -m py_compile "{f}"',
             "test_cmd": lambda tf: "python -m pytest -q"},
    ".js":  {"tool": "node", "label": "node",
             "syntax": lambda f: f'node --check "{f}"',
             "test_cmd": lambda tf: "node --test " + " ".join(f'"{x}"' for x in tf)},
    ".mjs": {"tool": "node", "label": "node",
             "syntax": lambda f: f'node --check "{f}"',
             "test_cmd": lambda tf: "node --test " + " ".join(f'"{x}"' for x in tf)},
    ".cjs": {"tool": "node", "label": "node",
             "syntax": lambda f: f'node --check "{f}"',
             "test_cmd": lambda tf: "node --test " + " ".join(f'"{x}"' for x in tf)},
    ".ts":  {"tool": "tsc", "label": "tsc",
             "syntax": lambda f: (f'tsc --noEmit "{f}"' if shutil.which("tsc")
                                   else f'npx --yes -p typescript tsc --noEmit "{f}"'),
             "test_cmd": None},
    ".go":  {"tool": "go", "label": "go",
             "syntax": lambda f: f'go vet "{f}"',
             "test_cmd": lambda tf: "go test ./..."},
    ".sh":  {"tool": "bash", "label": "bash",
             "syntax": lambda f: f'bash -n "{f}"',
             "test_cmd": None},
}


def _available(tool: str) -> bool:
    if tool == "python":
        return True  # vi kører selv på Python — altid til stede i shell'en
    if tool == "tsc":
        # tsc er sjældent globalt installeret — npx kan hente typescript on-demand
        return shutil.which("tsc") is not None or shutil.which("npx") is not None
    return shutil.which(tool) is not None


def _is_test_file(path: str) -> bool:
    return "test" in Path(path).name.lower()


# ── Kode-udtræk + filnavn-hints ──────────────────────────────────────────────
def _path_like(s: str) -> str:
    """Træk en sti/filnavn ud af en støjet streng (fjerner markdown/komment-tegn)."""
    if not s:
        return ""
    s = s.strip().strip("*`#/<!-").strip()
    m = _PATHISH.search(s)
    return m.group(1).replace("\\", "/") if m else ""


def _comment_path(line: str) -> str:
    line = (line or "").strip()
    if line[:2] in ("//", "/*", "<!", "--") or line[:1] in ("#", ";"):
        return _path_like(line)
    return ""


def _blocks_with_hints(text: str) -> list[dict]:
    """Alle kodeblokke som {lang, code, hint}. hint = gættet målfilnavn (kan være "")."""
    out = []
    for m in _FENCE.finditer(text or ""):
        info = m.group(1).strip()
        code = m.group(2).strip()
        lang = info.split(":")[0].split()[0].lower() if info else ""
        # 1) fence-info kan indeholde en sti (```python:src/foo.py eller ```js src/x.js)
        hint = _path_like(info)
        # 2) linjen lige før blokken (overskrift som **src/foo.py** eller `src/foo.py`)
        if not hint:
            pre = text[:m.start()].rstrip().splitlines()
            hint = _path_like(pre[-1]) if pre else ""
        # 3) komment på første kodelinje (# src/foo.py / // src/foo.py)
        if not hint and code:
            hint = _comment_path(code.splitlines()[0])
        out.append({"lang": lang, "code": code, "hint": hint})
    return out


def extract_code_blocks(text: str) -> list[tuple[str, str]]:
    return [(b["lang"], b["code"]) for b in _blocks_with_hints(text)]


def _lang_matches(block_lang: str, ext: str) -> bool:
    table = {".py": {"python", "py"}, ".js": {"javascript", "js", "node"},
             ".mjs": {"javascript", "js"}, ".cjs": {"javascript", "js"},
             ".ts": {"typescript", "ts"}, ".go": {"go", "golang"},
             ".sh": {"bash", "sh", "shell"}}
    return block_lang in table.get(ext, set())


def code_for_file(output: str, filename: str) -> str:
    """Bedste kode-uddrag for én fil (bruges ved enkelt-fil fallback)."""
    blocks = _blocks_with_hints(output)
    if not blocks:
        return (output or "").strip()
    ext = Path(filename).suffix.lower()
    matching = [b["code"] for b in blocks if _lang_matches(b["lang"], ext)]
    pool = matching or [b["code"] for b in blocks]
    return max(pool, key=len)


@dataclass
class ExecReport:
    passed: bool = False
    syntax_ok: bool = True
    tests_ran: bool = False
    tests_passed: bool = False
    detail: str = ""
    written: dict[str, list[str]] = field(default_factory=dict)   # item_id -> [paths]
    failures: dict[str, str] = field(default_factory=dict)        # item_id -> fejlbesked
    skipped: list[str] = field(default_factory=list)              # sprog sprunget over
    project_dir: str = ""


def _project_for(goal: str) -> Path:
    slug = re.sub(r"[^a-z0-9]+", "-", (goal or "kronos").lower()).strip("-")[:40] or "kronos"
    stamp = time.strftime("%Y%m%d_%H%M%S")
    return get_or_create(f"orchestra_{slug}_{stamp}")


# ── Materialisering (multi-fil) ──────────────────────────────────────────────
def _materialize_item(it, project_dir: Path) -> list[str]:
    files = [str(f) for f in (getattr(it, "files", None) or [])]
    output = getattr(it, "output", "") or getattr(getattr(it, "result", None), "content", "") or ""
    if not files:
        return []
    blocks = _blocks_with_hints(output)
    written: list[str] = []
    used: set[int] = set()

    def _write(f: str, code: str):
        if code.strip():
            r = tools.write_file(f, code, level=2, project_dir=project_dir)
            if r.success:
                written.append(f)

    if len(files) == 1 and len(blocks) <= 1:
        _write(files[0], code_for_file(output, files[0]))
        return written

    # 1) match pr. filnavn-hint
    for f in files:
        base = Path(f).name.lower()
        for i, b in enumerate(blocks):
            if i in used or not b["hint"]:
                continue
            if Path(b["hint"]).name.lower() == base or b["hint"].lower().endswith(base):
                _write(f, b["code"]); used.add(i); break

    # 2) resterende filer matches på sprog, derefter rækkefølge
    for f in files:
        if f in written:
            continue
        ext = Path(f).suffix.lower()
        cand = next((i for i, b in enumerate(blocks) if i not in used and _lang_matches(b["lang"], ext)), None)
        if cand is None:
            cand = next((i for i in range(len(blocks)) if i not in used), None)
        if cand is not None:
            _write(f, blocks[cand]["code"]); used.add(cand)

    # 3) intet matchede men der er output → læg bedste blok i første fil
    if not written:
        _write(files[0], code_for_file(output, files[0]))
    return written


def materialize(items: list, project_dir: Path) -> dict[str, list[str]]:
    written: dict[str, list[str]] = {}
    for it in items:
        paths = _materialize_item(it, project_dir)
        if paths:
            written[it.id] = paths
    return written


_IMPORT_ERR = re.compile(r"cannot import name '(\w+)' from '([\w.]+)'")
_ATTR_ERR = re.compile(r"module '([\w.]+)' has no attribute '(\w+)'")


def _module_to_file(module: str, file_to_item: dict[str, str]) -> str | None:
    """Find den skrevne fil der svarer til et dotted modulnavn (fx 'app.main' -> 'app/main.py')."""
    candidate = module.replace(".", "/") + ".py"
    for f in file_to_item:
        if f == candidate or f.replace("\\", "/") == candidate:
            return f
    return None


def _blame_missing_export(output: str, file_to_item: dict[str, str], rep: "ExecReport") -> None:
    """Cross-file ground truth: en ImportError/AttributeError der peger på et navn der
    mangler i et ANDET modul, retter sig ikke selv ved at redo'e testfilen — den fil
    der SKAL eksportere navnet skal også markeres til redo, ellers gentages fejlen
    runde efter runde uden at konvergere."""
    for name, module in _IMPORT_ERR.findall(output):
        f = _module_to_file(module, file_to_item)
        if f:
            iid = file_to_item[f]
            rep.failures[iid] = (
                f"Cross-file fejl: '{name}' importeres fra '{module}' ({f}) af en anden fil, "
                f"men findes ikke som et modul-niveau navn ved import (ImportError: cannot import "
                f"name '{name}' from '{module}'). En type-annotation som '{name}: NogetType' eller en "
                f"tildeling inde i en funktion (fx en startup-handler) tæller IKKE — '{name}' skal "
                f"være en rigtig modul-niveau binding (fx '{name} = ...') direkte i {f}."
            )
    for module, name in _ATTR_ERR.findall(output):
        f = _module_to_file(module, file_to_item)
        if f:
            iid = file_to_item[f]
            rep.failures[iid] = (
                f"Cross-file fejl: '{name}' bruges som et attribut på '{module}' ({f}) af en anden fil, "
                f"men findes ikke (AttributeError: module '{module}' has no attribute '{name}'). "
                f"Tilføj en rigtig modul-niveau binding '{name} = ...' i {f}."
            )


# ── Kørsel (multi-sprog) ─────────────────────────────────────────────────────
def run_checks(project_dir: Path, written: dict[str, list[str]]) -> ExecReport:
    rep = ExecReport(written=written, project_dir=str(project_dir))
    file_to_item = {f: iid for iid, paths in written.items() for f in paths}
    by_ext: dict[str, list[str]] = {}
    for f in file_to_item:
        ext = Path(f).suffix.lower()
        if ext in LANGS:
            by_ext.setdefault(ext, []).append(f)

    detail: list[str] = []
    syntax_ok = True
    tests_ran = False
    tests_passed_all = True

    for ext, files in by_ext.items():
        cfg = LANGS[ext]
        if not _available(cfg["tool"]):
            rep.skipped.append(f"{ext} ({cfg['tool']} ikke installeret)")
            continue

        # Syntaks-sandhed pr. fil
        lang_syntax_ok = True
        for f in files:
            r = tools.run_command(cfg["syntax"](f), cwd="", level=2, project_dir=project_dir)
            if not r.success:
                syntax_ok = lang_syntax_ok = False
                iid = file_to_item.get(f)
                if iid:
                    rep.failures[iid] = f"Syntaksfejl i {f}:\n{(r.error or r.output)[:500]}"
                detail.append(f"[{cfg['label']}] SYNTAKS {f}: ✗")

        # Opførsels-sandhed: kør tests hvis sproget har dem + syntaks er ok
        test_files = [f for f in files if _is_test_file(f)]
        if test_files and cfg["test_cmd"] and lang_syntax_ok:
            r = tools.run_command(cfg["test_cmd"](test_files), cwd="", level=2,
                                  project_dir=project_dir, timeout=120)
            tests_ran = True
            if not r.success:
                tests_passed_all = False
            detail.append(f"[{cfg['label']}] tests: {'✓ PASS' if r.success else '✗ FAIL'}\n{r.output[:1000]}")
            if not r.success:
                blamed = [f for f in test_files if Path(f).name in r.output] or test_files
                for f in blamed:
                    iid = file_to_item.get(f)
                    if iid and iid not in rep.failures:
                        rep.failures[iid] = f"Tests fejlede:\n{r.output[:500]}"
                _blame_missing_export(r.output, file_to_item, rep)

    rep.syntax_ok = syntax_ok
    rep.tests_ran = tests_ran
    rep.tests_passed = tests_passed_all if tests_ran else False
    if rep.skipped:
        detail.append("Sprunget over (værktøj mangler): " + ", ".join(rep.skipped))
    rep.detail = "\n\n".join(detail) if detail else "Ingen kørbare filer at eksekvere."
    rep.passed = syntax_ok and (not tests_ran or tests_passed_all)
    return rep


def verify(items: list, goal: str = "", project_dir: Path | None = None) -> ExecReport:
    """Skriv items' kode til sandbox og kør den rigtige værktøjskæde."""
    pdir = project_dir or _project_for(goal)
    written = materialize(items, pdir)
    if not written:
        return ExecReport(passed=True, detail="Ingen filer deklareret — intet at eksekvere.",
                          project_dir=str(pdir))
    return run_checks(pdir, written)
