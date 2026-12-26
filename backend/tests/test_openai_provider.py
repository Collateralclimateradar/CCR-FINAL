
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from ccr.ai.providers.base import AIMessage, AIRequest, AIResponse
from ccr.ai.providers.openai import OpenAIProvider
from ccr.core.config import Settings


def make_settings(api_key="test-api-key"):
    return Settings(
        database_url="sqlite:///test.db",
        openai_api_key=api_key,
        openai_model="gpt-6-luna",
        openai_timeout_seconds=30,
        openai_max_retries=2,
    )


def make_response(
    content="Climate risk assessment completed.",
):
    return SimpleNamespace(
        output_text=content,
        model="gpt-6-luna",
        status="completed",
        usage=SimpleNamespace(
            input_tokens=100,
            output_tokens=50,
        ),
    )


def make_client(response):
    return SimpleNamespace(
        responses=SimpleNamespace(
            create=AsyncMock(return_value=response)
        )
    )


class TestOpenAIProvider:
    def test_provider_name(self):
        provider = OpenAIProvider(
            settings=make_settings(),
            client=make_client(make_response()),
        )

        assert provider.provider_name == "openai"

    def test_requires_api_key_when_client_is_not_injected(self):
        with pytest.raises(
            ValueError,
            match="OPENAI_API_KEY must be configured",
        ):
            OpenAIProvider(settings=make_settings(api_key=""))

    def test_generate_returns_normalized_response(self):
        client = make_client(make_response())

        provider = OpenAIProvider(
            settings=make_settings(),
            client=client,
        )

        request = AIRequest(
            messages=(
                AIMessage(
                    role="user",
                    content="Assess collateral climate risk.",
                ),
            ),
        )

        result = asyncio.run(provider.generate(request))

        assert isinstance(result, AIResponse)
        assert result.provider == "openai"
        assert result.model == "gpt-6-luna"
        assert result.content == "Climate risk assessment completed."
        assert result.input_tokens == 100
        assert result.output_tokens == 50
        assert result.finish_reason == "completed"

        client.responses.create.assert_awaited_once()

    def test_reasoning_is_off_because_temperature_needs_it(self):
        client = make_client(make_response())
        provider = OpenAIProvider(settings=make_settings(), client=client)

        asyncio.run(provider.generate(AIRequest(
            messages=(AIMessage(role="user", content="Explain."),),
            temperature=0.0,
        )))

        sent = client.responses.create.call_args.kwargs
        assert sent["temperature"] == 0.0
        assert sent["reasoning"] == {"effort": "none"}

    def test_generate_uses_request_model_when_provided(self):
        client = make_client(make_response())

        provider = OpenAIProvider(
            settings=make_settings(),
            client=client,
        )

        request = AIRequest(
            messages=(
                AIMessage(
                    role="user",
                    content="Analyze climate exposure.",
                ),
            ),
            model="custom-test-model",
        )

        asyncio.run(provider.generate(request))

        assert (
            client.responses.create.call_args.kwargs["model"]
            == "custom-test-model"
        )

    def test_generate_rejects_empty_response(self):
        client = make_client(make_response(content="   "))

        provider = OpenAIProvider(
            settings=make_settings(),
            client=client,
        )

        request = AIRequest(
            messages=(
                AIMessage(
                    role="user",
                    content="Analyze risk.",
                ),
            ),
        )

        with pytest.raises(
            RuntimeError,
            match="OpenAI returned an empty text response",
        ):
            asyncio.run(provider.generate(request))

    def test_generate_handles_missing_usage(self):
        response = SimpleNamespace(
            output_text="Assessment completed.",
            model="gpt-6-luna",
            status="completed",
            usage=None,
        )

        provider = OpenAIProvider(
            settings=make_settings(),
            client=make_client(response),
        )

        request = AIRequest(
            messages=(
                AIMessage(
                    role="user",
                    content="Analyze risk.",
                ),
            ),
        )

        result = asyncio.run(provider.generate(request))

        assert result.input_tokens is None
        assert result.output_tokens is None
