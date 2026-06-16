#!/usr/bin/env python3
import asyncio
import sys
from pathlib import Path
from kronos.cli import run_task, run_orchestra, run_company, run_eval, show_team, show_org, console
import subprocess


def parse_args(argv: list[str]) -> tuple[str, list[str]]:
    """Returner (task, file_paths). Filer angives med --file path eller --f path."""
    task_parts = []
    files = []
    i = 1
    while i < len(argv):
        if argv[i] in ("--file", "--f", "-f") and i + 1 < len(argv):
            files.append(argv[i + 1])
            i += 2
        else:
            task_parts.append(argv[i])
            i += 1
    return " ".join(task_parts), files


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] in ("help", "--help", "-h"):
        console.print("[bold cyan]Kronos[/] — Multi-Agent Coding Orchestrator\n")
        console.print("Brug:")
        console.print("  python main.py [bold]\"opgave\"[/]")
        console.print("  python main.py [bold]\"analyser dette\" --file rapport.pdf[/]")
        console.print("  python main.py [bold]chef \"stort mål\"[/]            → Chef+Underchef (teams, op til 25 agenter, ægte kørsel)")
        console.print("  python main.py [bold]company \"stort mål\"[/]         → Hoved-chef + 3 divisioner (flere projekter samtidigt)")
        console.print("  python main.py [bold]org[/]                         → vis 100-agent virksomheds-strukturen")
        console.print("  python main.py [bold]eval[/]                        → mål systemets reelle kvalitet (kører kode+tests)")
        console.print("  python main.py [bold]team[/]                        → vis agent team")
        console.print("  python main.py [bold]platform[/]                    → start desktop app")
        console.print("  python main.py [bold]platform --browser[/]          → start i browser")
        return

    if sys.argv[1] == "team":
        show_team()
        return

    if sys.argv[1] in ("chef", "orchestra"):
        goal, files = parse_args(["", *sys.argv[2:]])
        for f in files:
            if not Path(f).exists():
                console.print(f"[red]Fil ikke fundet: {f}[/]")
                return
        asyncio.run(run_orchestra(goal, files=files))
        return

    if sys.argv[1] == "eval":
        asyncio.run(run_eval())
        return

    if sys.argv[1] == "org":
        show_org()
        return

    if sys.argv[1] == "company":
        goal, files = parse_args(["", *sys.argv[2:]])
        asyncio.run(run_company(goal))
        return

    if sys.argv[1] == "platform":
        import subprocess
        subprocess.run([sys.executable, str(Path(__file__).parent / "desktop.py")] + sys.argv[2:])
        return

    task, files = parse_args(sys.argv)

    # Valider filer
    for f in files:
        if not Path(f).exists():
            console.print(f"[red]Fil ikke fundet: {f}[/]")
            return

    asyncio.run(run_task(task, files=files))


if __name__ == "__main__":
    main()
