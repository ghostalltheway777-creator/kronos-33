import asyncio
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.live import Live
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn
from rich.text import Text
from .pool import AGENTS, TIER1, TIER2, TIER3
from .router import agents_for_role
from .planner import plan
from .executor import execute

console = Console()


def show_team() -> None:
    table = Table(title="[bold cyan]Kronos Agent Team[/]", border_style="cyan")
    table.add_column("Agent", style="cyan bold")
    table.add_column("Model", style="dim")
    table.add_column("Rolle", style="yellow")
    table.add_column("Provider", style="green")
    table.add_column("Tier", style="magenta")
    table.add_column("Limit/dag", justify="right")
    table.add_column("✓", justify="center")

    provider_map = {
        "integrate.api.nvidia.com": "NVIDIA NIM",
        "generativelanguage.googleapis.com": "Google",
        "api.groq.com": "Groq",
        "api.mistral.ai": "Mistral",
    }

    tier_labels = {**{a: "T1 Premium" for a in TIER1},
                   **{a: "T2 Workhorse" for a in TIER2},
                   **{a: "T3 Hurtig" for a in TIER3}}

    for agent in AGENTS:
        provider = next(
            (v for k, v in provider_map.items() if k in agent._client.base_url.host),
            "Unknown",
        )
        limit  = str(agent.daily_limit) if agent.daily_limit else "ubegr."
        status = "[green]✓[/]" if agent.available else "[red]✗[/]"
        tier   = tier_labels.get(agent, "")
        table.add_row(agent.name, agent.model[:22], agent.role, provider, tier, limit, status)

    # Tilføj CLI agenter til samme tabel
    from .pool import CLI_AGENTS
    for agent in CLI_AGENTS:
        status = "[green]✓[/]" if agent.available else "[yellow]~[/]"
        table.add_row(agent.name, "CLI", agent.role, "Lokal", "T1 Premium", "ubegr.", status)

    total = len(AGENTS) + sum(1 for a in CLI_AGENTS if a.available)
    console.print(table)
    console.print(f"\n[bold cyan]{total} agenter klar[/] — dit personlige programmerings-firma")


def show_org() -> None:
    """Vis hele virksomheds-strukturen: 3 divisioner, 100 medlemmer."""
    from . import divisions
    s = divisions.summary()
    console.print(Panel(f"[bold white]🎩 Kronos Company — {s['total_slots']} agent-pladser på "
                        f"{s['real_models']} virkende modeller[/]\n[dim]{s['note']}[/]",
                        border_style="cyan"))
    table = Table(border_style="cyan")
    table.add_column("Division", style="bold")
    table.add_column("Medlemmer", justify="center")
    table.add_column("Ledelse")
    table.add_column("Subteams")
    for div, info in s["divisions"].items():
        tc = info["teams"]
        lead = "chef · underchef · opfølger"
        subs = ", ".join(f"{k} {v}" for k, v in tc.items() if k != "ledelse")
        table.add_row(f"{info['emoji']} {info['name']}", str(info["members"]), lead, subs)
    console.print(table)
    console.print("\n[dim]Kør flere projekter samtidigt:[/] [bold]python main.py company \"stort mål\"[/]")


async def run_company(goal: str) -> None:
    """Hoved-chefen: split ét mål i delprojekter og kør dem parallelt på divisionerne."""
    from . import company, divisions

    console.print(Panel(f"[bold white]{goal}[/]",
                        title="[cyan bold]🎩 Kronos Company — Hoved-chef + 3 divisioner[/]",
                        border_style="cyan"))
    EMO = {d: spec["emoji"] for d, spec in divisions.DIVISIONS.items()}

    async def emit(kind, data):
        if kind == "projects":
            console.print(f"\n[bold]CEO delte målet i {len(data)} projekt(er):[/]")
            for i, p in enumerate(data, 1):
                console.print(f"  {i}. {p[:80]}{'...' if len(p) > 80 else ''}")
        elif kind == "project_start":
            console.print(f"\n[bold]{EMO.get(data['division'],'')} {data['name']}[/] → {data['project'][:70]}")
        elif kind == "division":
            k, d = data["kind"], data["data"]
            if k == "exec":
                console.print(f"   {EMO.get(data['division'],'')} ⚙ kørsel: {'[green]✓ grøn[/]' if d['passed'] else '[red]✗[/]'}")
            elif k == "escalate":
                console.print(f"   {EMO.get(data['division'],'')} [magenta]⤴ eskalerer [{d['id']}] → {d['to_team']}[/]")
        elif kind == "project_done":
            f = data["followup"]
            console.print(f"\n[bold]{EMO.get(data['division'],'')} {data['name']} færdig:[/] "
                          f"{data['accepted']}/{data['total']} godkendt · "
                          f"opfølger: {'[green]✓[/]' if f['ok'] else '[yellow]⚠[/]'} {f['summary'][:60]}")
        elif kind == "ceo_done":
            color = "green" if data["all_ok"] else "yellow"
            console.print(f"\n[bold {color}]🎩 CEO-status: {data['accepted']}/{data['total']} på tværs af "
                          f"{data['projects']} projekt(er) — {'alt grønt ✓' if data['all_ok'] else 'noget udestår ⚠'}[/]")

    with console.status("[bold green]Divisionerne arbejder parallelt...[/]"):
        result = await company.run(goal)

    console.print("\n[bold green]Leverancer pr. division:[/]")
    for r in result["projects"]:
        ex = r["report"].get("execution", {})
        run_icon = "[green]✓ grøn[/]" if ex.get("passed") else ("[red]✗[/]" if ex.get("ran") else "[dim]ikke kørt[/]")
        console.print(Panel(
            f"[dim]{r['project'][:120]}[/]\n\nKørsel: {run_icon} · "
            f"Sandbox: {ex.get('sandbox','')}\nOpfølger: {r['followup']['summary']}",
            title=f"{EMO.get(r['division'],'')} {r['division_name']} — {r['report'].get('accepted',0)}/{r['report'].get('total',0)} godkendt",
            border_style="green" if r["followup"].get("ok") else "yellow",
        ))


async def run_eval() -> None:
    """Mål systemets reelle kvalitet: kør orchestra mod kendte opgaver og se
    hvor mange der ender med kode der består sine egne tests (ægte kørsel)."""
    from . import eval as kronos_eval

    console.print(Panel("[bold white]Kronos Eval — måler reel kvalitet via ægte kørsel[/]",
                        border_style="magenta"))
    with console.status("[bold green]Kører eval-opgaver gennem orchestra...[/]"):
        res = await kronos_eval.run_eval()

    table = Table(title="[bold magenta]Eval-resultat[/]", border_style="magenta")
    table.add_column("", justify="center")
    table.add_column("Opgave")
    table.add_column("Godkendt", justify="center")
    table.add_column("Runder", justify="center")
    for r in res["rows"]:
        icon = "[green]✓[/]" if r["passed"] else "[red]✗[/]"
        table.add_row(icon, r["goal"], f"{r['accepted']}/{r['total']}", str(r["rounds"]))
    console.print(table)
    color = "green" if res["score"] >= 80 else ("yellow" if res["score"] >= 50 else "red")
    console.print(f"\n[bold {color}]Score: {res['score']}%[/] "
                  f"({res['passed']}/{res['total']} bestod ægte kørsel)")


async def run_orchestra(goal: str, files: list[str] = None) -> None:
    """Chef + Underchef-flow: Chefen uddeler til teams, agenterne arbejder
    parallelt (op til 25 ad gangen), Underchefen kvalitetssikrer i loop."""
    from . import orchestra, teams

    console.print(
        Panel(f"[bold white]{goal}[/]", title="[cyan bold]Kronos Orchestra — Chef + Underchef[/]",
              border_style="cyan")
    )

    full_goal = goal
    if files:
        from .files import inject_files
        with console.status(f"[bold green]Konverterer {len(files)} fil(er)...[/]"):
            full_goal = inject_files(goal, files)

    emoji = {t: s["emoji"] for t, s in teams.TEAMS.items()}

    async def emit(kind, data):
        if kind == "plan":
            console.print(f"\n[bold]Chefen uddelte {len(data)} opgaver:[/]\n")
            for it in data:
                e = emoji.get(it["team"], "•")
                deps = f" [dim](venter på {it['depends_on']})[/]" if it["depends_on"] else " [dim](parallel)[/]"
                fs = f" [dim]{it['files']}[/]" if it.get("files") else ""
                console.print(f"  [cyan][{it['id']}][/] {e} [yellow]{it['team']}[/]{deps}{fs}\n"
                              f"      {it['task'][:80]}{'...' if len(it['task'])>80 else ''}")
        elif kind == "dedup":
            console.print(f"\n[dim]Ledger fjernede {len(data)} dobbeltopgave(r): {data}[/]")
        elif kind == "round":
            console.print(f"\n[bold green]▶ Runde {data['round']}[/] — kører {len(data['ran'])} opgave(r): {data['ran']}")
        elif kind == "exec":
            icon = "[green]✓ kørte grønt[/]" if data["passed"] else "[red]✗ fejlede[/]"
            tests = (" [dim](pytest: " + ("pass" if data["tests_passed"] else "fail") + ")[/]") if data["tests_ran"] else ""
            fails = f" [yellow]fejl-items: {data['failed_items']}[/]" if data.get("failed_items") else ""
            console.print(f"      [bold]⚙ Ægte kørsel:[/] {icon}{tests}{fails}")
        elif kind == "escalate":
            console.print(f"      [magenta]⤴ Selv-heling: opgave [{data['id']}] eskaleret til "
                          f"{emoji.get(data['to_team'],'')} {data['to_team']} (rolle {data['to_role']}) "
                          f"efter {data['streak']} fejl[/]")
        elif kind == "verdicts":
            for tid, v in data.items():
                icon = "[green]✓[/]" if v["status"] == "accept" else "[yellow]↻ lav om[/]"
                fb = f" [dim]— {v['feedback'][:60]}[/]" if v["status"] != "accept" and v.get("feedback") else ""
                console.print(f"      Underchef [{tid}]: {icon}{fb}")
        elif kind == "done":
            console.print(f"\n[bold]Underchef-dom:[/] {data['accepted']}/{data['total']} godkendt "
                          f"efter {data['rounds']} runde(r)")

    with console.status("[bold green]Chef + teams + underchef arbejder...[/]"):
        report = await orchestra.run(full_goal, emit=emit)

    console.print("\n[bold green]Endelige resultater:[/]\n")
    for it in report["items"]:
        ok = it["status"] == "accept"
        icon = "[green]✓[/]" if ok else "[yellow]↻[/]"
        e = emoji.get(it["team"], "•")
        console.print(
            Panel(
                it["output"] or "[dim](intet output)[/]",
                title=f"{icon} [{it['id']}] {e} [cyan]{it['agent'] or '?'}[/] [yellow]{it['team']}[/] — {it['task'][:45]}",
                border_style="green" if ok else "yellow",
            )
        )
    ex = report.get("execution", {})
    if ex.get("ran"):
        icon = "[green]✓ koden kører grønt[/]" if ex.get("passed") else "[red]✗ koden fejler stadig[/]"
        console.print(f"\n[bold]⚙ Ægte kørsel:[/] {icon}  [dim]sandbox: {ex.get('sandbox','')}[/]")
    console.print(f"[bold cyan]{report['accepted']}/{report['total']} opgaver godkendt af underchefen "
                  f"({report['rounds']} runde(r)).[/]")


async def run_task(task: str, files: list[str] = None, autonomous: bool = True) -> None:
    console.print(
        Panel(
            f"[bold white]{task}[/]",
            title="[cyan bold]Kronos[/]",
            border_style="cyan",
        )
    )

    if autonomous:
        console.print("[dim]Autonom mode — agenter godkender selv[/]\n")

    # Injekter filer via MarkItDown
    full_task = task
    if files:
        from .files import inject_files
        with console.status(f"[bold green]Konverterer {len(files)} fil(er) med MarkItDown...[/]"):
            full_task = inject_files(task, files)
        saved = len(task)
        after = len(full_task)
        console.print(f"[dim]Filer konverteret → markdown ({after} tegn)[/]\n")

    # Plan
    with console.status("[bold green]Planlægger opgave...[/]"):
        subtasks = await plan(full_task)

    console.print(f"[bold]Plan:[/] {len(subtasks)} subtasks\n")
    for s in subtasks:
        agents = agents_for_role(s.role)
        agent_name = agents[0].name if agents else "?"
        deps = f" (venter på {s.depends_on})" if s.depends_on else " [dim](parallel)[/]"
        console.print(
            f"  [cyan][{s.id}][/] {s.task[:70]}{'...' if len(s.task) > 70 else ''}\n"
            f"      → [yellow]{agent_name}[/] [{s.role}]{deps}"
        )

    console.print()

    # Eksekver
    with console.status("[bold green]Agenter arbejder parallelt...[/]"):
        results = await execute(subtasks, task=full_task)

    # Vis resultater
    console.print("\n[bold green]Resultater:[/]\n")
    for exec_result in results:
        status_icon = "[green]✓[/]" if exec_result.result.success else "[red]✗[/]"
        console.print(
            Panel(
                exec_result.result.content if exec_result.result.success
                else f"[red]Fejl: {exec_result.result.error}[/]",
                title=f"{status_icon} [{exec_result.subtask_id}] "
                      f"[cyan]{exec_result.result.name}[/] — {exec_result.subtask_task[:50]}",
                border_style="green" if exec_result.result.success else "red",
            )
        )
