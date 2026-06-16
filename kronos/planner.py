import json
import re
from dataclasses import dataclass
from .router import route, ROLE_PRIORITY

PLANNER_SYSTEM = """Du er Kronos task planner. Opdel opgaven i subtasks der kan eksekveres af specialist-agenter.
Svar KUN med valid JSON — ingen tekst udenfor JSON-blokken:
{
  "subtasks": [
    {
      "id": "1",
      "task": "præcis beskrivelse af hvad agenten skal gøre",
      "role": "implementation",
      "depends_on": []
    }
  ]
}

Tilgængelige roller:
- implementation  → kode der skal skrives
- bulk            → boilerplate, gentagne opgaver
- testing         → unit/integration tests
- review          → code review, kvalitetskontrol
- long_context    → store filer, refactoring
- complex         → svær logik, algoritmer
- planning        → arkitektur, design
- tool_calling    → API integration, external services
- fast            → hurtige, simple opgaver
- reasoning       → matematik, logik, analyse

REGLER FOR HASTIGHED (vigtigst):
- Brug SÅ FÅ subtasks som muligt. Én subtask er det rigtige svar for de fleste opgaver
  — hver ekstra subtask koster et fuldt agent-loop.
- Split KUN når delene er reelt uafhængige (kan køre parallelt) ELLER kræver
  forskellige specialer (f.eks. kode + tests + review på et stort projekt).
- Små opgaver (én fil, én feature, én rettelse): ALTID præcis 1 subtask.
- Mellemstore: 2-3 subtasks. Kun store flerdelte projekter: op til 8.

REGLER FOR KVALITET:
- Hver task-beskrivelse skal være SELVSTÆNDIG: agenten ser IKKE den oprindelige
  opgave, kun din beskrivelse. Medtag filnavne, teknologivalg og præcise krav.
- Parallel alt der kan køre parallelt (depends_on: [])
- Brug depends_on KUN når en subtask kræver en anden subtasks output
- Hvis der er projektkontekst nedenfor: brug de EKSISTERENDE filnavne og mønstre"""


@dataclass
class Subtask:
    id: str
    task: str
    role: str
    depends_on: list[str]


# Opgaver under denne længde uden tegn på flere dele springer planlæggeren over —
# ét agent-loop med tools klarer dem fint, og vi sparer et helt LLM-kald.
QUICK_MAX_LEN = 120
# "fast": spring planneren over oftere (færre, billigere LLM-kald før arbejdet starter).
# "heavy": planlæg oftere — flere subtasks delt ud til specialist-agenter.
QUICK_MAX_LEN_BY_MODE = {"fast": 400, "normal": QUICK_MAX_LEN, "heavy": 40}
_MULTIPART = re.compile(r'\n|\d\s*[.)]\s|;| og derefter | og så | samt |\bog\b.*\bog\b', re.IGNORECASE)


def _quick_plan(task: str) -> list[Subtask] | None:
    from .settings import get_mode
    max_len = QUICK_MAX_LEN_BY_MODE.get(get_mode(), QUICK_MAX_LEN)
    t = task.strip()
    if len(t) <= max_len and not _MULTIPART.search(t):
        return [Subtask("1", t, "implementation", [])]
    return None


def _sanitize(subtasks: list[Subtask]) -> list[Subtask]:
    """Ret planner-fejl der ellers giver hængende planer eller dårlig routing."""
    ids = {s.id for s in subtasks}
    for s in subtasks:
        if s.role not in ROLE_PRIORITY:
            s.role = "general"
        # depends_on der peger på ukendte ids ville deadlocke eksekveringen
        s.depends_on = [d for d in s.depends_on if d in ids and d != s.id]
    return subtasks


async def plan(task: str, context: str = "") -> list[Subtask]:
    quick = _quick_plan(task)
    if quick:
        return quick

    # Lessons-learned: tjek den delte hjerne for tidligere fejl/løsninger der
    # ligner denne opgave, så planen tager højde for dem fra start.
    try:
        import asyncio
        from . import gbrain
        # gbrain.query kører et blokerende subprocess-kald — offload til en tråd
        # med timeout, så planlægningen ikke fryser hele event-loopet i op til 15s.
        lessons = await asyncio.wait_for(
            asyncio.to_thread(gbrain.query, f"kronos lessons: {task[:200]}", 3),
            timeout=15,
        )
        if lessons and lessons.strip():
            context = f"{context}\n\n[LÆRDOM FRA TIDLIGERE OPGAVER]\n{lessons[:1000]}"
    except Exception:
        pass

    prompt = task if not context else f"{task}\n\n[PROJEKTKONTEKST]\n{context[:2500]}"
    # verify_result=False: planen valideres af JSON-parsing — en ekstra
    # kontrol-agent her fordobler bare ventetiden før arbejdet starter
    result = await route(prompt, "planning", PLANNER_SYSTEM, verify_result=False)

    if not result.success:
        return [Subtask("1", task, "implementation", [])]

    try:
        # Træk JSON ud selv hvis modellen pakker den i markdown
        content = result.content
        if "```" in content:
            content = content.split("```")[1]
            if content.startswith("json"):
                content = content[4:]
        data = json.loads(content.strip())
        subtasks = [
            Subtask(
                id=str(s["id"]),
                task=s["task"],
                role=s.get("role", "general"),
                depends_on=[str(d) for d in s.get("depends_on", [])],
            )
            for s in data["subtasks"]
        ]
        return _sanitize(subtasks) or [Subtask("1", task, "implementation", [])]
    except Exception:
        return [Subtask("1", task, "implementation", [])]
