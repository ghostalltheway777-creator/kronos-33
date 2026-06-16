"""
Kronos Company — HOVED-CHEFEN (CEO) over de 3 divisioner.

To måder at bruge den:
  • run(goal)         — CEO splitter ÉT stort mål i op til 3 uafhængige
                        delprojekter og giver ét til hver division.
  • run_multi(goals)  — du giver flere færdige projekter; ét pr. division.

Hver division kører sit projekt PARALLELT via orchestra.run (chef + underchef +
ægte kørsel). Bagefter laver divisionens OPFØLGER en sidste audit. Den globale
semafor i executor sikrer at den samlede samtidighed (alle projekter tilsammen)
aldrig sprænger rate-limits — projekterne deler det samme agent-budget.
"""
import asyncio
import json
import re

from .router import route
from . import orchestra
from . import divisions

CEO_SYSTEM = """Du er HOVED-CHEFEN (CEO) i Kronos. Du modtager ét stort mål og deler det i
uafhængige DELPROJEKTER der kan løses parallelt af separate divisioner (maks 3).

Svar KUN med valid JSON:
{"projects": ["selvstændigt delprojekt 1", "selvstændigt delprojekt 2"]}

REGLER:
- 1 projekt hvis målet er udeleligt; ellers 2-3 reelt uafhængige delprojekter.
- Hvert delprojekt skal være SELVSTÆNDIGT (en division ser kun sit eget projekt).
- Del kun hvor delene ikke afhænger af hinanden (kan bygges samtidigt)."""

FOLLOWUP_SYSTEM = """Du er OPFØLGEREN i en Kronos-division — den ekstra mand der tjekker at alt
hænger sammen efter chef og underchef. Du får projektets mål + en oversigt over
hvad teamene leverede (inkl. om koden faktisk kørte). Vurdér samlet.

Svar KUN med valid JSON:
{"ok": true, "summary": "kort status", "loose_ends": ["evt. udestående"]}"""


def _extract_json(content: str) -> dict:
    if "```" in content:
        b = content.split("```")[1]
        content = b[4:] if b.startswith("json") else b
    content = content.strip()
    if not content.startswith("{"):
        m = re.search(r"\{.*\}", content, re.DOTALL)
        if m:
            content = m.group(0)
    return json.loads(content)


async def split_into_projects(goal: str, max_projects: int = 3) -> list[str]:
    res = await route(goal, "planning", CEO_SYSTEM, verify_result=False)
    if res.success:
        try:
            projects = [str(p) for p in _extract_json(res.content).get("projects", []) if str(p).strip()]
            if projects:
                return projects[:max_projects]
        except Exception:
            pass
    return [goal]   # kunne ikke splitte → ét projekt


async def _followup(div: str, goal: str, report: dict) -> dict:
    """Divisionens opfølger: sidste audit af hele projektet."""
    spec = divisions.DIVISIONS[div]
    lines = [f"PROJEKT: {goal}", ""]
    for it in report.get("items", []):
        lines.append(f"- [{it['id']}] {it['team']}: {it['status']} "
                     f"({'kode' if it.get('output') else 'intet'})")
    ex = report.get("execution", {})
    lines.append(f"\nÆgte kørsel: {'grøn' if ex.get('passed') else 'ikke grøn' if ex.get('ran') else 'ikke kørt'}")
    res = await route("\n".join(lines), spec["followup_role"], FOLLOWUP_SYSTEM, verify_result=False)
    if res.success:
        try:
            d = _extract_json(res.content)
            return {"ok": bool(d.get("ok")), "summary": d.get("summary", ""),
                    "loose_ends": d.get("loose_ends", [])}
        except Exception:
            pass
    # Fallback: udled fra rapporten
    ok = report.get("accepted", 0) == report.get("total", 0) and report.get("total", 0) > 0
    return {"ok": ok, "summary": f"{report.get('accepted',0)}/{report.get('total',0)} godkendt", "loose_ends": []}


async def run_multi(projects: list[str], emit=None) -> dict:
    """Kør færdige projekter — ét pr. division — PARALLELT."""
    async def _emit(kind, data):
        if emit:
            try:
                await emit(kind, data)
            except Exception:
                pass

    div_names = list(divisions.DIVISIONS.keys())
    await _emit("projects", projects)

    async def _run_one(idx: int, project: str) -> dict:
        div = div_names[idx % len(div_names)]
        spec = divisions.DIVISIONS[div]
        await _emit("project_start", {"division": div, "name": spec["name"], "project": project})

        async def div_emit(kind, data):
            await _emit("division", {"division": div, "kind": kind, "data": data})

        report = await orchestra.run(project, emit=div_emit)
        followup = await _followup(div, project, report)
        await _emit("project_done", {"division": div, "name": spec["name"],
                                     "accepted": report.get("accepted", 0),
                                     "total": report.get("total", 0),
                                     "execution_passed": report.get("execution", {}).get("passed"),
                                     "followup": followup})
        return {"division": div, "division_name": spec["name"], "project": project,
                "report": report, "followup": followup}

    results = await asyncio.gather(*[_run_one(i, p) for i, p in enumerate(projects)])
    accepted = sum(r["report"].get("accepted", 0) for r in results)
    total = sum(r["report"].get("total", 0) for r in results)
    all_green = all(r["followup"].get("ok") for r in results) if results else False
    await _emit("ceo_done", {"projects": len(results), "accepted": accepted, "total": total, "all_ok": all_green})
    return {"projects": results, "accepted": accepted, "total": total, "all_ok": all_green}


async def run(goal: str, emit=None, max_projects: int = 3) -> dict:
    """CEO splitter ét stort mål og kører delprojekterne parallelt på divisionerne."""
    projects = await split_into_projects(goal, max_projects)
    return await run_multi(projects, emit)
