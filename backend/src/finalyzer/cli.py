"""Command-line entry point — `finalyzer-lite ...`."""

from __future__ import annotations

import json

import typer
from rich.console import Console
from rich.table import Table

from .config import settings
from .pipeline import bootstrap, run_onboarding, run_period

app = typer.Typer(help="Finalyzer POC CLI — seed, onboard, run period.")
console = Console()


@app.command()
def seed(entity: str = "TVS", name: str = "TVS Motor Company Limited",
         period: str = "Mar25", year: int = 2025) -> None:
    """Initialise DB and load taxonomy + GL master + TB + NTB facts."""
    counts = bootstrap(entity, name, period, year)
    table = Table(title=f"Seeded {entity} {period}")
    table.add_column("Table")
    table.add_column("Rows", justify="right")
    for k, v in counts.items():
        table.add_row(k, str(v))
    console.print(table)


@app.command()
def onboard(entity: str = "TVS", period: str = "Mar25") -> None:
    """Run Onboarding Orchestrator (GL-matching + COA coverage report)."""
    res = run_onboarding(entity, period)
    console.print_json(json.dumps(res, default=str, indent=2))


@app.command("run-period")
def run_period_cmd(entity: str = "TVS", period: str = "Mar25") -> None:
    """Run Period Orchestrator end-to-end → generate Note 2/7/14/32."""
    out = run_period(entity, period)
    console.print(f"[green]Run complete.[/green] Entity={entity} Period={period}")
    console.print(f"Quality: {out['quality']['passed']}/{out['quality']['total']} checks PASSED")
    console.print(f"LLM: {out['llm_summary']['total_calls']} calls, "
                  f"{out['llm_summary']['total_tokens_in']}/{out['llm_summary']['total_tokens_out']} tokens")
    console.print(f"Outputs: {settings.output_dir}/{entity}_{period}_output.json + .xlsx")


@app.command()
def show(entity: str = "TVS", period: str = "Mar25", note: int = 2) -> None:
    """Print a note from the latest output JSON."""
    path = settings.output_dir / f"{entity}_{period}_output.json"
    if not path.exists():
        console.print("[red]Run first:[/red] finalyzer-lite run-period")
        raise typer.Exit(code=1)
    data = json.loads(path.read_text())
    n = data["notes"].get(str(note))
    if not n:
        console.print(f"[red]Note {note} not found.[/red] Available: {list(data['notes'].keys())}")
        raise typer.Exit(code=1)
    console.print_json(json.dumps(n, indent=2, default=str))


@app.command()
def serve(host: str = "0.0.0.0", port: int = 8000) -> None:
    """Launch FastAPI server."""
    import uvicorn
    uvicorn.run("finalyzer.api:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    app()
