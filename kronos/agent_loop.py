"""
Kronos autonomt eksekverings-loop.
Agenten kalder tools, vi eksekverer dem, sender resultater tilbage — gentager til DONE.
"""
import re
import json
import asyncio
import subprocess
from pathlib import Path
from typing import Callable, Awaitable
from .agent import AgentResult
from .router import route
from .tools import execute_tool
from .knowledge import build_index, project_summary

TOOL_SYSTEM = """Du kører i autonomt eksekverings-mode. Du skriver kode, kører kommandoer og bygger projekter selvstændigt.

KNOWLEDGE TOOLS — brug disse FØR du læser filer (sparer 80% tokens):
```tool
{"action": "project_summary"}
```
```tool
{"action": "search_code", "query": "authentication"}
```
```tool
{"action": "project_tree"}
```
```tool
{"action": "reindex"}
```

WEB TOOLS — gratis internetadgang (docs, fejlløsninger, aktuel viden):
```tool
{"action": "web_search", "query": "fastapi websocket reconnect best practice"}
```
```tool
{"action": "fetch_page", "url": "https://docs.example.com/api"}
```

FILE/COMMAND TOOLS:
```tool
{"action": "edit_file", "path": "src/main.py", "old_string": "gammel kode præcist som i filen", "new_string": "ny kode"}
```
```tool
{"action": "write_file", "path": "src/main.py", "content": "# komplet kode\\n..."}
```
```tool
{"action": "run_command", "cmd": "pip install fastapi uvicorn", "cwd": "."}
```
```tool
{"action": "read_file", "path": "src/main.py"}
```
```tool
{"action": "list_files", "path": "."}
```

ARBEJDSFLOW:
1. Start med project_summary for at forstå eksisterende kode (0 fil-læsninger nødvendige)
2. Brug search_code til at finde specifik kode i stedet for at læse hele filer
3. RET eksisterende filer med edit_file (old_string skal matche PRÆCIST — inkl. indrykning).
   Brug KUN write_file til nye filer eller totale omskrivninger — edit_file er 10-50x hurtigere
4. TEST ALTID dit arbejde: kør koden/testene med run_command og ret fejl, FØR du siger DONE.
   Kode der aldrig er kørt, er ikke færdig kode.
5. Afslut med: DONE: [præcis hvad der er bygget — og hvordan det blev testet]

REGLER:
- Skriv KOMPLET kode — ingen placeholders, ingen "..."
- Installer dependencies med run_command inden du bruger dem
- Fortsæt uden at spørge om tilladelse
"""

# ── Kontekst-styring ──────────────────────────────────────────────────────────
# Historikken vokser ellers ubegrænset: iteration 20 ville sende alt fra 1-19
# igen. Vi beholder opgaven + de seneste runder fulde og komprimerer resten.
KEEP_RECENT = 8          # seneste poster der beholdes i fuld længde
OLD_ENTRY_MAX = 400      # ældre poster klippes til dette antal tegn


def _build_prompt(history: list[str]) -> str:
    if len(history) <= 1 + KEEP_RECENT:
        return "\n\n---\n\n".join(history)
    head = history[0]  # opgave + projektoversigt — altid med
    old = [h[:OLD_ENTRY_MAX] + "\n[…forkortet]" if len(h) > OLD_ENTRY_MAX else h
           for h in history[1:-KEEP_RECENT]]
    recent = history[-KEEP_RECENT:]
    return "\n\n---\n\n".join([head, *old, *recent])


# ── Menneskelæsbare statuser ──────────────────────────────────────────────────
def status_for(call: dict) -> str:
    """Kort dansk status for et tool-kald — vises live i UI'et."""
    a = call.get("action", "")
    if a == "write_file":
        return f"✏️ Skriver {call.get('path', '?')}"
    if a == "edit_file":
        return f"🔧 Retter {call.get('path', '?')}"
    if a == "read_file":
        return f"📖 Læser {call.get('path', '?')}"
    if a == "run_command":
        return f"▶️ Kører: {call.get('cmd', '?')[:70]}"
    if a == "list_files":
        return "📂 Kigger filerne igennem"
    if a == "search_code":
        return f"🔍 Søger i koden efter \"{call.get('query', '?')[:40]}\""
    if a == "project_summary":
        return "🧠 Danner overblik over projektet"
    if a == "project_tree":
        return "🌳 Ser på projektstrukturen"
    if a == "reindex":
        return "🗂️ Genindekserer projektet"
    if a == "web_search":
        return f"🌐 Søger på nettet: \"{call.get('query', '?')[:40]}\""
    if a == "fetch_page":
        return f"🌐 Henter {call.get('url', '?')[:50]}"
    return f"⚙️ {a}"


# ── Git-checkpoints ───────────────────────────────────────────────────────────
MUTATING = {"write_file", "edit_file", "run_command"}


def _git(project_dir: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(project_dir), *args],
        capture_output=True, text=True, timeout=30, encoding="utf-8", errors="replace",
    )


def _git_checkpoint(project_dir: Path, label: str) -> str:
    """Commit alle ændringer som et checkpoint. Returnerer kort hash eller ''."""
    try:
        if not (project_dir / ".git").exists():
            _git(project_dir, "init")
            _git(project_dir, "config", "user.email", "kronos@local")
            _git(project_dir, "config", "user.name", "Kronos")
        _git(project_dir, "add", "-A")
        r = _git(project_dir, "commit", "-m", f"Kronos checkpoint: {label[:80]}")
        if r.returncode != 0:
            return ""  # intet at committe
        h = _git(project_dir, "rev-parse", "--short", "HEAD")
        return h.stdout.strip()
    except Exception:
        return ""


async def run_loop(
    task: str,
    role: str,
    level: int,
    project_dir: Path,
    system: str = "",
    max_iterations: int = 25,
    on_tool: Callable[[str, str], Awaitable[None]] | None = None,
    on_status: Callable[[str], Awaitable[None]] | None = None,
    on_token: Callable[[str], Awaitable[None]] | None = None,
) -> AgentResult:
    """
    Agentic loop: call agent → parse tools → execute → feed back → repeat.
    on_tool(action, result): callback med rå tool-output.
    on_status(msg): korte danske statuser til UI'et ("✏️ Skriver app.py").
    on_token(delta): streaming af agentens tekst, token for token.
    """
    combined_system = TOOL_SYSTEM + ("\n\n" + system if system else "")
    history: list[str] = []
    all_responses: list[str] = []

    async def say(msg: str):
        if on_status:
            try:
                await on_status(msg)
            except Exception:
                pass

    # Auto-indeks + summary — agenter starter informerede, ikke blinde
    try:
        idx = await asyncio.to_thread(build_index, project_dir)
        n_files = len(idx.get("files", {}))
        if n_files > 0:
            summary = await asyncio.to_thread(project_summary, project_dir)
            history.append(
                f"Opgave:\n{task}\n\n"
                f"Projektmappe: {project_dir}\n\n"
                f"[PROJEKT OVERSIGT — {n_files} filer indekseret]\n{summary[:3000]}"
            )
        else:
            history.append(f"Opgave:\n{task}\n\nProjektmappe: {project_dir} (tom — du starter fra bunden)")
    except Exception:
        history.append(f"Opgave:\n{task}\n\nProjektmappe: {project_dir}")

    wrote_code = False       # har agenten ændret filer?
    ran_command = False      # har agenten kørt/testet noget?
    last_cmd_output = ""     # output fra SENESTE run_command — bruges til DONE-gate
    test_nudges = 0          # antal gange DONE er afvist pga. manglende/fejlende test
    last_sig = ""            # signatur af forrige iterations tool-kald
    repeat_count = 0         # antal identiske gentagelser i træk
    result = None            # så fall-through-return ikke crasher hvis loopet aldrig kører

    for iteration in range(max_iterations):
        prompt = _build_prompt(history)
        await say("🤔 Tænker over næste skridt..." if iteration else "🤔 Lægger en plan...")
        result = await route(prompt, role, combined_system, verify_result=False, on_token=on_token)

        if not result.success:
            await say(f"❌ Agent-fejl: {(result.error or 'ukendt')[:80]}")
            return result

        response = result.content
        all_responses.append(response)
        history.append(f"[Agent iteration {iteration + 1}]:\n{response}")

        # Færdig?
        if re.search(r'\bDONE\s*:', response, re.IGNORECASE):
            # ── Hærdet selv-test-gate ────────────────────────────────────────
            # KRONOS må ALDRIG sige DONE på kode der (a) aldrig er kørt, eller
            # (b) hvis SENESTE kørsel stadig viser fejl. Det er præcis det der gav
            # falsk "serveren virker" trods "ERROR: Couldn't import module".
            if wrote_code:
                fail = _output_failed(last_cmd_output)
                if not ran_command:
                    reason = ("Du har skrevet kode men ALDRIG kørt den. Kør koden/testene "
                              "med run_command, ret eventuelle fejl, og sig først derefter DONE.")
                elif fail:
                    reason = ("Din SENESTE kørsel viser stadig en fejl:\n"
                              f"--- {fail} ---\n"
                              "Det er IKKE færdigt. Ret den konkrete fejl, kør igen, og sig "
                              "kun DONE når kørslen er ren (fx 'Application startup complete' / "
                              "tests bestået / ingen traceback).")
                else:
                    reason = None

                if reason is not None:
                    if test_nudges < 4:
                        test_nudges += 1
                        await say("🧪 Afviser DONE — koden er ikke verificeret endnu")
                        history.append("[Kronos kvalitetskontrol]: " + reason)
                        continue
                    # For mange fejlede forsøg: returnér ÆRLIG fejl frem for falsk DONE.
                    await say("❌ Kunne ikke verificere at koden virker — markerer som fejlet (ikke DONE)")
                    return AgentResult(
                        name="kronos-loop", role=role,
                        content="\n\n".join(all_responses),
                        success=False,
                        error="DONE afvist: seneste kørsel viste stadig fejl efter flere forsøg",
                    )
            await say("✅ Opgaven er løst")
            break

        # Parse tool calls
        tool_calls = _parse_tools(response)
        if not tool_calls:
            break  # ingen tools og ikke DONE — agent er færdig

        # Anti-ring-detektor: præcis samme tool-kald som sidste iteration
        # betyder at agenten sidder fast — grib ind i stedet for at spilde kald
        sig = json.dumps(tool_calls, sort_keys=True, ensure_ascii=False)
        if sig == last_sig:
            repeat_count += 1
        else:
            repeat_count = 0
            last_sig = sig
        if repeat_count == 1:
            await say("🔁 Agenten gentager sig selv — beder den skifte tilgang")
            history.append(
                "[Kronos kvalitetskontrol]: Du gentog PRÆCIS de samme handlinger som "
                "sidste iteration uden fremskridt. Stop og tænk: læs fejlbeskeden grundigt, "
                "undersøg problemet med read_file/search_code, og prøv en ANDEN tilgang."
            )
            continue
        if repeat_count >= 2:
            # Stadig fast — eskalér resten af opgaven til de tungeste agenter
            role = "complex"
            repeat_count = 0
            await say("⬆️ Eskalerer til tungere agent — opgaven er sværere end forventet")
            history.append(
                "[Kronos kvalitetskontrol]: Opgaven overdrages til en stærkere agent. "
                "Status: agenten før dig sad fast i en gentagelse. Find en ny vinkel."
            )
            continue

        # Eksekvér tools — i baggrundstråd så UI'et aldrig fryser
        tool_outputs: list[str] = []
        for call in tool_calls:
            action = call.get("action", "")
            if action in ("write_file", "edit_file"):
                wrote_code = True
            elif action == "run_command":
                ran_command = True
            await say(status_for(call))
            output = await asyncio.to_thread(execute_tool, call, level, project_dir)
            tool_outputs.append(output)
            if action == "run_command":
                last_cmd_output = output or ""
            if on_tool:
                await on_tool(action or "?", output)

        history.append("[Tool resultater]:\n" + "\n\n".join(tool_outputs))

        # Git-checkpoint hvis der blev ændret noget — giver fortryd-mulighed
        if any(c.get("action") in MUTATING for c in tool_calls):
            label = next((status_for(c) for c in tool_calls if c.get("action") in MUTATING),
                         f"iteration {iteration + 1}")
            h = await asyncio.to_thread(_git_checkpoint, project_dir, label)
            if h:
                await say(f"💾 Checkpoint gemt ({h})")

    return AgentResult(
        name=(result.name if result and result.success else "kronos-loop"),
        role=role,
        content="\n\n".join(all_responses),
        success=True,
    )


# Fejl-signaturer i kommando-output. Bruges af DONE-gaten til at afgøre om den
# seneste kørsel reelt fejlede — så agenten ikke kan påstå succes oven på en fejl.
# PRÆCIS, ikke bred: undgår falske positiver som "0 failed", "Failed assertions: 0",
# "Error log is empty", "failing fast is disabled". Tæller-baserede mønstre kræver
# et tal > 0, og kun rigtige exception-/import-/system-fejl matcher direkte.
_FAIL_PATTERNS = re.compile(
    r"traceback \(most recent call last\)"
    r"|\b(?:modulenotfounderror|importerror|syntaxerror|nameerror|attributeerror"
    r"|typeerror|keyerror|valueerror|indentationerror|runtimeerror|filenotfounderror"
    r"|connectionerror|assertionerror|oserror)\b"
    r"|\b\w*error:"                       # 'ImportError:', 'ValueError:' — fejl MED kolon (ikke 'Errors: 0')
    r"|no module named"
    r"|could ?n['’]?t import|could not import|cannot import|can['’]?t import"
    r"|command not found|is not recognized as"
    r"|no such file or directory"
    r"|address already in use"
    r"|[1-9]\d* failed"                   # 'N failed' med N>0 (ikke '0 failed')
    r"|[1-9]\d* error(?:s)?\b"            # 'N error(s)' med N>0 (ikke '0 errors')
    r"|exit code [1-9]|exit status [1-9]|non-zero exit",
    re.IGNORECASE,
)


def _output_failed(output: str) -> str:
    """Returnér et kort uddrag af fejllinjen hvis output ser ud til at have fejlet,
    ellers tom streng. Konservativ: kun tydelige fejl-signaturer tæller."""
    if not output:
        return ""
    m = _FAIL_PATTERNS.search(output)
    if not m:
        return ""
    # Find den linje matchet ligger på, til en sigende besked
    start = output.rfind("\n", 0, m.start()) + 1
    end = output.find("\n", m.end())
    line = output[start: end if end != -1 else len(output)].strip()
    return line[:200]


def _parse_tools(text: str) -> list[dict]:
    calls = []
    for m in re.finditer(r'```tool\s*\n(.*?)\n```', text, re.DOTALL):
        try:
            calls.append(json.loads(m.group(1).strip()))
        except json.JSONDecodeError:
            pass
    return calls
