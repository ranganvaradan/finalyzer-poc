"""FastAPI surface — upload, run, view output."""

from __future__ import annotations

import json

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .pipeline import bootstrap, run_onboarding, run_period

app = FastAPI(title="Finalyzer POC API", version="0.1.0")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"],
)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/seed")
def seed_endpoint(
    entity: str = "TVS",
    name: str = "TVS Motor Company Limited",
    period: str = "Mar25",
    year: int = 2025,
) -> dict:
    counts = bootstrap(entity, name, period, year)
    return {"seeded": counts}


@app.post("/onboard/{entity}/{period}")
def onboard_endpoint(entity: str, period: str) -> dict:
    return run_onboarding(entity, period)


@app.post("/run/{entity}/{period}")
def run_endpoint(entity: str, period: str) -> dict:
    return run_period(entity, period)


@app.get("/output/{entity}/{period}")
def get_output(entity: str, period: str) -> dict:
    path = settings.output_dir / f"{entity}_{period}_output.json"
    if not path.exists():
        raise HTTPException(404, f"No output for {entity}/{period} — run first.")
    return json.loads(path.read_text())


@app.get("/notes/{entity}/{period}/{note_no}")
def get_note(entity: str, period: str, note_no: int) -> dict:
    data = get_output(entity, period)
    n = data["notes"].get(str(note_no))
    if not n:
        raise HTTPException(404, f"Note {note_no} not in output.")
    return n
