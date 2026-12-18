"""The labelled evaluation set: each scenario plus its answer key.

The scenarios live in data/transactions/scenarios.json, next to the recipe
that generates their data. Each one has an `expected` block (the "gold
label"): the right category, where the payment stopped, the root cause in
words, the points a correct report must make, the log events and documents a
well-grounded report should cite, and a difficulty. The answer key is never
loaded into the database, so the AI cannot read it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from app.ai.report import CauseCategory
from app.config import PROJECT_ROOT

SCENARIOS_FILE = PROJECT_ROOT / "data" / "transactions" / "scenarios.json"

Difficulty = Literal["easy", "medium", "hard"]


class KeyPoint(BaseModel):
    """One thing a correct report must say.

    `match` is a list of groups: the point counts as made when, for *every*
    group, at least one of its phrases appears in the report (case-insensitive).
    E.g. [["issuer", "bank"], ["declin", "refus"]] matches "the bank refused it".
    """

    point: str
    match: list[list[str]]

    def found_in(self, text: str) -> bool:
        text = text.lower()
        return all(any(phrase.lower() in text for phrase in group) for group in self.match)


class Expected(BaseModel):
    category: CauseCategory
    failure_point: str | None
    root_cause: str
    key_points: list[KeyPoint]
    evidence_events: list[str]  # log event names, e.g. ISSUER_RESPONSE
    expected_docs: list[str]  # doc_ids, e.g. rc-issuer-declines; empty = no doc needed
    difficulty: Difficulty


class EvalScenario(BaseModel):
    transaction_id: str
    flow: str
    response_code: str
    expected: Expected


def load_scenarios(path: Path = SCENARIOS_FILE) -> list[EvalScenario]:
    with path.open(encoding="utf-8") as f:
        raw = json.load(f)["scenarios"]
    return [EvalScenario.model_validate(item) for item in raw]


def select_scenarios(
    scenarios: list[EvalScenario],
    ids: list[str] | None = None,
    sample: int | None = None,
) -> list[EvalScenario]:
    """Pick which scenarios to run.

    - ids: exactly these transaction ids (in the order given).
    - sample: a small *spread* subset: one scenario per flow in turn
      (issuer_decline, gateway_timeout, approved, ...) until `sample` are
      picked, so a cheap run still covers every kind of failure.
    """
    if ids:
        by_id = {s.transaction_id: s for s in scenarios}
        unknown = [i for i in ids if i not in by_id]
        if unknown:
            raise ValueError(f"Unknown scenario id(s): {', '.join(unknown)}")
        return [by_id[i] for i in ids]
    if sample is None or sample >= len(scenarios):
        return list(scenarios)

    by_flow: dict[str, list[EvalScenario]] = {}
    for scenario in scenarios:
        by_flow.setdefault(scenario.flow, []).append(scenario)
    picked: list[EvalScenario] = []
    round_index = 0
    while len(picked) < sample:
        for group in by_flow.values():
            if round_index < len(group) and len(picked) < sample:
                picked.append(group[round_index])
        round_index += 1
    order = {s.transaction_id: i for i, s in enumerate(scenarios)}
    return sorted(picked, key=lambda s: order[s.transaction_id])
