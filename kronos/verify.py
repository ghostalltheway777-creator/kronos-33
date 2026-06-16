"""
Kronos verifikationslag — en anden agent tjekker svaret for fejl
før det accepteres. Bruges på kritiske roller for at presse
nøjagtigheden tæt på 100%.
"""
from .agent import AgentResult

# Roller hvor en ekstra kontrol-agent giver mening — komplekse/vigtige opgaver.
# Hurtige/bulk-roller springes over for ikke at fordoble omkostningen unødigt.
VERIFY_ROLES = {"architecture", "complex", "reasoning", "implementation", "planning"}

VERIFY_SYSTEM = """Du er Kronos' kvalitetskontrol. Tjek svaret nedenfor grundigt op imod opgaven.

Kig efter:
- Faktuelle eller logiske fejl
- Ufuldstændig kode (placeholders, "...", manglende imports/funktioner)
- Forkerte beregninger eller syntaksfejl
- Manglende edge cases eller dele af opgaven der ikke er løst

Hvis svaret er korrekt og komplet: svar PRÆCIS "OK" og intet andet.
Hvis ikke: svar med "RETTET:" efterfulgt af en komplet, korrigeret version af svaret.
Vær striks men retfærdig — find kun reelle fejl, opfind ikke problemer."""


async def verify(task: str, role: str, result: AgentResult, system: str = "") -> AgentResult:
    """
    Lader en anden agent tjekke result.content. Returnerer enten
    det originale resultat (hvis OK) eller en korrigeret version.
    Fejler verifikationen selv (ingen tilgængelig reviewer, API-fejl),
    returneres det originale resultat uændret.
    """
    if role not in VERIFY_ROLES or not result.success or not result.content.strip():
        return result

    # Premium-agenter (T1 + CLI) stoler vi på — kontrol-kaldet ville bare
    # fordoble forbruget uden at gøre svaret bedre. Verificér kun de billige.
    from .pool import TIER1
    trusted = {a.name for a in TIER1} | {"claude-code", "codex"}
    if result.name in trusted:
        return result

    from .router import agents_for_role
    agents = agents_for_role(role)
    reviewer = next((a for a in agents if a.name != result.name and a.available), None)
    if not reviewer:
        return result

    review_prompt = (
        f"OPGAVE:\n{task}\n\n"
        f"SVAR FRA {result.name}:\n{result.content}\n\n"
        f"---\nTjek svaret ovenfor."
    )

    try:
        review = await reviewer.run(review_prompt, VERIFY_SYSTEM)
    except Exception:
        return result

    if not review.success:
        return result

    content = review.content.strip()
    if content.upper().startswith("OK"):
        return result

    if content.upper().startswith("RETTET:"):
        corrected = content[len("RETTET:"):].strip()
        if corrected:
            return AgentResult(
                name=f"{result.name}+{reviewer.name}",
                role=role,
                content=corrected,
                success=True,
            )

    return result
