"""
Kronos teams — agenterne grupperet i specialist-teams.

Roller (router.py) siger HVAD en agent er god til. Teams siger HVEM der hører
sammen og hvem der er team-lead. Chefen (orchestra.py) uddeler arbejde til et
TEAM; teamets lead får første forsøg, resten er backup/parallel-kapacitet.

Et team er bevidst defineret via ROLLER (ikke en fast navneliste), så alle ~38
agenter automatisk hører til et team — og nye agenter tilføjet i pool.py samler
sig selv op i det rigtige team uden ændringer her.
"""
from .router import ROLE_PRIORITY
from .pool import get_agent, CLI_AGENTS, all_agents

# ── Team-definitioner ────────────────────────────────────────────────────────
# lead  = navnet på den agent der får første forsøg på teamets opgaver
# roles = de router-roller dette team dækker (medlemmer udledes herfra)
TEAMS: dict[str, dict] = {
    "architects": {
        "emoji": "🏛️",
        "desc":  "Design, arkitektur, svær logik, planlægning",
        "lead":  "claude-code",
        "roles": ["architecture", "planning", "complex", "reasoning", "long_context"],
    },
    "builders": {
        "emoji": "🔨",
        "desc":  "Skriver koden — implementering og integrationer",
        "lead":  "cf-qwen-coder",
        "roles": ["implementation", "tool_calling"],
    },
    "testers": {
        "emoji": "🧪",
        "desc":  "Tests, code review, kvalitetskontrol",
        "lead":  "gh-gpt4o",
        "roles": ["testing", "review"],
    },
    "researchers": {
        "emoji": "🔭",
        "desc":  "Web-research, informationsindsamling, RAG",
        "lead":  "groq-compound",
        "roles": ["research", "rag"],
    },
    "fast_strike": {
        "emoji": "⚡",
        "desc":  "Bulk, boilerplate, hurtige svar i mængde",
        "lead":  "groq-llama",
        "roles": ["fast", "bulk", "boilerplate", "general"],
    },
}

# Team der får roller vi ikke har mappet eksplicit.
DEFAULT_TEAM = "fast_strike"


def _resolve(name: str):
    """Navn → agent-objekt (både API- og CLI-agenter)."""
    api = get_agent(name)
    if api:
        return api
    return next((a for a in CLI_AGENTS if a.name == name), None)


def _role_to_team() -> dict[str, str]:
    mapping: dict[str, str] = {}
    for team, spec in TEAMS.items():
        for role in spec["roles"]:
            mapping.setdefault(role, team)
    return mapping


def team_for_role(role: str) -> str:
    """Hvilket team ejer denne rolle."""
    return _role_to_team().get(role, DEFAULT_TEAM)


def all_teams() -> list[str]:
    return list(TEAMS.keys())


def roster(team: str, available_only: bool = True) -> list:
    """Teamets agenter, lead først, derefter i rolle-prioriteret rækkefølge.
    Bygges ud fra teamets roller (union, dedup) — samme kilde som routeren."""
    spec = TEAMS.get(team)
    if not spec:
        return []
    seen: set[str] = set()
    ordered: list = []

    def add(name: str):
        if name and name not in seen:
            agent = _resolve(name)
            if agent is not None and (not available_only or agent.available):
                seen.add(name)
                ordered.append(agent)

    add(spec["lead"])
    for role in spec["roles"]:
        for name in ROLE_PRIORITY.get(role, []):
            add(name)
    return ordered


def lead_agent(team: str):
    """Teamets lead — eller den bedste ledige agent hvis lead'en er nede."""
    lead = _resolve(TEAMS.get(team, {}).get("lead", ""))
    if lead is not None and lead.available:
        return lead
    r = roster(team)
    return r[0] if r else None


def lead_role(team: str) -> str:
    """Den primære rolle Chefen bør bruge når den uddeler til dette team."""
    roles = TEAMS.get(team, {}).get("roles", ["general"])
    return roles[0] if roles else "general"


def summary() -> dict:
    """Team-oversigt til dashboard: lead, antal ledige agenter, medlemsnavne."""
    out: dict[str, dict] = {}
    for team, spec in TEAMS.items():
        members = roster(team)
        lead = lead_agent(team)
        out[team] = {
            "emoji": spec["emoji"],
            "desc": spec["desc"],
            "lead": lead.name if lead else None,
            "available": len(members),
            "members": [a.name for a in members],
        }
    return out
