"""
Kronos sundhedstjek — pinger hver agent ved opstart og markerer de døde,
så routeren og planlæggeren aldrig spilder tid på agenter med dødt model-ID
eller manglende nøgle. Dette er den primære grund til at planlægning før
føltes som "en krig": kæden prøvede gpt5/deepseek-pro som fejlede, før den
landede på en agent der virkede.

Kører asynkront og parallelt — hele sweepet tager ca. så lang tid som den
langsomste enkelt-agent (få sekunder), ikke summen.
"""
import asyncio
import time

from openai import AsyncOpenAI

from .pool import AGENTS
from .agent import OllamaAgent

# Lille, billig prompt. Vi er ligeglade med svaret — kun om kaldet lykkes.
PING = "Svar kun med ordet: OK"
PING_TIMEOUT = 8  # sek pr. agent — kort, så døde/hængende agenter ikke trækker tjekket


async def _probe(agent) -> tuple[str, bool, str]:
    """Ping én agent med en FRISK, kortlivet klient (max_retries=0) — så vi
    ALDRIG rører agentens delte klient (bundet til serverens event-loop) og
    aldrig udløser de lange interne retries der ellers fryser loopet.
    Skriver kun resultatet til agentens sundhedsflag (simple attribut-skriv)."""
    if not agent.api_key_configured:
        return agent.name, False, agent.availability_reason

    # Byg en ny klient mod samme endpoint — bundet til DETTE loop, kastes væk bagefter
    base_url = agent._base_url
    key = "ollama" if isinstance(agent, OllamaAgent) else agent._api_key
    client = AsyncOpenAI(base_url=base_url, api_key=key or "missing",
                         timeout=PING_TIMEOUT, max_retries=0)
    try:
        await asyncio.wait_for(
            client.chat.completions.create(
                model=agent.model,
                messages=[{"role": "user", "content": PING}],
                max_tokens=5,
            ),
            timeout=PING_TIMEOUT,
        )
    except asyncio.TimeoutError:
        agent._record_failure("timeout")
        return agent.name, False, "timeout"
    except Exception as e:
        agent._record_failure(str(e))
        return agent.name, False, str(e)[:80]
    finally:
        try:
            await client.close()
        except Exception:
            pass
    agent._record_success(0.0)
    return agent.name, True, "ok"


# Maks. samtidige pings — holder GIL/event-loop fra at blive mættet så resten
# af serveren (og desktop.py's _wait) forbliver responsiv under tjekket.
_MAX_CONCURRENT = 6


async def check_all(log=None) -> dict:
    """Pinger alle API-agenter med begrænset samtidighed. Returnerer en oversigt.
    `log` er en valgfri async callback(msg, level) til live-status i UI'en."""
    t0 = time.time()
    sem = asyncio.Semaphore(_MAX_CONCURRENT)

    async def _bounded(agent):
        async with sem:
            return await _probe(agent)

    results = await asyncio.gather(*[_bounded(a) for a in AGENTS])
    alive = [n for n, ok, _ in results if ok]
    dead = [(n, msg) for n, ok, msg in results if not ok]
    elapsed = round(time.time() - t0, 1)

    if log:
        await log(f"Sundhedstjek: {len(alive)}/{len(AGENTS)} agenter klar ({elapsed}s)", "success")
        for name, msg in dead:
            await log(f"  ✗ {name}: {msg}", "warn")

    return {
        "alive": alive,
        "dead": dead,
        "total": len(AGENTS),
        "alive_count": len(alive),
        "elapsed": elapsed,
    }


def summary() -> list[dict]:
    """Øjebliksbillede af alle agenters sundhed til /api/agents og dashboard."""
    out = []
    for a in AGENTS:
        if a._dead:
            state = "dead"
        elif a._disabled_until and time.time() < a._disabled_until:
            state = "cooldown"
        elif a.available:
            state = "ready"
        else:
            state = "unavailable"
        out.append({
            "name": a.name,
            "model": a.model,
            "role": a.role,
            "state": state,
            "reliability": round(a.reliability, 3),
            "latency": round(a._latency_ema, 2) if a._latency_ema else None,
            "calls": a._total_calls,
            "reason": a._dead_reason if a._dead else a.availability_reason,
        })
    return out
