"""
Kronos konsensus-motor — i stedet for at ÉN agent svarer, lader vi de N bedste
agenter for rollen løse SAMME opgave parallelt, og en dommer-agent vælger eller
syntetiserer det bedste svar.

Dette er forskellen på et godt og et verdensklasse multi-agent system: 38 agenter
bruges ikke kun på samlebånd (én pr. delopgave), men sættes til at KONKURRERE på
de svære opgaver, hvor kvaliteten betyder mest. Bruges i "heavy"-tilstand på
kritiske roller (complex, architecture, reasoning, planning).
"""
import asyncio

from .agent import AgentResult
from .router import agents_for_role

# Roller hvor det er værd at lade flere agenter konkurrere — de tunge/vigtige.
# "reasoning" er undtaget — den bruger debat (debate.py) i stedet, da logiske
# fejl ofte deles af flere agenter og en simpel dommer-konsensus ikke fanger dem.
CONSENSUS_ROLES = {"complex", "architecture", "planning"}

JUDGE_SYSTEM = """Du er Kronos' dommer. Du får den samme opgave løst af flere agenter.
Din opgave: find det BEDSTE svar — eller syntetisér et endnu bedre ud fra de stærkeste dele.

Vurder på: korrekthed, fuldstændighed, klarhed, og om koden/løsningen faktisk virker.
Hvis ét svar klart er bedst: returnér det svar ordret (renset for fyld).
Hvis flere har stærke dele: kombinér dem til ét komplet, korrekt svar.

Returnér KUN det endelige svar — ingen meta-kommentarer om hvem der vandt."""


async def solve_consensus(task: str, role: str, system: str = "",
                          n: int = 3, on_token=None) -> AgentResult:
    """Lad de n bedste agenter løse opgaven parallelt; en dommer vælger/syntetiserer.
    Falder tilbage til det første succesfulde svar hvis dommeren ikke kan nås."""
    agents = [a for a in agents_for_role(role) if a.available]
    if not agents:
        return AgentResult("none", role, "", False, f"ingen agenter for {role}")

    # De n bedste med FORSKELLIGE modeller — reel diversitet i svarene (ikke bare
    # samme model to gange, hvilket ville give korreleret fejl).
    contenders = []
    seen_models = set()
    for a in agents:
        model = getattr(a, "model", a.name)
        if model in seen_models:
            continue
        seen_models.add(model)
        contenders.append(a)
        if len(contenders) >= n:
            break

    if len(contenders) < 2:
        # Ikke nok til konkurrence — kør normalt med den ene
        async with contenders[0].in_flight():
            return await contenders[0].run(task, system, on_token=on_token)

    # Kør alle parallelt (ingen streaming her — vi skal sammenligne hele svar).
    # in_flight() tæller samtidigt arbejde, så load-balancing ser heavy-mode-kørsler.
    async def _run_tracked(a):
        async with a.in_flight():
            return await a.run(task, system)

    results = await asyncio.gather(
        *[_run_tracked(a) for a in contenders],
        return_exceptions=True,
    )
    good = [r for r in results if isinstance(r, AgentResult) and r.success and (r.content or "").strip()]

    if not good:
        return AgentResult("none", role, "", False, f"alle konkurrenter fejlede ({role})")
    if len(good) == 1:
        return good[0]

    # Dommer-fase: vælg en stærk agent der IKKE selv var med (undgå selv-favorisering),
    # ellers den første tilgængelige.
    contender_names = {r.name for r in good}
    judge = next((a for a in agents if a.name not in contender_names and a.available), None)
    if judge is None:
        judge = agents[0]

    options = "\n\n".join(
        f"=== SVAR {i+1} (fra {r.name}) ===\n{r.content}"
        for i, r in enumerate(good)
    )
    judge_prompt = (
        f"OPGAVE:\n{task}\n\n"
        f"Her er {len(good)} forskellige løsninger. Find eller byg den bedste:\n\n{options}"
    )

    try:
        verdict = await judge.run(judge_prompt, JUDGE_SYSTEM, on_token=on_token)
    except Exception:
        return good[0]

    if verdict.success and (verdict.content or "").strip():
        names = "+".join(r.name for r in good)
        return AgentResult(
            name=f"konsensus({names}→{judge.name})",
            role=role,
            content=verdict.content,
            success=True,
        )
    return good[0]
