"""Provider-independent contracts for Climate Guard AI.

This module defines the interface shared by all AI model providers.
It intentionally contains no vendor SDK or network implementation.
"""

from dataclasses import dataclass
from typing import Literal, Protocol


MessageRole = Literal["system", "user", "assistant"]


@dataclass(frozen=True, slots=True)
class AIMessage:
    """A single message in an AI conversation."""

    role: MessageRole
    content: str

    def __post_init__(self) -> None:
        if not self.content.strip():
            raise ValueError("Message content cannot be empty.")


@dataclass(frozen=True, slots=True)
class AIRequest:
    """A provider-independent request sent to an AI model."""

    messages: tuple[AIMessage, ...]
    model: str | None = None
    temperature: float = 0.2
    max_output_tokens: int = 1200

    def __post_init__(self) -> None:
        if not self.messages:
            raise ValueError("At least one message is required.")

        if not 0.0 <= self.temperature <= 2.0:
            raise ValueError("Temperature must be between 0.0 and 2.0.")

        if self.max_output_tokens < 1:
            raise ValueError("max_output_tokens must be greater than zero.")


@dataclass(frozen=True, slots=True)
class AIResponse:
    """A normalized response returned by an AI model provider."""

    content: str
    provider: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    finish_reason: str | None = None

    def __post_init__(self) -> None:
        if not self.content.strip():
            raise ValueError("AI response content cannot be empty.")

        if not self.provider.strip():
            raise ValueError("Provider name cannot be empty.")

        if not self.model.strip():
            raise ValueError("Model name cannot be empty.")

        if self.input_tokens is not None and self.input_tokens < 0:
            raise ValueError("input_tokens cannot be negative.")

        if self.output_tokens is not None and self.output_tokens < 0:
            raise ValueError("output_tokens cannot be negative.")


class AIProvider(Protocol):
    """Contract that every Climate Guard AI provider must implement."""

    @property
    def provider_name(self) -> str:
        """Return the provider's stable identifier."""
        ...

    async def generate(self, request: AIRequest) -> AIResponse:
        """Generate a response using the configured AI model."""
        ...
