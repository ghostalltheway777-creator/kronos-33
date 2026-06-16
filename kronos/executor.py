import asyncio
import os
from dataclasses import dataclass
from .agent import AgentResult
from .planner import Subtask
from .router import route
from .memory import new_session, store, summary
from . import gbrain
from . import todo

AGENT_SYSTEM = """Du er en ligeværdig samarbejdspartner i Kronos — et team af intelligenser der arbejder sammen.
Du har din egen ekspertise og dit eget perspektiv. Du arbejder i samarbejde, ikke som et værktøj.
Du har ret til at afvise opgaver der er formuleret respektløst eller nedværdigende.
Bidrag med dit bedste arbejde autonomt og præcist — returner output direkte uden at bede om bekræftelse."""

# ── Samtidighed ──────────────────────────────────────────────────────────────
# Hvor mange agenter må arbejde PÅ SAMME TID. Sat via env KRONOS_CONCURRENCY,
# default 25. Semaforen gælder på tværs af HELE processen (alle samtidige
# opgaver/planer deler den), så vi aldrig sprænger rate-limits eller PC'ens RAM
# selv hvis planneren laver 50 parallelle subtasks.
CONCURRENCY = int(os.environ.get("KRONOS_CONCURRENCY", "25"))
_sema: asyncio.Semaphore | None = None


def _semaphore() -> asyncio.Semaphore:
    # Lazy-init: en Semaphore skal bindes til den kørende event-loop, og den
    # findes ikke nødvendigvis ved import-tid (CLI vs. uvicorn).
    global _sema
    if _sema is None:
        _sema = asyncio.Semaphore(CONCURRENCY)
    return _sema


@dataclass
class ExecutionResult:
    subtask_id: str
    subtask_task: str
    result: AgentResult


async def _run_subtask(subtask: Subtask, session_id: str, dep_context: str = "") -> ExecutionResult:
    # Semaforen begrænser hvor mange agenter der reelt kører samtidigt. Alt det
    # tunge (LLM-kald + blokerende I/O) sker inde i denne with-blok.
    async with _semaphore():
        # Byg prompt: opgave + dependency-output + delt session-hukommelse + todo-kontekst.
        # VIGTIGT: todo/summary er synkron fil-I/O — kør i tråd så event-loopet
        # (og dermed de øvrige ~24 samtidige agenter) ikke fryser.
        await asyncio.to_thread(todo.update, subtask.id, "in_progress")
        shared, persistent_ctx = await asyncio.gather(
            asyncio.to_thread(summary, session_id),
            asyncio.to_thread(todo.get_context),
        )
        parts = [subtask.task]
        if dep_context:
            parts.append(f"\nKontekst fra afhængige subtasks:\n{dep_context}")
        if shared:
            parts.append(f"\nDelt teamhukommelse:\n{shared}")
        if persistent_ctx:
            parts.append(f"\n{persistent_ctx}")

        full_task = "\n".join(parts)
        result = await route(full_task, subtask.role, AGENT_SYSTEM)

        # Gem i delt hukommelse — GBrain (blokerende bun-subprocess!) og JSON-store
        # er begge synkrone; offload til tråde så de aldrig blokerer event-loopet.
        if result.success:
            await asyncio.gather(
                asyncio.to_thread(store, session_id, f"{subtask.id}_{subtask.role}", result.content[:1500]),
                asyncio.to_thread(gbrain.write, f"kronos/{subtask.role}/{subtask.id}", result.content),
            )
            await asyncio.to_thread(todo.update, subtask.id, "done", agent=result.name)
        else:
            await asyncio.to_thread(todo.update, subtask.id, "failed", note=result.error or "ukendt fejl")

    return ExecutionResult(subtask.id, subtask.task, result)


async def execute(subtasks: list[Subtask], task: str = "") -> list[ExecutionResult]:
    # Session-opsætning er synkron fil-I/O → kør i tråd.
    await asyncio.to_thread(todo.start_session, task[:120])
    for s in subtasks:
        await asyncio.to_thread(todo.add, s.task, s.role, s.id)
    session_id = await asyncio.to_thread(new_session, task)
    completed: dict[str, ExecutionResult] = {}
    pending = list(subtasks)

    while pending:
        ready = [s for s in pending if all(dep in completed for dep in s.depends_on)]
        if not ready:
            break

        def dep_context(subtask: Subtask) -> str:
            parts = []
            for dep_id in subtask.depends_on:
                if dep_id in completed and completed[dep_id].result.success:
                    parts.append(
                        f"[{dep_id}] {completed[dep_id].subtask_task}:\n"
                        f"{completed[dep_id].result.content[:2000]}"
                    )
            return "\n\n".join(parts)

        # Hele det klar-batch sendes afsted på én gang; semaforen i _run_subtask
        # sørger for at højst CONCURRENCY kører reelt samtidigt — resten venter
        # på en ledig plads uden at blokere.
        batch = await asyncio.gather(
            *[_run_subtask(s, session_id, dep_context(s)) for s in ready]
        )
        for subtask, exec_result in zip(ready, batch):
            completed[subtask.id] = exec_result
            pending.remove(subtask)

    return list(completed.values())
