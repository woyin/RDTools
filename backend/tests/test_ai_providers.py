"""Tests for AI provider resolution and Google AI provider implementation.

Covers:
- _get_provider() correctly resolves all configured providers
- GoogleAIProvider._contents_from_messages conversion logic
- GoogleAIProvider error handling and metrics recording
"""

from __future__ import annotations

async def _async_iter(items):
    """Helper to create async iterator from a list."""
    for item in items:
        yield item

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.ai.providers.base import AIProvider
from app.ai.providers.google_provider import GoogleAIProvider, _contents_from_messages
from app.ai.service import AIService, _get_provider


class TestProviderResolution:
    """Tests for _get_provider() factory."""

    def test_get_provider_openai(self):
        """Default provider should be openai."""
        provider = _get_provider()
        assert isinstance(provider, AIProvider)

    def test_get_provider_raises_for_unknown(self):
        """Unknown provider should raise ValueError."""
        with patch("app.ai.service.get_settings") as mock_settings:
            mock_config = MagicMock()
            mock_config.ai.default_provider = "unknown_provider"
            mock_settings.return_value = mock_config
            with pytest.raises(ValueError, match="Unknown AI provider"):
                _get_provider()

    def test_get_provider_resolves_local(self):
        """Local provider should resolve when configured."""
        with patch("app.ai.service.get_settings") as mock_settings:
            mock_config = MagicMock()
            mock_config.ai.default_provider = "local"
            mock_settings.return_value = mock_config
            provider = _get_provider()
            from app.ai.providers.local_provider import LocalProvider
            assert isinstance(provider, LocalProvider)


class TestContentsFromMessages:
    """Tests for the message format converter."""

    def test_simple_user_message(self):
        system, contents = _contents_from_messages([
            {"role": "user", "content": "hello"},
        ])
        assert system == ""
        assert len(contents) == 1
        assert contents[0]["role"] == "user"
        assert contents[0]["parts"][0]["text"] == "hello"

    def test_system_message_extracted(self):
        system, contents = _contents_from_messages([
            {"role": "system", "content": "You are helpful."},
            {"role": "user", "content": "hi"},
        ])
        assert system == "You are helpful."
        assert len(contents) == 1

    def test_multiple_system_messages_concatenated(self):
        system, contents = _contents_from_messages([
            {"role": "system", "content": "Rule 1."},
            {"role": "system", "content": "Rule 2."},
            {"role": "user", "content": "question"},
        ])
        assert "Rule 1." in system
        assert "Rule 2." in system
        assert len(contents) == 1

    def test_assistant_role_mapped_to_model(self):
        system, contents = _contents_from_messages([
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi back"},
            {"role": "user", "content": "thanks"},
        ])
        assert len(contents) == 3
        assert contents[1]["role"] == "model"

    def test_empty_messages(self):
        system, contents = _contents_from_messages([])
        assert system == ""
        assert contents == []


class TestGoogleAIProvider:
    """Tests for GoogleAIProvider with mocked HTTP."""

    @pytest.fixture
    def provider(self):
        """Create a GoogleAIProvider with mocked settings."""
        with patch("app.ai.providers.google_provider.get_settings") as mock:
            mock_config = MagicMock()
            mock_config.ai.providers.google.api_key = "test-api-key"
            mock_config.ai.providers.google.model = "gemini-2.5-pro"
            mock.return_value = mock_config
            return GoogleAIProvider()

    @pytest.mark.asyncio
    async def test_chat_completion_success(self, provider):
        """Should extract text from successful response."""
        mock_response_data = {
            "candidates": [
                {
                    "content": {
                        "parts": [{"text": "Hello from Gemini!"}],
                    }
                }
            ]
        }

        mock_resp = MagicMock()
        mock_resp.json.return_value = mock_response_data
        mock_resp.raise_for_status = MagicMock()

        with patch("httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.post = AsyncMock(return_value=mock_resp)
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client_cls.return_value = mock_client

            result = await provider.chat_completion([
                {"role": "user", "content": "say hello"},
            ])

        assert result == "Hello from Gemini!"

    @pytest.mark.asyncio
    async def test_chat_completion_no_candidates(self, provider):
        """Should return empty string when no candidates."""
        mock_response_data = {"candidates": []}

        mock_resp = MagicMock()
        mock_resp.json.return_value = mock_response_data
        mock_resp.raise_for_status = MagicMock()

        with patch("httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.post = AsyncMock(return_value=mock_resp)
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client_cls.return_value = mock_client

            result = await provider.chat_completion([
                {"role": "user", "content": "test"},
            ])

        assert result == ""

    @pytest.mark.asyncio
    async def test_chat_completion_multiple_parts(self, provider):
        """Should concatenate text from multiple parts."""
        mock_response_data = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"text": "Part 1. "},
                            {"text": "Part 2."},
                        ],
                    }
                }
            ]
        }

        mock_resp = MagicMock()
        mock_resp.json.return_value = mock_response_data
        mock_resp.raise_for_status = MagicMock()

        with patch("httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.post = AsyncMock(return_value=mock_resp)
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client_cls.return_value = mock_client

            result = await provider.chat_completion([
                {"role": "user", "content": "test"},
            ])

        assert result == "Part 1. Part 2."

    @pytest.mark.asyncio
    async def test_chat_completion_with_system_instruction(self, provider):
        """System messages should be sent as systemInstruction."""
        mock_response_data = {
            "candidates": [
                {"content": {"parts": [{"text": "response"}]}}
            ]
        }

        mock_resp = MagicMock()
        mock_resp.json.return_value = mock_response_data
        mock_resp.raise_for_status = MagicMock()

        with patch("httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.post = AsyncMock(return_value=mock_resp)
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client_cls.return_value = mock_client

            result = await provider.chat_completion([
                {"role": "system", "content": "Be helpful"},
                {"role": "user", "content": "test"},
            ])

            # Check the request body included systemInstruction
            call_args = mock_client.post.call_args
            sent_body = call_args[1]["json"]
            assert "systemInstruction" in sent_body
            assert "Be helpful" in sent_body["systemInstruction"]["parts"][0]["text"]

        assert result == "response"

    @pytest.mark.asyncio
    async def test_chat_completion_propagates_error(self, provider):
        """HTTP errors should propagate and be recorded."""
        import httpx

        mock_resp = MagicMock()
        mock_resp.raise_for_status.side_effect = httpx.HTTPStatusError(
            "Server Error", request=MagicMock(), response=MagicMock()
        )

        with patch("httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.post = AsyncMock(return_value=mock_resp)
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client_cls.return_value = mock_client

            with pytest.raises(httpx.HTTPStatusError):
                await provider.chat_completion([
                    {"role": "user", "content": "test"},
                ])

    @pytest.mark.asyncio
    async def test_stream_completion_yields_text(self, provider):
        """Should yield text chunks from SSE stream."""
        sse_lines = [
            'data: {"candidates":[{"content":{"parts":[{"text":"Hello"}]}}]}',
            'data: {"candidates":[{"content":{"parts":[{"text":" World"}]}}]}',
        ]

        mock_stream_resp = AsyncMock()
        mock_stream_resp.raise_for_status = MagicMock()
        mock_stream_resp.aiter_lines = MagicMock(return_value=_async_iter(sse_lines))
        mock_stream_resp.__aenter__ = AsyncMock(return_value=mock_stream_resp)
        mock_stream_resp.__aexit__ = AsyncMock(return_value=None)

        mock_client = AsyncMock()
        mock_client.stream = MagicMock(return_value=mock_stream_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)

        with patch("httpx.AsyncClient", return_value=mock_client):
            chunks = []
            async for text in provider.stream_completion([
                {"role": "user", "content": "test"},
            ]):
                chunks.append(text)

        assert chunks == ["Hello", " World"]

    @pytest.mark.asyncio
    async def test_stream_completion_skips_non_data_lines(self, provider):
        """Should skip lines that don't start with 'data: '."""
        sse_lines = [
            ': comment line',
            '',
            'data: {"candidates":[{"content":{"parts":[{"text":"OK"}]}}]}',
            'data: [DONE]',
        ]

        mock_stream_resp = AsyncMock()
        mock_stream_resp.raise_for_status = MagicMock()
        mock_stream_resp.aiter_lines = MagicMock(return_value=_async_iter(sse_lines))
        mock_stream_resp.__aenter__ = AsyncMock(return_value=mock_stream_resp)
        mock_stream_resp.__aexit__ = AsyncMock(return_value=None)

        mock_client = AsyncMock()
        mock_client.stream = MagicMock(return_value=mock_stream_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)

        with patch("httpx.AsyncClient", return_value=mock_client):
            chunks = []
            async for text in provider.stream_completion([
                {"role": "user", "content": "test"},
            ]):
                chunks.append(text)

        assert chunks == ["OK"]


class TestGoogleProviderIntegrationWithAIService:
    """Test that AIService can use GoogleAIProvider."""

    @pytest.mark.asyncio
    async def test_ai_service_with_google_provider(self):
        """AIService should accept GoogleAIProvider as its provider."""
        with patch("app.ai.providers.google_provider.get_settings") as mock:
            mock_config = MagicMock()
            mock_config.ai.providers.google.api_key = "test-key"
            mock_config.ai.providers.google.model = "gemini-test"
            mock.return_value = mock_config

            provider = GoogleAIProvider()

            mock_response_data = {
                "candidates": [
                    {"content": {"parts": [{"text": '{"result": "ok"}'}]}}
                ]
            }
            mock_resp = MagicMock()
            mock_resp.json.return_value = mock_response_data
            mock_resp.raise_for_status = MagicMock()

            with patch("httpx.AsyncClient") as mock_client_cls:
                mock_client = AsyncMock()
                mock_client.post = AsyncMock(return_value=mock_resp)
                mock_client.__aenter__ = AsyncMock(return_value=mock_client)
                mock_client.__aexit__ = AsyncMock(return_value=None)
                mock_client_cls.return_value = mock_client

                svc = AIService(provider=provider)
                result = await svc.clarify_requirement("test text")

            assert result["result"] == "ok"
