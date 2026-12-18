"""Turn the run's records into results files: CSVs for spreadsheets, Markdown for reading.

    results.csv    one row per (scenario, system), every metric
    summary.csv    one row per system, the averages
    reports.jsonl  every submitted report in full, one JSON object per line
    report.md      the headline table, breakdowns, and the runs that went wrong
    config.json    what was run: model, systems, scenarios, date
"""

from __future__ import annotations

import csv
import json
import statistics
from pathlib import Path

from pydantic import BaseModel

from app.evaluation.runner import EvalRecord, EvalRun
from app.evaluation.systems import SYSTEMS


class SystemSummary(BaseModel):
    system: str
    runs: int
    errors: int
    category_accuracy: float
    cause_accuracy: float  # category right AND all key points made
    key_point_recall: float
    judge_score: float | None  # mean judge score, scaled to 0..1
    judge_unsupported_rate: float | None  # share of judged reports with >= 1 unsupported claim
    citation_validity: float | None  # valid citations / all citations
    reports_with_bad_citations: float  # share of reports with >= 1 invalid citation
    evidence_recall: float | None
    doc_grounding: float | None
    latency_median_s: float
    latency_max_s: float
    avg_llm_turns: float
    avg_input_tokens: float
    avg_output_tokens: float
    cost_total_usd: float | None
    cost_per_run_usd: float | None


def _mean(values: list[float]) -> float | None:
    return statistics.fmean(values) if values else None


def summarize(records: list[EvalRecord]) -> list[SystemSummary]:
    systems = [s for s in SYSTEMS if any(r.system == s for r in records)]
    summaries = []
    for system in systems:
        rows = [r for r in records if r.system == system]
        ok = [r for r in rows if r.error is None]
        judged = [r for r in ok if r.judge_score is not None]
        costs = [r.cost_usd for r in rows if r.cost_usd is not None]
        citations = sum(r.citations_total for r in ok)
        latencies = [r.latency_s for r in rows]
        summaries.append(
            SystemSummary(
                system=system,
                runs=len(rows),
                errors=len(rows) - len(ok),
                # Errors count as wrong: divide by all runs, not only the successful ones.
                category_accuracy=sum(r.category_correct for r in rows) / len(rows),
                cause_accuracy=sum(r.cause_correct for r in rows) / len(rows),
                key_point_recall=sum(r.key_points_hit / r.key_points_total if r.key_points_total else 0 for r in rows)
                / len(rows),
                judge_score=_mean([r.judge_score / 2 for r in judged]),
                judge_unsupported_rate=_mean([1.0 if r.judge_unsupported_claims else 0.0 for r in judged]),
                citation_validity=None if citations == 0 else 1 - sum(r.citations_invalid for r in ok) / citations,
                reports_with_bad_citations=_mean([1.0 if r.citations_invalid else 0.0 for r in ok]) or 0.0,
                evidence_recall=_mean([r.evidence_recall for r in ok if r.evidence_recall is not None]),
                doc_grounding=_mean([1.0 if r.doc_grounded else 0.0 for r in ok if r.doc_grounded is not None]),
                latency_median_s=statistics.median(latencies),
                latency_max_s=max(latencies),
                avg_llm_turns=_mean([r.llm_turns for r in ok]) or 0.0,
                avg_input_tokens=_mean([r.input_tokens for r in ok]) or 0.0,
                avg_output_tokens=_mean([r.output_tokens for r in ok]) or 0.0,
                cost_total_usd=sum(costs) if costs else None,
                cost_per_run_usd=(sum(costs) / len(costs)) if costs else None,
            )
        )
    return summaries


# --- formatting -------------------------------------------------------------


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.0f}%"


def _usd(value: float | None, digits: int = 3) -> str:
    return "n/a" if value is None else f"${value:.{digits}f}"


def _table(header: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join(" --- " for _ in header) + "|"]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


def _breakdown(records: list[EvalRecord], systems: list[str], key: str, order: list[str]) -> str:
    groups = [g for g in order if any(getattr(r, key) == g for r in records)]
    rows = []
    for group in groups:
        n = len({r.transaction_id for r in records if getattr(r, key) == group})
        row = [group, str(n)]
        for system in systems:
            subset = [r for r in records if r.system == system and getattr(r, key) == group]
            row.append(_pct(sum(r.cause_correct for r in subset) / len(subset)) if subset else "n/a")
        rows.append(row)
    return _table([key.replace("_", " "), "scenarios", *systems], rows)


def markdown_report(config: dict, run: EvalRun, summaries: list[SystemSummary]) -> str:
    systems = [s.system for s in summaries]
    records = run.records
    judged = any(s.judge_score is not None for s in summaries)
    by_system = {s.system: s for s in summaries}

    out = [
        "# PayPilot evaluation report",
        "",
        f"- Date: {config['started_at']}",
        f"- Model: `{config['model']}` (effort `{config['effort']}`)"
        + (" - **offline fake LLM: these numbers only test the pipeline**" if config["offline"] else ""),
        f"- Scenarios: {config['scenario_count']} ({config['scenario_selection']})",
        f"- Systems: {', '.join(systems)}",
        f"- Judge: {config['judge_model'] or 'off'}",
        f"- Total cost: {_usd(run.spent_usd, 2)}",
    ]
    if run.stopped_early:
        out += ["", f"**Stopped early.** {run.stopped_early}"]

    out += ["", "## Headline", ""]
    header = ["Metric", *systems]
    metrics = [
        ("Probable-cause accuracy (category + key points)", lambda s: _pct(s.cause_accuracy)),
        ("Category accuracy", lambda s: _pct(s.category_accuracy)),
        ("Key-point recall", lambda s: _pct(s.key_point_recall)),
    ]
    if judged:
        metrics += [
            ("Judge score (0-100%)", lambda s: _pct(s.judge_score)),
            ("Reports with unsupported claims (judge)", lambda s: _pct(s.judge_unsupported_rate)),
        ]
    metrics += [
        ("Citation validity", lambda s: _pct(s.citation_validity)),
        ("Reports with a bad citation", lambda s: _pct(s.reports_with_bad_citations)),
        ("Evidence recall (key log lines cited)", lambda s: _pct(s.evidence_recall)),
        ("Doc grounding (cites a relevant doc)", lambda s: _pct(s.doc_grounding)),
        ("Errors (no report)", lambda s: f"{s.errors}/{s.runs}"),
        ("Latency, median", lambda s: f"{s.latency_median_s:.1f}s"),
        ("Latency, max", lambda s: f"{s.latency_max_s:.1f}s"),
        ("Model calls per run", lambda s: f"{s.avg_llm_turns:.1f}"),
        ("Tokens per run (in / out)", lambda s: f"{s.avg_input_tokens:,.0f} / {s.avg_output_tokens:,.0f}"),
        ("Cost per run", lambda s: _usd(s.cost_per_run_usd)),
        ("Cost, total", lambda s: _usd(s.cost_total_usd, 2)),
    ]
    out.append(_table(header, [[name, *(fn(by_system[s]) for s in systems)] for name, fn in metrics]))

    out += [
        "",
        "## Probable-cause accuracy by difficulty",
        "",
        _breakdown(records, systems, "difficulty", ["easy", "medium", "hard"]),
        "",
        "## Probable-cause accuracy by expected category",
        "",
        _breakdown(
            records,
            systems,
            "expected_category",
            ["ISSUER_DECLINE", "NETWORK_ERROR", "SYSTEM_ERROR", "GATEWAY_ERROR", "GATEWAY_REJECTED",
             "AUTHENTICATION_FAILED", "NO_FAILURE"],
        ),
        "",
        "## Runs that went wrong",
        "",
    ]
    wrong = [r for r in records if r.error or not r.cause_correct or r.citations_invalid]
    if not wrong:
        out.append("None: every run got the cause right with valid citations.")
    for r in wrong:
        problems = []
        if r.error:
            problems.append(f"error: {r.error}")
        else:
            if not r.category_correct:
                problems.append(f"category {r.predicted_category}, expected {r.expected_category}")
            if r.missed_points:
                problems.append("missed: " + "; ".join(r.missed_points))
            if r.citations_invalid:
                problems.append(f"{r.citations_invalid} invalid citation(s)")
            if r.judge_score is not None:
                problems.append(f"judge {r.judge_score}/2: {r.judge_reasoning}")
        out.append(f"- **{r.transaction_id}** ({r.flow}, {r.system}): " + " | ".join(problems))

    out += [
        "",
        "## How to read this",
        "",
        "- **Probable-cause accuracy** counts a run as right only when the category matches the answer key "
        "*and* the report makes every key point (phrase matching; see `backend/app/evaluation/metrics.py`). "
        "Runs that crashed count as wrong.",
        "- **Citation validity** is the share of citations that point at data the system was actually shown. "
        "An invalid citation is a hallucinated source.",
        "- **Evidence recall** and **doc grounding** measure whether the report rests on the right log lines "
        "and the right documentation.",
        "- Small samples swing a lot: with 40 scenarios, one scenario is 2.5 points. Look at the failures "
        "list, not just the percentages.",
    ]
    return "\n".join(out) + "\n"


CSV_FIELDS = [f for f in EvalRecord.model_fields if f != "report"]


def write_outputs(run_dir: Path, config: dict, run: EvalRun) -> list[SystemSummary]:
    run_dir.mkdir(parents=True, exist_ok=True)
    summaries = summarize(run.records) if run.records else []

    with (run_dir / "results.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for record in run.records:
            row = record.model_dump(exclude={"report"})
            row["missed_points"] = "; ".join(row["missed_points"])
            row["judge_unsupported_claims"] = "; ".join(row["judge_unsupported_claims"])
            writer.writerow(row)

    with (run_dir / "summary.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(SystemSummary.model_fields))
        writer.writeheader()
        for summary in summaries:
            writer.writerow(summary.model_dump())

    with (run_dir / "reports.jsonl").open("w", encoding="utf-8") as f:
        for record in run.records:
            f.write(json.dumps({"transaction_id": record.transaction_id, "system": record.system,
                                "error": record.error, "report": record.report}) + "\n")

    (run_dir / "config.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    if summaries:
        (run_dir / "report.md").write_text(markdown_report(config, run, summaries), encoding="utf-8")
    return summaries
