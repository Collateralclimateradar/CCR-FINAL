
import asyncio

from ccr.ai.providers.base import (
    AIMessage,
    AIProvider,
    AIRequest,
    AIResponse,
)


class FakeAIProvider:
    @property
    def provider_name(self) -> str:
        return "fake-provider"

    async def generate(self, request: AIRequest) -> AIResponse:
        return AIResponse(
            content="Climate risk assessment completed.",
            provider=self.provider_name,
            model=request.model or "fake-model",
            input_tokens=10,
            output_tokens=20,
            finish_reason="stop",
        )


def test_fake_provider_matches_protocol_structure():
    provider = FakeAIProvider()

    assert isinstance(provider.provider_name, str)
    assert callable(provider.generate)


def test_provider_generate_returns_normalized_response():
    provider: AIProvider = FakeAIProvider()

    request = AIRequest(
        messages=(
            AIMessage(
                role="user",
                content="Assess collateral climate risk.",
            ),
        ),
        model="test-model",
    )

    response = asyncio.run(provider.generate(request))

    assert isinstance(response, AIResponse)
    assert response.provider == "fake-provider"
    assert response.model == "test-model"
    assert response.content
    assert response.input_tokens == 10
    assert response.output_tokens == 20
    assert response.finish_reason == "stop"


def test_provider_uses_default_model_when_not_specified():
    provider = FakeAIProvider()

    request = AIRequest(
        messages=(
            AIMessage(
                role="user",
                content="Assess risk.",
            ),
        ),
    )

    response = asyncio.run(provider.generate(request))

    assert response.model == "fake-model"
