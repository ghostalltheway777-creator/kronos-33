"""
Kronos Divisions — virksomheds-strukturen over orchestra-laget.

    🎩 HOVED-CHEF (CEO, company.py) fordeler projekter ud på 3 divisioner.
    Hver DIVISION er en selvstændig arbejds-lane med:
        • chef        (planlægger + uddeler — orchestra-chefen)
        • underchef   (kvalitetssikrer — orchestra-underchefen)
        • opfølger    (sidste audit: er ALT leveret, hænger det sammen?)
        • subteams    (architects/builders/testers/researchers/fast_strike)

100 navngivne medlemmer: 1 🎩 hoved-chef (CEO) + 3×33 i divisionerne (33 er
master-tallet — alle tre divisioner er lige store). Hver division får sin
ledelse (chef/underchef/opfølger) fra TIER1 ("de tunge": kimi, deepseek-pro,
gpt5, o3, grok3, glm5 osv.), og hvert subteam i hver division får MINDST ét
TIER1-medlem — resten bindes round-robin til de modeller der FAKTISK virker,
så roster'en afspejler virkeligheden, ikke døde ID'er. Når flere divisioner
kører hver sit projekt, arbejder hele firmaet på flere projekter på én gang.
"""
from . import teams
from . import pool

# Tre generelle divisioner — hver kan tage et hvilket som helst projekt, så de
# kan køre forskellige projekter parallelt.
DIVISIONS: dict[str, dict] = {
    "alpha": {
        "emoji": "🟥", "name": "Division Alpha",
        "chief_role": "architecture", "underchief_role": "review", "followup_role": "reasoning",
    },
    "bravo": {
        "emoji": "🟩", "name": "Division Bravo",
        "chief_role": "planning", "underchief_role": "review", "followup_role": "reasoning",
    },
    "charlie": {
        "emoji": "🟦", "name": "Division Charlie",
        "chief_role": "architecture", "underchief_role": "review", "followup_role": "complex",
    },
}

SLOTS = {"alpha": 33, "bravo": 33, "charlie": 33}   # 3×33 = 99 + 1 CEO = 100
LEADERSHIP = ("chef", "underchef", "opfølger")


def _available_models() -> list[str]:
    """Navne på agenter der reelt kan bruges (nøgle sat, ikke død/limit)."""
    names = [a.name for a in pool.all_agents()]
    return names or ["(ingen ledige agenter)"]


def _heavy_models() -> list[str]:
    """Navne på TIER1 ("tunge") agenter — kimi, deepseek-pro, gpt5, o3, osv."""
    names = [a.name for a in pool.TIER1]
    return names or _available_models()


def ceo_model() -> str:
    """Model til 🎩 hoved-chefen — den tungeste/bredeste agent i poolen."""
    return _heavy_models()[0]


def roster() -> dict[str, list[dict]]:
    """3×33 medlemmer fordelt på divisioner. Hvert medlem: {id, role, team, model}.
    De første 3 i hver division er ledelsen (chef/underchef/opfølger), bundet til
    TIER1-modeller. Hvert subteam får desuden mindst ét TIER1-medlem — resten
    bindes round-robin til de modeller der faktisk virker."""
    avail = _available_models()
    heavy = _heavy_models()
    team_names = teams.all_teams()
    out: dict[str, list[dict]] = {}
    n = 0          # round-robin pointer for ordinære medlemmer
    lead_i = 0     # round-robin pointer for ledelse (TIER1)
    heavy_i = 0    # round-robin pointer for subteam-tungvægtere (TIER1)
    for div, spec in DIVISIONS.items():
        slots = SLOTS[div]
        members = []
        team_first: set[str] = set()
        for i in range(slots):
            if i < len(LEADERSHIP):
                model = heavy[lead_i % len(heavy)]
                lead_i += 1
                members.append({"id": f"{div}-{LEADERSHIP[i]}", "role": LEADERSHIP[i],
                                "team": "ledelse", "model": model})
            else:
                team = team_names[(i - len(LEADERSHIP)) % len(team_names)]
                if team not in team_first:
                    team_first.add(team)
                    model = heavy[heavy_i % len(heavy)]
                    heavy_i += 1
                else:
                    model = avail[n % len(avail)]
                    n += 1
                members.append({"id": f"{div}-{team}-{i}", "role": "medlem",
                                "team": team, "model": model})
        out[div] = members
    return out


def summary() -> dict:
    """Org-oversigt til CLI/dashboard."""
    r = roster()
    div_total = sum(len(m) for m in r.values())
    total = div_total + 1  # +1 for hoved-chefen (CEO)
    avail = _available_models()
    heavy = _heavy_models()
    real = len([a for a in pool.all_agents()])
    out = {"total_slots": total, "divisions": {}, "real_models": real,
           "heavy_models": len(heavy),
           "ceo": {"role": "Hoved-chef (CEO)", "model": ceo_model()},
           "note": f"1 hoved-chef + 3×{SLOTS['alpha']} i divisionerne = {total} pladser, "
                   f"fordelt på {real} virkende modeller ({len(heavy)} af dem 'tunge')"}
    for div, spec in DIVISIONS.items():
        members = r[div]
        teamcount: dict[str, int] = {}
        for m in members:
            teamcount[m["team"]] = teamcount.get(m["team"], 0) + 1
        heavy_used = sorted({m["model"] for m in members if m["model"] in heavy})
        out["divisions"][div] = {
            "emoji": spec["emoji"], "name": spec["name"],
            "members": len(members), "teams": teamcount,
            "heavy_models": heavy_used,
        }
    return out
