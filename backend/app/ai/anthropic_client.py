"""Adapter: the provider-neutral LLMClient interface on top of Anthropic's Claude API.

Uses the official `anthropic` Python SDK and the Messages API. Each request
sends the whole conversation so far (the API is stateless), so
AnthropicConversation keeps the message list and appends to it.

Credentials, in order: ANTHROPIC_API_KEY from the environment or .env, then
whatever the SDK finds on its own (for example a profile from `ant auth login`).
"""

from __future__ import annotations

import anthropic

from app.ai.llm import LLMError, LLMNotConfiguredError, LLMTurn, ToolCall, ToolResult, ToolSpec
from app.config import Settings

# Server-side refusal fallback: if Claude's safety classifier declines a
# request, the API re-runs it on a fallback model inside the same call instead
# of returning an empty refusal. Payment investigations should never trip it,
# but it costs nothing when unused. Turn off with LLM_REFUSAL_FALLBACK=false.
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicLLM:
    def __init__(
        self,
        client: anthropic.Anthropic,
        model: str,
        effort: str = "medium",
        max_tokens: int = 16000,
        refusal_fallback: bool = True,
    ):
        self.client = client
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        self.refusal_fallback = refusal_fallback

    @classmethod
    def from_settings(cls, settings: Settings) -> "AnthropicLLM":
        key = settings.anthropic_api_key.get_secret_value() if settings.anthropic_api_key else None
        client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
        return cls(
            client,
            model=settings.llm_model,
            effort=settings.llm_effort,
            max_tokens=settings.llm_max_tokens,
            refusal_fallback=settings.llm_refusal_fallback,
        )

    def start_conversation(self, system: str, tools: list[ToolSpec]) -> "AnthropicConversation":
        return AnthropicConversation(self, system, tools)


class AnthropicConversation:
    def __init__(self, llm: AnthropicLLM, system: str, tools: list[ToolSpec]):
        self.llm = llm
        self.system = system
        # strict=True: the API guarantees tool arguments match the schema exactly.
        self.tools = [
            {"name": t.name, "description": t.description, "input_schema": t.input_schema, "strict": True}
            for t in tools
        ]
        self.messages: list[dict] = []

    def send_user_message(self, text: str) -> LLMTurn:
        self.messages.append({"role": "user", "content": text})
        return self._call()

    def send_tool_results(self, results: list[ToolResult]) -> LLMTurn:
        # All results for one model turn go back together, in a single user message.
        self.messages.append(
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": r.call_id,
                        "content": r.content,
                        "is_error": r.is_error,
                    }
                    for r in results
                ],
            }
        )
        return self._call()

    def _call(self) -> LLMTurn:
        request = {
            "model": self.llm.model,
            "max_tokens": self.llm.max_tokens,
            "system": self.system,
            "tools": self.tools,
            "messages": self.messages,
            # Effort trades depth of reasoning against tokens/latency: low, medium, high, xhigh, max.
            "output_config": {"effort": self.llm.effort},
        }
        try:
            if self.llm.refusal_fallback:
                response = self.llm.client.beta.messages.create(
                    **request, betas=[FALLBACK_BETA], fallbacks="default"
                )
            else:
                response = self.llm.client.messages.create(**request)
        except anthropic.AuthenticationError as exc:
            raise LLMNotConfiguredError("Anthropic rejected the API key. Check ANTHROPIC_API_KEY in .env.") from exc
        except TypeError as exc:
            # The SDK raises TypeError when it finds no credentials at all.
            if "authentication" not in str(exc).lower():
                raise
            raise LLMNotConfiguredError(
                "No Anthropic credentials. Set ANTHROPIC_API_KEY in .env (or run `ant auth login`)."
            ) from exc
        except anthropic.RateLimitError as exc:
            raise LLMError("Anthropic rate limit hit; try again shortly.") from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(f"Anthropic API error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise LLMError("Could not reach the Anthropic API (network problem?).") from exc

        # Append the response content *unchanged* (including thinking blocks):
        # the next request must replay the conversation exactly as it happened.
        self.messages.append({"role": "assistant", "content": response.content})

        return LLMTurn(
            text="".join(block.text for block in response.content if block.type == "text"),
            tool_calls=[
                ToolCall(id=block.id, name=block.name, arguments=dict(block.input))
                for block in response.content
                if block.type == "tool_use"
            ],
            stop_reason=response.stop_reason or "end_turn",
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )
