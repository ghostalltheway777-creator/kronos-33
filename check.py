#!/usr/bin/env python3
"""
python check.py — vis hvilke agenter der er klar med aktuelle API-nøgler.
"""
import os, sys
sys.path.insert(0, str(__import__('pathlib').Path(__file__).parent))
os.environ.setdefault("PYTHONUTF8", "1")

from rich.console import Console
from rich.table import Table
from rich import box
from kronos.pool import AGENTS, CLI_AGENTS, TIER1, TIER2, TIER3

console = Console()
tier_map = {
    **{a.name: ("T1", "yellow") for a in TIER1},
    **{a.name: ("T2", "blue")   for a in TIER2},
    **{a.name: ("T3", "green")  for a in TIER3},
}

keys_needed = {
    "NVIDIA_API_KEY":      [],
    "GOOGLE_API_KEY":      [],
    "GROQ_API_KEY":        [],
    "MISTRAL_API_KEY":     [],
    "GITHUB_TOKEN":        [],
    "OPENROUTER_API_KEY":  [],
    "CEREBRAS_API_KEY":    [],
    "COHERE_API_KEY":      [],
    "HUGGINGFACE_TOKEN":   [],
    "SAMBANOVA_API_KEY":   [],
}
for a in AGENTS:
    if a.api_key_env in keys_needed:
        keys_needed[a.api_key_env].append(a.name)

t = Table(title="[bold cyan]Kronos — Agent Status[/]",
          box=box.ROUNDED, border_style="cyan")
t.add_column("Agent",    style="bold")
t.add_column("Rolle",    style="dim")
t.add_column("Tier")
t.add_column("Nøgle",    style="dim")
t.add_column("Status",   justify="center")

ready = blocked = 0
for a in AGENTS:
    tier_lbl, tier_color = tier_map.get(a.name, ("T3","green"))
    has_key = bool(os.environ.get(a.api_key_env))
    if has_key:
        status = "[green]✓ Klar[/]"; ready += 1
    else:
        status = f"[red]✗ Mangler {a.api_key_env}[/]"; blocked += 1
    t.add_row(a.name, a.role, f"[{tier_color}]{tier_lbl}[/]", a.api_key_env, status)

for a in CLI_AGENTS:
    t.add_row(a.name, a.role, "[yellow]T1[/]", "CLI", "[green]✓ Klar[/]" if a.available else "[dim]~ Ikke fundet[/]")

console.print(t)
console.print(f"\n[bold green]{ready} agenter klar[/]  |  [red]{blocked} mangler nøgle[/]")

# Vis manglende nøgler
missing = {k: v for k, v in keys_needed.items() if not os.environ.get(k)}
if missing:
    console.print("\n[bold yellow]Manglende API-nøgler:[/]")
    for key, agents in missing.items():
        console.print(f"  [dim]{key}[/] → {', '.join(agents)}")
    console.print("\nGem nøgler med PowerShell:")
    for key in missing:
        console.print(f"  [cyan][System.Environment]::SetEnvironmentVariable('{key}','DIN-NØGLE','User')[/]")
else:
    console.print("\n[bold green]Alle nøgler konfigureret — Kronos er fuldt operationelt![/]")

# GBrain status
ze = os.environ.get("ZEROENTROPY_API_KEY")
gbrain_status = "[green]✓ Aktiv[/]" if ze else "[yellow]~ Mangler ZEROENTROPY_API_KEY (gratis: dashboard.zeroentropy.dev)[/]"
console.print(f"\n[bold]GBrain shared memory:[/] {gbrain_status}")
