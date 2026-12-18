"""A small, provider-neutral interface for "an LLM that can call tools".

The investigation code (investigator.py) only talks to these types. Each LLM
provider gets an adapter that translates them to and from its own API, so
swapping Claude for another model means writing one adapter class, not
touching the investigation logic. Think of it as a Java interface with one
implementation per vendor (like a JDBC driver).

Tool calling in one paragraph: we send the model a list of tools (name,
description, JSON Schema for the arguments). Instead of answering, the model
can reply "please call get_transaction with {"transaction_id": "TXN-2026-001"}".
Our code runs the function, sends the result back, and the model continues.
It loops like that until the model has what it needs. The model never runs
code or touches the database itself: it only *asks*, and we decide.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from app.config import Settings, get_settings


@dataclass(frozen=True)
class ToolSpec:
    """A tool the model may call. `input_schema` is a JSON Schema object."""

    name: str
    description: str
    input_schema: dict


@dataclass(frozen=True)
class ToolCall:
    """The model asking us to run a tool."""

    id: str  # the provider's id for this call; the result must quote it back
    name: str
    arguments: dict


@dataclass(frozen=True)
class ToolResult:
    """What we send back for one ToolCall."""

    call_id: str
    content: str
    is_error: bool = False


@dataclass
class LLMTurn:
    """One model response, already translated out of the provider's format."""

    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    # "tool_use" (wants tools run), "end_turn" (finished), "max_tokens" (cut off),
    # "refusal" (declined for safety reasons), or another provider-specific value.
    stop_reason: str = "end_turn"
    input_tokens: int = 0
    output_tokens: int = 0


class Conversation(Protocol):
    """One multi-turn chat with the model. The adapter keeps the message history."""

    def send_user_message(self, text: str) -> LLMTurn: ...

    def send_tool_results(self, results: list[ToolResult]) -> LLMTurn: ...


class LLMClient(Protocol):
    model: str

    def start_conversation(self, system: str, tools: list[ToolSpec]) -> Conversation: ...


class LLMNotConfiguredError(Exception):
    """No usable credentials or provider (mapped to HTTP 503)."""


class LLMError(Exception):
    """The provider call failed: network, rate limit, server error... (mapped to HTTP 502)."""


def create_llm_client(settings: Settings) -> LLMClient:
    """Build the client for the provider named by the LLM_PROVIDER setting."""
    if settings.llm_provider == "anthropic":
        from app.ai.anthropic_client import AnthropicLLM  # imported lazily: only needed for this provider

        return AnthropicLLM.from_settings(settings)
    if settings.llm_provider == "offline":
        # Rule-based stand-in (no API key, no cost). Its reports are mechanical, not real AI.
        from app.evaluation.fake_llm import OfflineFakeLLM

        return OfflineFakeLLM()
    raise LLMNotConfiguredError(
        f"Unknown LLM_PROVIDER {settings.llm_provider!r}. Supported: 'anthropic', 'offline'."
    )


def get_llm_client() -> LLMClient:
    """FastAPI dependency (tests override it with a scripted fake)."""
    return create_llm_client(get_settings())
