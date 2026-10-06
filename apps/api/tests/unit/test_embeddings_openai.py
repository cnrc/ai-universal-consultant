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
