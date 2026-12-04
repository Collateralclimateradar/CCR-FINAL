
import pytest

from ccr.ai.providers.base import (
    AIMessage,
    AIRequest,
    AIResponse,
)


class TestAIMessage:
    def test_valid_message(self):
        message = AIMessage(
            role="user",
            content="Assess climate risk.",
        )

        assert message.role == "user"
        assert message.content == "Assess climate risk."

    @pytest.mark.parametrize(
        "content",
        ["", " ", "\n", "\t"],
    )
    def test_rejects_empty_content(self, content):
        with pytest.raises(
            ValueError,
            match="Message content cannot be empty",
        ):
            AIMessage(role="user", content=content)

    def test_message_is_immutable(self):
        message = AIMessage(
            role="user",
            content="Hello",
        )

        with pytest.raises(AttributeError):
            message.content = "Changed"


class TestAIRequest:
    def test_valid_request_with_defaults(self):
        request = AIRequest(
            messages=(
                AIMessage(
                    role="user",
                    content="Analyze the exposure.",
                ),
            )
        )

        assert request.temperature == 0.2
        assert request.max_output_tokens == 1200
        assert request.model is None

    def test_accepts_custom_settings(self):
        request = AIRequest(
            messages=(
                AIMessage(
                    role="user",
                    content="Analyze.",
                ),
            ),
            model="test-model",
            temperature=0.7,
            max_output_tokens=500,
        )

        assert request.model == "test-model"
        assert request.temperature == 0.7
        assert request.max_output_tokens == 500

    def test_rejects_empty_messages(self):
        with pytest.raises(
            ValueError,
            match="At least one message is required",
        ):
            AIRequest(messages=())

    @pytest.mark.parametrize(
        "temperature",
        [-0.01, 2.01, -1.0, 3.0],
    )
    def test_rejects_temperature_out_of_range(
        self,
        temperature,
    ):
        with pytest.raises(
            ValueError,
            match="Temperature must be between",
        ):
            AIRequest(
                messages=(
                    AIMessage(
                        role="user",
                        content="Test",
                    ),
                ),
                temperature=temperature,
            )

    @pytest.mark.parametrize(
        "temperature",
        [0.0, 0.2, 1.0, 2.0],
    )
    def test_accepts_temperature_boundaries(
        self,
        temperature,
    ):
        request = AIRequest(
            messages=(
                AIMessage(
                    role="user",
                    content="Test",
                ),
            ),
            temperature=temperature,
        )

        assert request.temperature == temperature

    @pytest.mark.parametrize(
        "max_tokens",
        [0, -1, -100],
    )
    def test_rejects_invalid_output_token_limit(
        self,
        max_tokens,
    ):
        with pytest.raises(
            ValueError,
            match="max_output_tokens must be greater than zero",
        ):
            AIRequest(
                messages=(
                    AIMessage(
                        role="user",
                        content="Test",
                    ),
                ),
                max_output_tokens=max_tokens,
            )

    def test_request_is_immutable(self):
        request = AIRequest(
            messages=(
                AIMessage(
                    role="user",
                    content="Test",
                ),
            )
        )

        with pytest.raises(AttributeError):
            request.temperature = 1.0


class TestAIResponse:
    def test_valid_response(self):
        response = AIResponse(
            content="The exposure is elevated.",
            provider="test-provider",
            model="test-model",
            input_tokens=100,
            output_tokens=50,
            finish_reason="stop",
        )

        assert response.content == "The exposure is elevated."
        assert response.provider == "test-provider"
        assert response.model == "test-model"
        assert response.input_tokens == 100
        assert response.output_tokens == 50
        assert response.finish_reason == "stop"

    def test_accepts_optional_token_metadata(self):
        response = AIResponse(
            content="Analysis complete.",
            provider="test-provider",
            model="test-model",
        )

        assert response.input_tokens is None
        assert response.output_tokens is None
        assert response.finish_reason is None

    @pytest.mark.parametrize(
        "content",
        ["", " ", "\n"],
    )
    def test_rejects_empty_response_content(self, content):
        with pytest.raises(
            ValueError,
            match="AI response content cannot be empty",
        ):
            AIResponse(
                content=content,
                provider="test-provider",
                model="test-model",
            )

    def test_rejects_empty_provider(self):
        with pytest.raises(
            ValueError,
            match="Provider name cannot be empty",
        ):
            AIResponse(
                content="Valid response",
                provider=" ",
                model="test-model",
            )

    def test_rejects_empty_model(self):
        with pytest.raises(
            ValueError,
            match="Model name cannot be empty",
        ):
            AIResponse(
                content="Valid response",
                provider="test-provider",
                model=" ",
            )

    @pytest.mark.parametrize(
        "token_field",
        ["input_tokens", "output_tokens"],
    )
    def test_rejects_negative_token_counts(self, token_field):
        with pytest.raises(ValueError):
            AIResponse(
                content="Valid response",
                provider="test-provider",
                model="test-model",
                **{token_field: -1},
            )

    def test_accepts_zero_token_counts(self):
        response = AIResponse(
            content="Valid response",
            provider="test-provider",
            model="test-model",
            input_tokens=0,
            output_tokens=0,
        )

        assert response.input_tokens == 0
        assert response.output_tokens == 0

    def test_response_is_immutable(self):
        response = AIResponse(
            content="Valid response",
            provider="test-provider",
            model="test-model",
        )

        with pytest.raises(AttributeError):
            response.content = "Changed"
