import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.integrations.embeddings import openai as openai_embeddings


def _response(payload: dict) -> MagicMock:
    response = MagicMock()
    response.json = MagicMock(return_value=payload)
    response.raise_for_status = MagicMock(return_value=None)
    return response


class TestOpenAIBatchEmbeddings:
    @pytest.mark.asyncio
    async def test_embed_batch_sends_all_texts_in_single_request(self):
        client = MagicMock()
        client.post = AsyncMock(
            return_value=_response(
                {"data": [{"embedding": [0.1, 0.2]}, {"embedding": [0.3, 0.4]}]}
            )
        )
        with patch(
            "app.integrations.embeddings.openai.http_clients",
            MagicMock(embedding_client=client),
        ):
            res = await openai_embeddings.embed_batch(["a", "b"])

        assert res == [[0.1, 0.2], [0.3, 0.4]]
        assert client.post.await_count == 1
        _, kwargs = client.post.call_args
        assert kwargs["json"]["input"] == ["a", "b"]

    @pytest.mark.asyncio
    async def test_embed_batch_returns_empty_for_empty_input(self):
        with patch("app.integrations.embeddings.openai.http_clients", MagicMock()):
            assert await openai_embeddings.embed_batch([]) == []

    @pytest.mark.asyncio
    async def test_embed_batch_retries_once_per_batch(self):
        client = MagicMock()
        client.post = AsyncMock(
            return_value=_response({"data": [{"embedding": [0.1]}]})
        )
        with patch(
            "app.integrations.embeddings.openai.http_clients",
            MagicMock(embedding_client=client),
        ), patch(
            "app.integrations.embeddings.openai.call_with_retry",
            new_callable=AsyncMock,
        ) as mock_retry:
            mock_retry.return_value = {"data": [{"embedding": [0.1]}]}
            res = await openai_embeddings.embed_batch(["a", "b", "c"])

        assert mock_retry.await_count == 1
        call = mock_retry.await_args
        assert call is not None
        assert call.kwargs["backoff_base"] > 0
        assert res == [[0.1], [], []]

    @pytest.mark.asyncio
    async def test_embed_text_delegates_to_batch(self):
        client = MagicMock()
        client.post = AsyncMock(
            return_value=_response({"data": [{"embedding": [0.7, 0.8]}]})
        )
        with patch(
            "app.integrations.embeddings.openai.http_clients",
            MagicMock(embedding_client=client),
        ):
            res = await openai_embeddings.embed_text("single")

        assert res == [0.7, 0.8]
        _, kwargs = client.post.call_args
        assert kwargs["json"]["input"] == ["single"]

    @pytest.mark.asyncio
    async def test_embed_batch_propagates_http_error(self):
        client = MagicMock()
        error_response = MagicMock(status_code=500)
        client.post = AsyncMock(
            side_effect=httpx.HTTPStatusError(
                "boom",
                request=MagicMock(url="https://api.openai.com/v1/embeddings"),
                response=error_response,
            )
        )
        with patch(
            "app.integrations.embeddings.openai.call_with_retry",
            new_callable=AsyncMock,
        ) as mock_retry:
            mock_retry.side_effect = httpx.HTTPStatusError(
                "boom", request=MagicMock(), response=error_response
            )
            with pytest.raises(httpx.HTTPStatusError):
                await openai_embeddings.embed_batch(["a"])

    @pytest.mark.asyncio
    async def test_embed_batch_pads_short_response(self):
        client = MagicMock()
        client.post = AsyncMock(
            return_value=_response({"data": [{"embedding": [0.1]}]})
        )
        with patch(
            "app.integrations.embeddings.openai.http_clients",
            MagicMock(embedding_client=client),
        ):
            res = await openai_embeddings.embed_batch(["a", "b"])

        assert res == [[0.1], []]


class TestOpenAIRealHttpRequest:
    @pytest.mark.asyncio
    async def test_embed_batch_sends_real_http_request_with_url_and_auth(self):
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["method"] = request.method
            captured["url"] = str(request.url)
            captured["authorization"] = request.headers.get("Authorization")
            captured["body"] = json.loads(request.content)
            return httpx.Response(200, json={"data": [{"embedding": [0.4, 0.5]}]})

        transport = httpx.MockTransport(handler)
        real_client = httpx.AsyncClient(transport=transport)
        try:
            with patch.object(
                openai_embeddings.http_clients, "_embedding_client", real_client
            ), patch.object(
                openai_embeddings.http_clients, "_started", True
            ), patch.object(
                openai_embeddings.settings, "EMBEDDING_API_KEY", "sk-test-123"
            ), patch.object(
                openai_embeddings.settings,
                "EMBEDDING_API_URL",
                "https://openai.example/v1",
            ):
                res = await openai_embeddings.embed_batch(["hello world"])
        finally:
            await real_client.aclose()

        assert res == [[0.4, 0.5]]
        assert captured["method"] == "POST"
        assert captured["url"] == "https://openai.example/v1/embeddings"
        assert captured["authorization"] == "Bearer sk-test-123"
        assert captured["body"]["input"] == ["hello world"]

    @pytest.mark.asyncio
    async def test_embed_batch_uses_default_url_without_override(self):
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            return httpx.Response(200, json={"data": [{"embedding": [0.1]}]})

        transport = httpx.MockTransport(handler)
        real_client = httpx.AsyncClient(transport=transport)
        try:
            with patch.object(
                openai_embeddings.http_clients, "_embedding_client", real_client
            ), patch.object(
                openai_embeddings.http_clients, "_started", True
            ), patch.object(
                openai_embeddings.settings, "EMBEDDING_API_KEY", None
            ), patch.object(
                openai_embeddings.settings, "EMBEDDING_API_URL", None
            ):
                res = await openai_embeddings.embed_batch(["t"])
        finally:
            await real_client.aclose()

        assert res == [[0.1]]
        assert captured["url"] == "https://api.openai.com/v1/embeddings"
