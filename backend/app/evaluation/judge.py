"""Optional "LLM as judge": a second model call grades each report against the answer key.

Phrase matching (metrics.py) can't tell whether an explanation is *right* when
it is worded differently, or whether a report claims something the evidence
doesn't show. A judge model can, at the price of one extra call per report.

How to trust a judge: give it the answer key and the same evidence the
system saw, ask for a small fixed scale (0/1/2), ask for its reasons, and
spot-check some of its grades yourself. Known weakness: a model judging its
own family's output tends to be lenient, so the judge can use a different
model (--judge-model).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from app.ai.investigator import InvestigationError
from app.ai.llm import LLMClient, ToolResult, ToolSpec
from app.ai.report import InvestigationReport, strict_json_schema
from app.evaluation.dataset import EvalScenario


class JudgeVerdict(BaseModel):
    root_cause_score: Literal[0, 1, 2] = Field(
        description="2 = same root cause as the answer key, 1 = partly right or vague, 0 = wrong or missing."
    )
    unsupported_claims: list[str] = Field(
        description="Statements in the report that the transaction record and log do not support. Empty if none."
    )
    reasoning: str = Field(description="Two or three sentences explaining the grade.")


class JudgeResult(BaseModel):
    verdict: JudgeVerdict
    input_tokens: int
    output_tokens: int


SUBMIT_GRADE = ToolSpec(
    name="submit_grade",
    description="Submit your grade for the report. Call this exactly once.",
    input_schema=strict_json_schema(JudgeVerdict),
)

JUDGE_SYSTEM_PROMPT = """\
You grade reports written by an AI that investigates failed card payments. \
You get the evidence (transaction record and processing log), the answer key \
written by a payments expert, and the report. Grade only what the report says, \
against the answer key and the evidence.

root_cause_score:
- 2: the report's probable cause matches the answer key's root cause, including \
its important details (for example who declined, or whether the cardholder may \
have been charged).
- 1: partly right: the right general area but a key detail is missing or wrong.
- 0: wrong root cause, or no clear root cause.

unsupported_claims: list each concrete statement in the report's summary, probable \
cause, facts or evidence that the transaction record and log do not support \
(invented details, wrong numbers, wrong components). General payment knowledge \
that the answer key agrees with is fine. Do not list statements under uncertainties.

Call submit_grade exactly once. Do not answer in plain text.
"""


def judge_request(scenario: EvalScenario, transaction_text: str, logs_text: str, report: InvestigationReport) -> str:
    expected = scenario.expected
    points = "\n".join(f"- {kp.point}" for kp in expected.key_points)
    return "\n\n".join(
        [
            f"## Evidence: transaction record\n{transaction_text}",
            f"## Evidence: processing log\n{logs_text}",
            "## Answer key\n"
            f"Expected category: {expected.category}\n"
            f"Root cause: {expected.root_cause}\n"
            f"A correct report makes these points:\n{points}",
            f"## The report to grade\nReport category: {report.probable_cause.category}\n"
            f"{report.model_dump_json(indent=2)}",
        ]
    )


def judge_report(
    llm: LLMClient,
    scenario: EvalScenario,
    transaction_text: str,
    logs_text: str,
    report: InvestigationReport,
) -> JudgeResult:
    conversation = llm.start_conversation(JUDGE_SYSTEM_PROMPT, [SUBMIT_GRADE])
    turn = conversation.send_user_message(judge_request(scenario, transaction_text, logs_text, report))
    input_tokens, output_tokens = turn.input_tokens, turn.output_tokens

    for attempt in range(2):  # the first answer, plus one correction if it was unusable
        results = []
        for call in turn.tool_calls:
            if call.name != SUBMIT_GRADE.name:
                results.append(ToolResult(call.id, f"Unknown tool {call.name!r}.", is_error=True))
                continue
            try:
                verdict = JudgeVerdict.model_validate(call.arguments)
            except ValidationError as exc:
                results.append(ToolResult(call.id, f"Invalid grade, fix it and resubmit:\n{exc}", is_error=True))
                continue
            return JudgeResult(verdict=verdict, input_tokens=input_tokens, output_tokens=output_tokens)
        if attempt == 1:
            break
        if results:  # every tool call must get a result before the conversation can continue
            turn = conversation.send_tool_results(results)
        else:
            turn = conversation.send_user_message("Please call submit_grade with your grade now.")
        input_tokens += turn.input_tokens
        output_tokens += turn.output_tokens
    raise InvestigationError("The judge did not return a usable grade.")
