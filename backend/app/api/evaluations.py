"""Read-only access to evaluation results, for the dashboard.

`scripts/evaluate.py` writes each run to data/evaluation/runs/<run_id>/
(config.json, summary.csv, results.csv, report.md). These endpoints read
those files back; they never start a run (a real run costs money, so it
stays a deliberate command-line action).
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.config import get_settings
from app.evaluation.dataset import EvalScenario, load_scenarios

router = APIRouter(prefix="/evaluations", tags=["evaluations"])


class EvalRunInfo(BaseModel):
    run_id: str  # the folder name, e.g. 20261216-101500-claude-opus-5-5
    started_at: str | None
    model: str | None
    offline: bool
    systems: list[str]
    scenario_count: int | None
    spent_usd: float | None
    has_report: bool


class EvalRunDetail(EvalRunInfo):
    config: dict
    summary: list[dict]  # summary.csv: one row per system
    results: list[dict]  # results.csv: one row per (scenario, system)
    report_markdown: str | None


def _runs_dir() -> Path:
    return get_settings().eval_runs_dir


def _number(value: str):
    """CSV cells are text: turn numbers and booleans back into JSON values."""
    if value == "":
        return None
    if value in ("True", "False"):
        return value == "True"
    for cast in (int, float):
        try:
            return cast(value)
        except ValueError:
            pass
    return value


def _read_csv(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    with path.open(encoding="utf-8", newline="") as f:
        return [{key: _number(value) for key, value in row.items()} for row in csv.DictReader(f)]


def _info(run_dir: Path) -> tuple[EvalRunInfo, dict]:
    config_file = run_dir / "config.json"
    config = json.loads(config_file.read_text(encoding="utf-8")) if config_file.is_file() else {}
    info = EvalRunInfo(
        run_id=run_dir.name,
        started_at=config.get("started_at"),
        model=config.get("model"),
        offline=bool(config.get("offline", False)),
        systems=list(config.get("systems") or []),
        scenario_count=config.get("scenario_count"),
        spent_usd=config.get("spent_usd"),
        has_report=(run_dir / "report.md").is_file(),
    )
    return info, config


def _run_dir(run_id: str) -> Path:
    """Resolve a run id to its folder, refusing anything that isn't a plain folder name."""
    root = _runs_dir()
    candidate = (root / run_id).resolve()
    if "/" in run_id or "\\" in run_id or run_id.startswith(".") or candidate.parent != root.resolve():
        raise HTTPException(status_code=400, detail="Invalid run id")
    if not candidate.is_dir():
        raise HTTPException(status_code=404, detail=f"Evaluation run {run_id} not found")
    return candidate


@router.get("/runs", response_model=list[EvalRunInfo])
def list_runs() -> list[EvalRunInfo]:
    """Evaluation runs on disk, newest first. Empty if none have been run yet."""
    root = _runs_dir()
    if not root.is_dir():
        return []
    runs = [_info(d)[0] for d in root.iterdir() if d.is_dir() and not d.name.startswith(".")]
    return sorted(runs, key=lambda r: (r.started_at or "", r.run_id), reverse=True)


@router.get("/runs/{run_id}", response_model=EvalRunDetail)
def get_run(run_id: str) -> EvalRunDetail:
    """One run: its config, per-system summary, per-scenario results and the Markdown report."""
    run_dir = _run_dir(run_id)
    info, config = _info(run_dir)
    report = run_dir / "report.md"
    return EvalRunDetail(
        **info.model_dump(),
        config=config,
        summary=_read_csv(run_dir / "summary.csv"),
        results=_read_csv(run_dir / "results.csv"),
        report_markdown=report.read_text(encoding="utf-8") if report.is_file() else None,
    )


@router.get("/scenarios/{transaction_id}", response_model=EvalScenario)
def get_scenario(transaction_id: str) -> EvalScenario:
    """The answer key for a labelled transaction, so the dashboard can compare a live report to it.

    Only the dashboard reads this. The investigation itself never sees it.
    """
    for scenario in load_scenarios():
        if scenario.transaction_id == transaction_id:
            return scenario
    raise HTTPException(status_code=404, detail=f"No answer key for {transaction_id}")
