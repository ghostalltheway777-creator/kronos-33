"""
Personal Prompt Writer — optimerer system-prompts til Kronos-agenter.
Analyserer opgaven og genererer skræddersyede prompts for hvert subtask/rolle.
"""
from __future__ import annotations
from .agent import AgentResult
from .router import route

_WRITER_SYSTEM = """Du er ekspert i prompt engineering til AI-agenter.
Din opgave: skriv en præcis, effektiv system-prompt til en specialist-agent.
- Vær specifik om agentens rolle og ansvarsområde
- Inkluder klare succeskriterier
- Hold det under 200 ord
- Ingen meta-kommentarer — kun selve system-prompten"""


async def write_prompt(role: str, task_context: str) -> str:
    """
    Generer en optimeret system-prompt til en agent med given rolle og kontekst.
    Returnerer prompt-teksten direkte.
    """
    query = f"""Skriv en system-prompt til en AI-agent med rollen: {role}

Opgavekontekst:
{task_context[:600]}

Prompten skal instruere agenten til at udføre {role}-opgaver autonomt og præcist."""

    result = await route(query, "fast", _WRITER_SYSTEM)
    if result.success:
        return result.content.strip()
    # Fallback: generisk prompt
    return (
        f"Du er en specialist i {role}. "
        f"Udfør opgaven præcist og autonomt. Returner kun det færdige output."
    )


async def write_all_prompts(subtasks: list) -> dict[str, str]:
    """
    Generer optimerede prompts til alle subtasks parallelt.
    Returnerer dict: role → prompt
    """
    import asyncio
    roles_seen: set[str] = set()
    unique: list = []
    for s in subtasks:
        if s.role not in roles_seen:
            roles_seen.add(s.role)
            unique.append(s)

    results = await asyncio.gather(*[
        write_prompt(s.role, s.task) for s in unique
    ])

    return dict(zip([s.role for s in unique], results))
