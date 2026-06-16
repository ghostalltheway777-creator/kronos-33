"""
GPT-Researcher integration — autonom web-research agent.
Planlægger sub-spørgsmål, søger parallelt, skriver citeret rapport.
Bruger DuckDuckGo som gratis retriever (ingen API-nøgle krævet).
Med TAVILY_API_KEY bruges Tavily i stedet (bedre kvalitet).
"""
from __future__ import annotations
import asyncio
import os
from .agent import AgentResult

_AVAILABLE: bool | None = None


def is_available() -> bool:
    global _AVAILABLE
    if _AVAILABLE is None:
        try:
            import gpt_researcher  # noqa: F401
            _AVAILABLE = True
        except ImportError:
            _AVAILABLE = False
    return _AVAILABLE


async def research(query: str, max_sections: int = 3) -> AgentResult:
    """
    Kør GPT-Researcher på en query.
    Returnerer en AgentResult med den komplette research-rapport.
    """
    if not is_available():
        return AgentResult(
            name="researcher",
            role="research",
            content="",
            success=False,
            error="gpt-researcher ikke installeret (pip install gpt-researcher)",
        )

    try:
        from gpt_researcher import GPTResearcher

        # Sæt retriever — Tavily hvis nøgle findes, ellers DuckDuckGo (gratis)
        retriever = "tavily" if os.environ.get("TAVILY_API_KEY") else "duckduckgo"

        researcher = GPTResearcher(
            query=query,
            report_type="research_report",
            retriever=retriever,
            verbose=False,
        )

        await researcher.conduct_research()
        report = await researcher.write_report()

        return AgentResult(
            name="researcher",
            role="research",
            content=report,
            success=True,
        )

    except Exception as exc:
        return AgentResult(
            name="researcher",
            role="research",
            content="",
            success=False,
            error=str(exc),
        )


# ── Hurtig hjælpefunktion til router-integration ─────────────────────────────

async def route_research(task: str, _system: str = "") -> AgentResult:
    """Drop-in replacement for route() ved role='research'."""
    return await research(task)
