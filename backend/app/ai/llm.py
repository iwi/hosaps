"""A thin, swappable interface to the language model. Production uses Claude via the
Anthropic SDK; tests use a fake. Usage is reported so every run's cost is known."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Protocol

# Claude Opus 5.5 list prices, US$ per million tokens (input, output).
PRICES = {"claude-opus-5-5": (4.00, 20.00)}


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    calls: int = 0

    def add(self, other: Usage) -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cost_usd += other.cost_usd
        self.calls += other.calls


class LLMError(RuntimeError):
    pass


class LLM(Protocol):
    model: str

    def json(self, system: str, user: str, schema: dict, effort: str = "medium") -> tuple[dict, Usage]:
        """Return an object matching `schema`, and what the call cost."""
        ...


@dataclass
class ClaudeLLM:
    api_key: str | None = None
    model: str = "claude-opus-5-5"
    _client: object = field(default=None, repr=False)

    def __post_init__(self) -> None:
        import anthropic

        # No key given: the SDK falls back to ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN or an `ant auth login` profile.
        self._client = anthropic.Anthropic(api_key=self.api_key) if self.api_key else anthropic.Anthropic()

    def json(self, system: str, user: str, schema: dict, effort: str = "medium") -> tuple[dict, Usage]:
        import anthropic

        try:
            response = self._client.beta.messages.create(  # type: ignore[attr-defined]
                model=self.model,
                max_tokens=16000,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
                # If a safety classifier declines, retry server-side on Anthropic's recommended model.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.AuthenticationError as exc:
            raise LLMError("The Anthropic API key was rejected") from exc
        except anthropic.RateLimitError as exc:
            raise LLMError("Anthropic rate limit reached; try again later") from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(f"Anthropic API error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise LLMError("Can't reach the Anthropic API") from exc
        price_in, price_out = PRICES.get(response.model, PRICES["claude-opus-5-5"])
        usage = Usage(response.usage.input_tokens, response.usage.output_tokens,
                      response.usage.input_tokens * price_in / 1e6 + response.usage.output_tokens * price_out / 1e6, 1)
        if response.stop_reason == "refusal":
            raise LLMError("The model declined this request")
        if response.stop_reason == "max_tokens":
            raise LLMError("The response was cut off")
        text = next((b.text for b in response.content if b.type == "text"), None)
        if text is None:
            raise LLMError("The response had no text")
        return json.loads(text), usage
