"""
Kronos Orchestra — Chef + Underchef oven på team-laget.

    CHEF      nedbryder målet og uddeler hvert stykke arbejde til et TEAM,
              med klare accept-kriterier og afhængigheder.
    TEAMS     udfører parallelt (executor + semafor, op til 25 agenter ad gangen).
    UNDERCHEF reviewer hvert output mod kriterierne + tjekker kryds-konsistens,
              og sender afviste opgaver tilbage med feedback — i loop indtil alt
              er grønt eller vi når MAX_ROUNDS.

Bygger oven på det eksisterende: route() til agent-kald, executor.execute() til
parallel-dispatch med dependency-DAG og delt hukommelse, teams til hvem-er-hvem.
"""
import asyncio
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .router import route
from .planner import Subtask
from .executor import execute, ExecutionResult
from . import teams
from . import ledger
from . import runner
from . import knowledge

# Hvor mange gange underchefen må sende arbejde tilbage før vi accepterer det
# bedste vi har (undgår uendelig loop hvis to agenter er uenige for evigt).
MAX_ROUNDS = 4

# Backstop: en hel runde må aldrig hænge i det uendelige (route() har allerede
# per-kald timeout + failover; dette er sidste sikkerhedsnet). Ved timeout
# selv-heler vi: runden droppes og opgaverne sendes til redo/eskalering.
ROUND_TIMEOUT = 300

# Eskaleringstrappe: en opgave der bliver ved at fejle flyttes til en stærkere
# rolle (typisk et tungere team) i stedet for at blive prøvet samme måde igen.
ESCALATE_ROLE = {
    "fast": "implementation", "bulk": "implementation", "boilerplate": "implementation",
    "general": "complex", "tool_calling": "complex", "implementation": "complex",
    "testing": "review", "rag": "reasoning", "research": "reasoning",
    "review": "architecture", "planning": "reasoning", "long_context": "reasoning",
    "complex": "reasoning", "reasoning": "architecture", "architecture": "architecture",
}


# Maks. antal andre filer / tegn pr. fil der vises som kryds-fil-kontekst ved redo
# (holder prompten kompakt, men giver agenten de ÆGTE navne/signaturer der allerede
# findes i projektet — i stedet for at den gætter/genbruger sin egen forrige idé).
_CONTEXT_MAX_FILES = 6
_CONTEXT_MAX_CHARS = 1200


def _format_symbols(symbols: dict) -> str:
    """Kompakt symboloversigt (graphify-stil) for én fil — navne/signaturer
    uden fuld kildekode. Bruges til store filer hvor en rå snippet enten ville
    sluge for mange tokens eller risikere at afskære den signatur agenten
    skal matche mod."""
    parts = []
    imports = symbols.get("imports") or []
    if imports:
        parts.append("imports: " + ", ".join(imports[:10]))
    variables = symbols.get("variables") or []
    if variables:
        parts.append("variables: " + ", ".join(
            f"{v['name']}={v['value']}" if v.get("value") else v["name"]
            for v in variables[:15]
        ))
    functions = symbols.get("functions") or []
    if functions:
        parts.append("functions: " + ", ".join(f["name"] for f in functions))
    for c in symbols.get("classes") or []:
        methods = ", ".join(c.get("methods", []))
        parts.append(f"class {c['name']}({methods})")
    exports = symbols.get("exports") or []
    if exports:
        parts.append("exports: " + ", ".join(exports[:15]))
    defs = symbols.get("definitions") or []
    if defs:
        parts.append("definitions:\n" + "\n".join(f"  {d['text']}" for d in defs[:20]))
    return "\n".join(parts) or "(ingen symboler fundet)"


def _cross_file_context(project_dir, exec_report, own_files: list[str]) -> str:
    """Bygger en '[AKTUEL TILSTAND AF ANDRE FILER]'-blok til redo-prompten.

    Uden dette ser en agent kun sin egen forrige output + fejlbesked, og gætter
    derfor videre på navne/signaturer ud fra sin oprindelige opgavebeskrivelse —
    selv når en anden agent allerede har skrevet den fil, den importerer fra.

    Små filer sendes som rå indhold (uændret). Store filer (> _CONTEXT_MAX_CHARS)
    sendes som en graphify-stil symboloversigt i stedet for en afskåret snippet —
    det dækker HELE filen (ikke kun de første 1200 tegn) og bruger færre tokens.
    """
    if not project_dir or not exec_report or not exec_report.written:
        return ""
    own = set(own_files or [])
    other_files = sorted({f for paths in exec_report.written.values() for f in paths if f not in own})
    snippets = []
    for f in other_files[:_CONTEXT_MAX_FILES]:
        path = Path(project_dir) / f
        try:
            content = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if len(content) <= _CONTEXT_MAX_CHARS:
            snippets.append(f"### {f}\n```\n{content}\n```")
        else:
            symbols = knowledge._extract_symbols(path, content)
            summary = _format_symbols(symbols)
            snippets.append(f"### {f} ({len(content)} tegn — symboloversigt for hele filen)\n{summary}")
    if not snippets:
        return ""
    return "\n\n[AKTUEL TILSTAND AF ANDRE FILER I PROJEKTET — match navne/signaturer herfra, gæt ikke]\n" + "\n\n".join(snippets)


def _test_isolation_hint(it: "WorkItem", feedback: str, streak: int) -> str:
    """Hint til redo-prompten når en testfil er fejlet ≥2 runder i træk uden at
    være et cross-file-problem. Adresserer delt in-memory state mellem tests
    (en agent der kun ser sin egen fejl gætter typisk på flere assertions/mocks
    i stedet for at indse at en ANDEN test har ændret delt state først)."""
    if streak < 2 or "Cross-file fejl" in feedback:
        return ""
    if not any("test" in Path(f).name.lower() for f in (it.files or [])):
        return ""
    return (
        "\n\n[TEST-ISOLATION HINT — denne test er fejlet flere gange]\n"
        "Hvis fejlen skyldes DELT STATE mellem tests (in-memory store/liste/dict/"
        "singleton, der ændres af andre tests), så TILFØJ en pytest fixture med "
        "autouse=True der NULSTILLER den delte state FØR hver test (setup, evt. "
        "via 'yield' + clear() bagefter). Antag IKKE en bestemt starttilstand "
        "(fx 'len(x) == 1') baseret på side-effekter fra andre tests."
    )


@dataclass
class WorkItem:
    id: str
    team: str
    task: str
    acceptance: str
    depends_on: list[str] = field(default_factory=list)
    role: str = "general"
    files: list[str] = field(default_factory=list)
    output: str = ""   # seneste agent-output (sættes efter hver runde, bruges af runner)


# ── Prompts ──────────────────────────────────────────────────────────────────
def _team_menu() -> str:
    return "\n".join(
        f"- {name}: {spec['desc']}" for name, spec in teams.TEAMS.items()
    )


def _chef_system() -> str:
    return f"""Du er CHEFEN i Kronos — et multi-agent system med specialist-teams.
Nedbryd brugerens mål i konkrete arbejdsopgaver og uddel hver til det rette TEAM.

Tilgængelige teams:
{_team_menu()}

Svar KUN med valid JSON — ingen tekst udenfor:
{{
  "items": [
    {{
      "id": "1",
      "team": "builders",
      "task": "selvstændig, præcis beskrivelse — agenten ser IKKE det oprindelige mål",
      "acceptance": "målbart kriterium for hvornår dette er godkendt",
      "files": ["sti/til/fil.py"],
      "depends_on": []
    }}
  ]
}}

REGLER:
- Uddel til det team hvis speciale passer bedst (kode→builders, design→architects,
  tests/review→testers, info/web→researchers, bulk/hurtigt→fast_strike).
- Maksimér PARALLELITET: alt der kan køre uafhængigt skal have depends_on: [].
  Systemet kan køre op til 25 agenter samtidigt — split gerne i mange uafhængige dele.
- Brug depends_on KUN når en opgave reelt kræver en andens output.
- Hver "task" SKAL være selvstændig: medtag filnavne, teknologivalg, præcise krav.
- Hver "acceptance" skal være konkret og testbar (ikke "virker godt").
- "files": list de filer opgaven opretter/ændrer. To opgaver der deler en fil
  bliver automatisk afviklet efter hinanden (aldrig samtidigt) — så undgå at lade
  flere opgaver røre samme fil medmindre det er nødvendigt.
- Ingen overlap: to opgaver må ikke lave det samme stykke arbejde.
- Til testers: test mod delt state (in-memory stores, globale singletons, DB) SKAL
  enten nulstille/isolere state mellem hver test (fixture med setup/teardown) eller
  ikke antage en bestemt start-tilstand (fx ikke 'len(liste) == 1' på en delt liste
  efter flere POST'er i andre tests). Skriv dette krav direkte i "acceptance"."""


UNDERCHEF_SYSTEM = """Du er UNDERCHEFEN (QA-lead) i Kronos. Du kvalitetssikrer teamenes arbejde.
For hver opgave får du: dens accept-kriterium og agentens output. Bedøm om outputtet
opfylder kriteriet OG passer sammen med de øvrige opgaver (ingen modstrid/dobbeltarbejde).

Svar KUN med valid JSON:
{
  "verdicts": [
    {"id": "1", "status": "accept", "feedback": ""},
    {"id": "2", "status": "redo", "feedback": "konkret hvad der mangler/skal rettes"}
  ]
}

REGLER:
- status "accept" kun hvis accept-kriteriet reelt er opfyldt.
- status "redo" hvis noget mangler, er forkert, eller strider mod en anden opgave.
- feedback ved "redo" skal være konkret og handlingsanvisende — agenten ser kun din
  feedback + sit eget forrige output, ikke denne samtale."""


def _extract_json(content: str) -> dict:
    """Træk JSON ud, også hvis modellen pakker den i markdown eller omkring tekst."""
    if "```" in content:
        block = content.split("```")[1]
        if block.startswith("json"):
            block = block[4:]
        content = block
    content = content.strip()
    # Fald tilbage til første {...}-blok hvis der er støj omkring
    if not content.startswith("{"):
        m = re.search(r"\{.*\}", content, re.DOTALL)
        if m:
            content = m.group(0)
    return json.loads(content)


# ── Chef ─────────────────────────────────────────────────────────────────────
async def chef_plan(goal: str, context: str = "") -> list[WorkItem]:
    prompt = goal if not context else f"{goal}\n\n[PROJEKTKONTEKST]\n{context[:2500]}"
    res = await route(prompt, "planning", _chef_system(), verify_result=False)
    if not res.success:
        return [WorkItem("1", "builders", goal, "Målet er løst", role="implementation")]
    try:
        data = _extract_json(res.content)
        items: list[WorkItem] = []
        ids = {str(it["id"]) for it in data["items"]}
        for it in data["items"]:
            team = it.get("team", teams.DEFAULT_TEAM)
            if team not in teams.TEAMS:
                team = teams.DEFAULT_TEAM
            deps = [str(d) for d in it.get("depends_on", []) if str(d) in ids and str(d) != str(it["id"])]
            files = it.get("files", []) or []
            items.append(WorkItem(
                id=str(it["id"]),
                team=team,
                task=it["task"],
                acceptance=it.get("acceptance", "Opgaven er løst korrekt"),
                depends_on=deps,
                role=teams.lead_role(team),
                files=[str(f) for f in files],
            ))
        return items or [WorkItem("1", "builders", goal, "Målet er løst", role="implementation")]
    except Exception:
        return [WorkItem("1", "builders", goal, "Målet er løst", role="implementation")]


# ── Underchef ────────────────────────────────────────────────────────────────
async def underchef_review(goal: str, items: list[WorkItem],
                           results: dict[str, ExecutionResult],
                           exec_report=None) -> dict[str, dict]:
    """Returnerer {id: {"status": "accept"|"redo", "feedback": str}}.
    Hvis exec_report er givet, indgår de ÆGTE eksekveringsresultater (py_compile/
    pytest) i bedømmelsen som ground truth — stærkere end at læse koden."""
    lines = [f"MÅL: {goal}", ""]
    for it in items:
        r = results.get(it.id)
        output = (r.result.content if r and r.result.success else f"(FEJLEDE: {r.result.error if r else 'intet output'})")
        lines.append(f"--- Opgave {it.id} (team: {it.team}) ---")
        lines.append(f"Accept-kriterium: {it.acceptance}")
        if exec_report is not None:
            if it.id in exec_report.failures:
                lines.append(f"EKSEKVERING (ground truth): ✗ FEJLEDE\n{exec_report.failures[it.id][:600]}")
            elif getattr(it, "files", None):
                lines.append("EKSEKVERING (ground truth): ✓ kørte uden fejl")
        lines.append(f"Output:\n{(output or '')[:2000]}")
        lines.append("")
    res = await route("\n".join(lines), "review", UNDERCHEF_SYSTEM, verify_result=False)

    verdicts: dict[str, dict] = {}
    if res.success:
        try:
            data = _extract_json(res.content)
            for v in data.get("verdicts", []):
                verdicts[str(v["id"])] = {
                    "status": v.get("status", "accept"),
                    "feedback": v.get("feedback", ""),
                }
        except Exception:
            pass
    # Default: alt der lykkedes teknisk og ikke fik en dom regnes som accepteret,
    # alt der fejlede teknisk skal laves om.
    for it in items:
        if it.id not in verdicts:
            ok = it.id in results and results[it.id].result.success
            verdicts[it.id] = {"status": "accept" if ok else "redo",
                               "feedback": "" if ok else "Forrige forsøg fejlede teknisk — prøv igen."}
    return verdicts


# ── Hoved-loop ───────────────────────────────────────────────────────────────
async def _run_round(subtasks: list[Subtask], goal: str) -> dict[str, ExecutionResult]:
    # Stall-backstop: hænger hele runden (skulle ikke ske pga. route-timeouts),
    # returnerer vi tomt så loopet selv-heler via redo/eskalering frem for at fryse.
    try:
        out = await asyncio.wait_for(execute(subtasks, goal), timeout=ROUND_TIMEOUT)
        return {e.subtask_id: e for e in out}
    except asyncio.TimeoutError:
        return {}


async def run(goal: str, context: str = "", emit=None, execute_code: bool = True) -> dict:
    """Kør hele Chef→Teams→Underchef-flowet. Returnerer en samlet rapport.

    execute_code=True (default): agenternes kode skrives til en sandbox og KØRES
    (py_compile + pytest). De ægte resultater er ground truth for redo-loopet.

    emit(kind, data) er en valgfri (async) callback til live-UI:
    kinder: 'plan', 'dedup', 'round', 'exec', 'verdicts', 'done'.
    """
    async def _emit(kind, data):
        if emit:
            try:
                await emit(kind, data)
            except Exception:
                pass

    items = await chef_plan(goal, context)
    # Anti-kollision: fjern dobbeltarbejde og kæd fil-overlap så de ikke kører
    # parallelt (executor kører kun depends_on-frie opgaver samtidigt).
    items, dropped = ledger.dedup(items)
    items = ledger.serialize_conflicts(items)
    if dropped:
        await _emit("dedup", [d.id for d in dropped])
    await _emit("plan", [{"id": i.id, "team": i.team, "task": i.task, "acceptance": i.acceptance,
                          "files": i.files, "depends_on": i.depends_on} for i in items])

    by_id = {i.id: i for i in items}

    # Sandbox-projekt (samme mappe på tværs af runder, så imports/tests resolver
    # og redo overskriver forrige forsøg).
    project_dir = runner._project_for(goal) if execute_code else None

    async def _exec() -> "runner.ExecReport | None":
        """Skriv seneste output til sandbox og kør den ægte værktøjskæde."""
        if not execute_code:
            return None
        for it in items:
            r = results.get(it.id)
            it.output = r.result.content if (r and r.result.success) else ""
        rep = await asyncio.to_thread(runner.verify, items, goal, project_dir)
        await _emit("exec", {"passed": rep.passed, "tests_ran": rep.tests_ran,
                             "tests_passed": rep.tests_passed,
                             "failed_items": list(rep.failures.keys()),
                             "detail": rep.detail[:1500]})
        return rep

    def _apply_ground_truth(verdicts: dict, rep) -> dict:
        """Ægte eksekvering slår LLM-dommen: en fil der ikke kører SKAL laves om."""
        if rep is not None:
            for fid, err in rep.failures.items():
                verdicts[fid] = {"status": "redo", "feedback": err}
        return verdicts

    # Første runde: kør hele planen med afhængigheder, derefter eksekvér.
    subtasks = [Subtask(i.id, i.task, i.role, i.depends_on) for i in items]
    results = await _run_round(subtasks, goal)
    await _emit("round", {"round": 1, "ran": [s.id for s in subtasks]})
    exec_report = await _exec()

    rounds = 1
    fail_streak: dict[str, int] = {}   # hvor mange runder i træk en opgave har fejlet
    while rounds < MAX_ROUNDS:
        verdicts = _apply_ground_truth(await underchef_review(goal, items, results, exec_report), exec_report)
        await _emit("verdicts", verdicts)
        redo_ids = [i.id for i in items if verdicts.get(i.id, {}).get("status") == "redo"]
        if not redo_ids:
            break
        rounds += 1
        # Byg redo-opgaver med feedback (ægte fejlbesked hvis eksekvering fejlede)
        # + agentens forrige output. SELV-HELING: en opgave der bliver ved at fejle
        # eskaleres til en stærkere rolle/team i stedet for at blive prøvet ens igen.
        redo_subtasks = []
        for rid in redo_ids:
            it = by_id[rid]
            fail_streak[rid] = fail_streak.get(rid, 0) + 1
            role = it.role
            if fail_streak[rid] >= 2:
                new_role = ESCALATE_ROLE.get(it.role, "complex")
                if new_role != it.role:
                    role = it.role = new_role          # behold eskaleringen fremover
                    it.team = teams.team_for_role(role)
                    await _emit("escalate", {"id": rid, "to_role": role, "to_team": it.team,
                                             "streak": fail_streak[rid]})
            fb = verdicts[rid].get("feedback", "")
            prev = results[rid].result.content if (rid in results and results[rid].result.success) else "(intet brugbart output)"
            context_block = _cross_file_context(project_dir, exec_report, it.files)
            isolation_hint = _test_isolation_hint(it, fb, fail_streak[rid])
            redo_task = (
                f"{it.task}\n\n[FEEDBACK — ret dette (fra ægte kørsel/underchef)]\n{fb}\n\n"
                f"[DIT FORRIGE OUTPUT]\n{prev[:2000]}\n\n"
                f"Accept-kriterium der SKAL opfyldes: {it.acceptance}"
                f"{context_block}{isolation_hint}"
            )
            # Redo-opgaver er uafhængige af hinanden i denne runde
            redo_subtasks.append(Subtask(rid, redo_task, role, []))
        new_results = await _run_round(redo_subtasks, goal)
        results.update(new_results)
        await _emit("round", {"round": rounds, "ran": redo_ids})
        exec_report = await _exec()

    # Endelig dom (efter sidste runde, hvis vi nåede loft uden at få accept)
    final_verdicts = _apply_ground_truth(
        await underchef_review(goal, items, results, exec_report), exec_report)

    report = {
        "goal": goal,
        "rounds": rounds,
        "items": [
            {
                "id": i.id,
                "team": i.team,
                "task": i.task,
                "acceptance": i.acceptance,
                "status": final_verdicts.get(i.id, {}).get("status", "accept"),
                "feedback": final_verdicts.get(i.id, {}).get("feedback", ""),
                "agent": results[i.id].result.name if i.id in results else None,
                "output": results[i.id].result.content if i.id in results else "",
            }
            for i in items
        ],
        "accepted": sum(1 for i in items if final_verdicts.get(i.id, {}).get("status") == "accept"),
        "total": len(items),
        "execution": ({
            "ran": True,
            "passed": exec_report.passed,
            "tests_ran": exec_report.tests_ran,
            "tests_passed": exec_report.tests_passed,
            "sandbox": exec_report.project_dir,
            "detail": exec_report.detail,
        } if exec_report is not None else {"ran": False}),
    }
    await _emit("done", {"accepted": report["accepted"], "total": report["total"], "rounds": rounds,
                         "execution_passed": report["execution"].get("passed")})
    return report
