"""
Kronos refleksions-lag — når en subtask fejler, kaster vi ikke bare en tungere
model på det samme prompt. En refleksions-agent analyserer HVORFOR det gik galt
og omformulerer opgaven, så næste forsøg har en reel chance for at lykkes.

Dette efterligner hvordan et stærkt menneske-team arbejder: ved en blindgyde
spørger man "hvad gik galt?" før man prøver igen — i stedet for at gentage det
samme hårdere.
"""
import asyncio
import re

from .agent import AgentResult
from .router import agents_for_role

REFLECT_SYSTEM = """Du er Kronos' refleksions-agent. En anden agent forsøgte en opgave og fejlede.
Analysér kort hvorfor, og skriv en FORBEDRET version af opgavebeskrivelsen.

Tænk over:
- Var opgaven uklar eller manglede den kontekst/filnavne/krav?
- Var den for stor til ét forsøg og bør deles?
- Pegede fejlen på en forkert antagelse?

Returnér KUN den forbedrede opgavebeskrivelse — selvstændig, præcis, klar.
Ingen forklaring, ingen "her er" — bare den nye opgavetekst agenten skal løse."""


def _extract_error_line(err_text: str) -> str:
    """Find den mest sigende fejllinje at søge på — typisk den sidste linje i et
    traceback, eller en linje med "Error"/"Exception". Tom streng hvis intet
    der ligner en konkret fejlmeddelelse (så undgår vi tomme/støjede søgninger)."""
    lines = [l.strip() for l in err_text.strip().splitlines() if l.strip()]
    if not lines:
        return ""
    for line in reversed(lines):
        if re.search(r"Error|Exception|Traceback", line):
            return line[:200]
    return ""


async def reflect_on_failure(task: str, role: str, error: str = "",
                             content: str = "") -> str:
    """Returnér en forbedret opgavebeskrivelse. Ved fejl i selve refleksionen
    returneres den oprindelige opgave uændret (så vi i værste fald bare prøver igen).

    Skriver desuden fejl+løsning til gbrain — den delte hjerne — så samme
    fejltype kan genkendes og undgås i FREMTIDIGE opgaver/projekter, ikke kun
    i et nyt forsøg her og nu."""
    agents = [a for a in agents_for_role("reasoning") if a.available]
    if not agents:
        return task

    reflector = agents[0]
    err_text = (error or content or "ukendt fejl")[:1500]

    # Web-grounding: ægte fejlmeddelelser (Python tracebacks, "X is not defined"
    # osv.) har næsten altid en kendt løsning derude. Slå den op før vi gætter.
    web_findings = ""
    err_line = _extract_error_line(err_text)
    if err_line:
        try:
            from .web import web_search
            # web_search er synkron (DDGS/httpx) — kør den i en tråd, ellers
            # fryser den hele event-loopet og alle parallelle agenter står stille.
            web_findings = await asyncio.wait_for(
                asyncio.to_thread(web_search, err_line, max_results=3), timeout=15
            )
        except Exception:
            pass

    prompt = (
        f"OPRINDELIG OPGAVE:\n{task}\n\n"
        f"FEJL/RESULTAT:\n{err_text}\n\n"
        + (f"RELEVANTE SØGERESULTATER OM FEJLEN:\n{web_findings[:1200]}\n\n" if web_findings else "")
        + f"Skriv en forbedret version af opgaven der undgår denne fejl."
    )
    try:
        res = await reflector.run(prompt, REFLECT_SYSTEM)
    except Exception:
        return task

    if res.success and res.content.strip() and len(res.content.strip()) > 15:
        improved = res.content.strip()
        try:
            from . import gbrain
            gbrain.write(
                f"kronos/lessons/{role}",
                f"FEJL: {err_text[:400]}\nLÆRDOM: {improved[:600]}",
            )
        except Exception:
            pass
        return improved
    return task
