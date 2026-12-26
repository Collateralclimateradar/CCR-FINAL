
"""OpenAI implementation of the Climate Guard AI provider."""

from openai import AsyncOpenAI

from ccr.ai.providers.base import AIRequest, AIResponse
from ccr.core.config import Settings, get_settings


class OpenAIProvider:
    """Generate AI responses using the OpenAI Responses API."""

    def __init__(
        self,
        settings: Settings | None = None,
        client: AsyncOpenAI | None = None,
    ) -> None:
        self._settings = settings or get_settings()

        if client is None:
            if not self._settings.openai_api_key.strip():
                raise ValueError(
                    "OPENAI_API_KEY must be configured."
                )

            client = AsyncOpenAI(
                api_key=self._settings.openai_api_key,
                timeout=self._settings.openai_timeout_seconds,
                max_retries=self._settings.openai_max_retries,
            )

        self._client = client

    @property
    def provider_name(self) -> str:
        return "openai"

    async def generate(self, request: AIRequest) -> AIResponse:
        model = request.model or self._settings.openai_model

        response = await self._client.responses.create(
            model=model,
            input=[
                {
                    "role": message.role,
                    "content": message.content,
                }
                for message in request.messages
            ],
            # The model accepts a temperature only when it does not reason.
            # Reasoning would also use up the short output limits of CCR.
            reasoning={"effort": "none"},
            temperature=request.temperature,
            max_output_tokens=request.max_output_tokens,
        )

        content = response.output_text.strip()

        if not content:
            raise RuntimeError(
                "OpenAI returned an empty text response."
            )

        usage = response.usage

        return AIResponse(
            content=content,
            provider=self.provider_name,
            model=response.model or model,
            input_tokens=(
                usage.input_tokens if usage is not None else None
            ),
            output_tokens=(
                usage.output_tokens if usage is not None else None
            ),
            finish_reason=response.status,
        )
