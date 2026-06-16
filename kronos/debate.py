"""
Kronos debat-motor — til "reasoning"-opgaver i heavy-mode.

Konsensus (consensus.py) lader flere agenter løse samme opgave og en dommer
vælge det bedste — men hvis flere agenter laver SAMME logiske fejl, vælger
dommeren bare den bedste version af en forkert konklusion.

Debat går et spadestik dybere: to agenter løser opgaven uafhængigt, ser derefter
HINANDENS svar og skriver en KRITIK af det andet svar. En tredje agent dømmer
ud fra begge svar OG begge kritikker. Det tvinger modsætninger op i lyset i
stedet for at lade dem skjule sig i enighed.
"""
import asyncio

from .agent import AgentResult
from .router import agents_for_role

CRITIC_SYSTEM = """Du er Kronos' kritiker. Du får en opgave og ÉT forsøg på en løsning — IKKE dit eget.
Find logiske fejl, forkerte antagelser, manglende edge cases eller regnefejl i løsningen.
Vær konkret og kritisk — men ærlig hvis løsningen faktisk er korrekt.
Returnér en kort kritik (max ~150 ord). Ingen ny løsning, kun kritikken."""

JUDGE_SYSTEM = """Du er Kronos' dommer i en debat. To agenter har løst samme opgave uafhængigt
og kritiseret hinandens svar. Brug BÅDE løsningerne og kritikkerne til at finde den korrekte
konklusion — kritikkerne afdækker ofte fejl løsningerne selv ikke ser.

Returnér KUN den endelige, korrekte løsning på den oprindelige opgave. Ingen meta-kommentarer."""


async def debate(task: str, role: str, system: str = "", on_token=None) -> AgentResult:
    """To agenter løser opgaven, kritiserer hinanden, en tredje dømmer ud fra alt.
    Falder tilbage til simpel løsning hvis der ikke er nok agenter til en reel debat."""
    agents = [a for a in agents_for_role(role) if a.available]
    if len(agents) < 2:
        if not agents:
            return AgentResult("none", role, "", False, f"ingen agenter for {role}")
        async with agents[0].in_flight():
            return await agents[0].run(task, system, on_token=on_token)

    a1, a2 = agents[0], agents[1]

    # in_flight() tæller samtidigt arbejde, så load-balancing ser heavy-mode-kørsler.
    async def _run_tracked(a, t, sys=""):
        async with a.in_flight():
            return await a.run(t, sys)

    # Fase 1: begge løser uafhængigt, parallelt
    sols = await asyncio.gather(
        _run_tracked(a1, task, system), _run_tracked(a2, task, system),
        return_exceptions=True,
    )
    s1, s2 = sols
    good = [s for s in sols if isinstance(s, AgentResult) and s.success and (s.content or "").strip()]
    if len(good) < 2:
        return good[0] if good else AgentResult("none", role, "", False, f"begge debattører fejlede ({role})")
    s1, s2 = good[0], good[1]

    # Fase 2: kryds-kritik, parallelt
    crit_prompt_1 = f"OPGAVE:\n{task}\n\nLØSNING AT KRITISERE (fra {s2.name}):\n{s2.content}"
    crit_prompt_2 = f"OPGAVE:\n{task}\n\nLØSNING AT KRITISERE (fra {s1.name}):\n{s1.content}"
    crits = await asyncio.gather(
        _run_tracked(a1, crit_prompt_1, CRITIC_SYSTEM),
        _run_tracked(a2, crit_prompt_2, CRITIC_SYSTEM),
        return_exceptions=True,
    )
    c1 = crits[0].content if isinstance(crits[0], AgentResult) and crits[0].success else "(ingen kritik)"
    c2 = crits[1].content if isinstance(crits[1], AgentResult) and crits[1].success else "(ingen kritik)"

    # Fase 3: dommer — en tredje agent hvis muligt, ellers a1
    contender_names = {s1.name, s2.name}
    judge = next((a for a in agents if a.name not in contender_names and a.available), a1)

    # VIGTIGT: c1 er a1's kritik af LØSNING B (a1 fik s2 at kritisere), og c2 er
    # a2's kritik af LØSNING A. Derfor skal kritik AF A = c2 (fra a2) og kritik
    # AF B = c1 (fra a1). Ellers ser dommeren kritikken af den forkerte løsning.
    judge_prompt = (
        f"OPGAVE:\n{task}\n\n"
        f"=== LØSNING A (fra {s1.name}) ===\n{s1.content}\n\n"
        f"=== KRITIK AF LØSNING A (fra {a2.name}) ===\n{c2}\n\n"
        f"=== LØSNING B (fra {s2.name}) ===\n{s2.content}\n\n"
        f"=== KRITIK AF LØSNING B (fra {a1.name}) ===\n{c1}\n\n"
        f"Afgør debatten — hvad er den korrekte løsning?"
    )

    try:
        async with judge.in_flight():
            verdict = await judge.run(judge_prompt, JUDGE_SYSTEM, on_token=on_token)
    except Exception:
        verdict = None

    if verdict and verdict.success and (verdict.content or "").strip():
        return AgentResult(
            name=f"debat({s1.name}↔{s2.name}→{judge.name})",
            role=role,
            content=verdict.content,
            success=True,
        )
    # Dommeren fejlede — returnér den bedste løsning vi har
    return s1
