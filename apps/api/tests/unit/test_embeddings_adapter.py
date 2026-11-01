import asyncio
import threading
from unittest.mock import AsyncMock, patch

import pytest

from app.tasks.embeddings import (
    EmbeddingAdapterImpl,
    _worker_limit,
    split_into_batches,
)


class TestEmbeddingAdapter:
    @pytest.mark.asyncio
    async def test_embed_batch_splits_into_provider_batches(self):
        adapter = EmbeddingAdapterImpl()
        with patch("app.tasks.embeddings.settings.EMBEDDING_BATCH_SIZE", 2), patch(
            "app.tasks.embeddings.provider_embed_batch", new_callable=AsyncMock
        ) as mock_batch:

            async def fake_batch(texts, budget=None):
                return [[float(len(t))] for t in texts]

            mock_batch.side_effect = fake_batch
            res = await adapter.embed_batch(["t1", "t2", "t3", "t4", "t5"])
            assert len(res) == 5
            assert mock_batch.call_count == 3

    @pytest.mark.asyncio
    async def test_embed_batch_preserves_order(self):
        adapter = EmbeddingAdapterImpl()
        with patch("app.tasks.embeddings.settings.EMBEDDING_BATCH_SIZE", 10), patch(
            "app.tasks.embeddings.provider_embed_batch", new_callable=AsyncMock
        ) as mock_batch:
            mock_batch.side_effect = lambda texts, budget=None: [
                [float(texts.index(t) + 1)] for t in texts
            ]
            res = await adapter.embed_batch(["a", "b", "c"])
            assert res == [[1.0], [2.0], [3.0]]
            assert mock_batch.call_count == 1

    @pytest.mark.asyncio
    async def test_embed_batch_empty_returns_empty(self):
        adapter = EmbeddingAdapterImpl()
        with patch(
            "app.tasks.embeddings.provider_embed_batch", new_callable=AsyncMock
        ) as mock_batch:
            res = await adapter.embed_batch([])
            assert res == []
            mock_batch.assert_not_called()

    @pytest.mark.asyncio
    async def test_embed_batch_respects_concurrency_limit(self):
        adapter = EmbeddingAdapterImpl()
        with patch("app.tasks.embeddings.settings.EMBEDDING_MAX_CONCURRENCY", 2), patch(
            "app.tasks.embeddings.settings.EMBEDDING_BATCH_SIZE", 1
        ):
            adapter = EmbeddingAdapterImpl()
            state = {"current": 0, "max": 0}

            async def fake_batch(texts, budget=None):
                state["current"] += 1
                state["max"] = max(state["max"], state["current"])
                await asyncio.sleep(0.01)
                state["current"] -= 1
                return [[0.1] for _ in texts]

            with patch(
                "app.tasks.embeddings.provider_embed_batch", side_effect=fake_batch
            ):
                res = await adapter.embed_batch([f"t{i}" for i in range(8)])

        assert len(res) == 8
        assert state["max"] <= 2

    @pytest.mark.asyncio
    async def test_embed_batch_does_not_create_one_request_per_text(self):
        adapter = EmbeddingAdapterImpl()
        with patch("app.tasks.embeddings.settings.EMBEDDING_BATCH_SIZE", 50), patch(
            "app.tasks.embeddings.provider_embed_batch", new_callable=AsyncMock
        ) as mock_batch:
            mock_batch.side_effect = lambda texts, budget=None: [[0.1] for _ in texts]
            res = await adapter.embed_batch([f"t{i}" for i in range(100)])
            assert len(res) == 100
            assert mock_batch.call_count == 2

    @pytest.mark.asyncio
    async def test_embed_batch_forwards_budget(self):
        from app.core.request_context import TimeBudget

        adapter = EmbeddingAdapterImpl()
        budget = TimeBudget(300.0)
        with patch("app.tasks.embeddings.settings.EMBEDDING_BATCH_SIZE", 10), patch(
            "app.tasks.embeddings.provider_embed_batch", new_callable=AsyncMock
        ) as mock_batch:
            mock_batch.return_value = [[0.1]]
            await adapter.embed_batch(["t"], budget=budget)
            _, kwargs = mock_batch.call_args
            assert kwargs.get("budget") is budget

    @pytest.mark.asyncio
    async def test_embed_batch_forwards_budget_per_provider_batch(self):
        from app.core.request_context import TimeBudget

        adapter = EmbeddingAdapterImpl()
        budget = TimeBudget(300.0)
        with patch("app.tasks.embeddings.settings.EMBEDDING_BATCH_SIZE", 2), patch(
            "app.tasks.embeddings.provider_embed_batch", new_callable=AsyncMock
        ) as mock_batch:
            mock_batch.return_value = [[0.1], [0.2]]
            await adapter.embed_batch(["a", "b"], budget=budget)
            for call in mock_batch.call_args_list:
                assert call.kwargs.get("budget") is budget

    @pytest.mark.asyncio
    async def test_embed_one_delegates_to_embed_text(self):
        adapter = EmbeddingAdapterImpl()
        with patch(
            "app.tasks.embeddings.embed_text", new_callable=AsyncMock
        ) as mock_embed:
            mock_embed.return_value = [0.1, 0.2]
            res = await adapter.embed_one("t")
            assert res == [0.1, 0.2]
            mock_embed.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_embed_delegates_to_embed_batch(self):
        adapter = EmbeddingAdapterImpl()
        with patch("app.tasks.embeddings.settings.EMBEDDING_BATCH_SIZE", 10), patch(
            "app.tasks.embeddings.provider_embed_batch", new_callable=AsyncMock
        ) as mock_batch:
            mock_batch.return_value = [[0.1], [0.2]]
            res = await adapter.embed(["a", "b"])
            assert res == [[0.1], [0.2]]

    @pytest.mark.asyncio
    async def test_embed_batch_propagates_provider_error(self):
        adapter = EmbeddingAdapterImpl()
        with patch("app.tasks.embeddings.settings.EMBEDDING_BATCH_SIZE", 10), patch(
            "app.tasks.embeddings.provider_embed_batch", new_callable=AsyncMock
        ) as mock_batch:
            mock_batch.side_effect = RuntimeError("provider down")
            with pytest.raises(RuntimeError, match="provider down"):
                await adapter.embed_batch(["a", "b"])

    @pytest.mark.asyncio
    async def test_worker_limit_shared_between_adapters(self):
        with patch(
            "app.tasks.embeddings.settings.EMBEDDING_CONCURRENCY_PER_WORKER", 2
        ), patch("app.tasks.embeddings.settings.EMBEDDING_MAX_CONCURRENCY", 10), patch(
            "app.tasks.embeddings.settings.EMBEDDING_BATCH_SIZE", 1
        ):
            adapter_a = EmbeddingAdapterImpl()
            adapter_b = EmbeddingAdapterImpl()
            state = {"current": 0, "max": 0}

            async def fake_batch(texts, budget=None):
                state["current"] += 1
                state["max"] = max(state["max"], state["current"])
                await asyncio.sleep(0.01)
                state["current"] -= 1
                return [[0.1] for _ in texts]

            with patch(
                "app.tasks.embeddings.provider_embed_batch", side_effect=fake_batch
            ):
                await asyncio.gather(
                    adapter_a.embed_batch([f"a{i}" for i in range(6)]),
                    adapter_b.embed_batch([f"b{i}" for i in range(6)]),
                )

        assert state["max"] <= 2


class TestSplitIntoBatches:
    def test_splits_by_batch_size(self):
        with patch("app.tasks.embeddings.settings.EMBEDDING_BATCH_SIZE", 3):
            batches = split_into_batches([f"t{i}" for i in range(7)])
        assert [len(b) for b in batches] == [3, 3, 1]

    def test_respects_max_chars(self):
        with patch("app.tasks.embeddings.settings.EMBEDDING_BATCH_SIZE", 100), patch(
            "app.tasks.embeddings.settings.EMBEDDING_BATCH_MAX_CHARS", 10
        ):
            batches = split_into_batches(["x" * 6, "y" * 6, "z" * 6])
        assert batches == [["x" * 6], ["y" * 6], ["z" * 6]]

    def test_respects_max_tokens(self):
        with patch("app.tasks.embeddings.settings.EMBEDDING_BATCH_SIZE", 100), patch(
            "app.tasks.embeddings.settings.EMBEDDING_BATCH_MAX_TOKENS", 3
        ), patch("app.tasks.embeddings.settings.EMBEDDING_BATCH_MAX_CHARS", None):
            batches = split_into_batches(["a" * 8, "b" * 8, "c" * 8])
        assert len(batches) == 3

    def test_oversized_text_gets_its_own_batch(self):
        with patch("app.tasks.embeddings.settings.EMBEDDING_BATCH_SIZE", 10), patch(
            "app.tasks.embeddings.settings.EMBEDDING_BATCH_MAX_CHARS", 5
        ):
            batches = split_into_batches(["a" * 50, "b"])
        assert batches == [["a" * 50], ["b"]]

    def test_empty_input(self):
        with patch("app.tasks.embeddings.settings.EMBEDDING_BATCH_SIZE", 5):
            assert split_into_batches([]) == []

    def test_split_is_lossless(self):
        texts = [f"chunk-{i}" for i in range(23)]
        with patch("app.tasks.embeddings.settings.EMBEDDING_BATCH_SIZE", 5):
            batches = split_into_batches(texts)
        assert [t for b in batches for t in b] == texts


class TestWorkerLimit:
    def test_derived_from_celery_concurrency(self):
        with patch(
            "app.tasks.embeddings.settings.EMBEDDING_CONCURRENCY_PER_WORKER", None
        ), patch("app.tasks.embeddings.settings.EMBEDDING_MAX_CONCURRENCY", 6), patch(
            "app.tasks.embeddings.settings.CELERY_WORKER_CONCURRENCY", 3
        ):
            assert _worker_limit() == 2

    def test_never_below_one(self):
        with patch(
            "app.tasks.embeddings.settings.EMBEDDING_CONCURRENCY_PER_WORKER", None
        ), patch("app.tasks.embeddings.settings.EMBEDDING_MAX_CONCURRENCY", 2), patch(
            "app.tasks.embeddings.settings.CELERY_WORKER_CONCURRENCY", 8
        ):
            assert _worker_limit() == 1

    def test_explicit_per_worker_override_wins(self):
        with patch(
            "app.tasks.embeddings.settings.EMBEDDING_CONCURRENCY_PER_WORKER", 4
        ), patch("app.tasks.embeddings.settings.EMBEDDING_MAX_CONCURRENCY", 2), patch(
            "app.tasks.embeddings.settings.CELERY_WORKER_CONCURRENCY", 8
        ):
            assert _worker_limit() == 4

    def test_shared_across_event_loops_in_same_process(self):
        with patch(
            "app.tasks.embeddings.settings.EMBEDDING_CONCURRENCY_PER_WORKER", 1
        ), patch("app.tasks.embeddings.settings.EMBEDDING_MAX_CONCURRENCY", 10), patch(
            "app.tasks.embeddings.settings.EMBEDDING_BATCH_SIZE", 1
        ):
            state = {"current": 0, "max": 0}
            lock = threading.Lock()

            async def fake_batch(texts, budget=None):
                with lock:
                    state["current"] += 1
                    state["max"] = max(state["max"], state["current"])
                await asyncio.sleep(0.01)
                with lock:
                    state["current"] -= 1
                return [[0.1] for _ in texts]

            def run_worker(prefix):
                async def run():
                    adapter = EmbeddingAdapterImpl()
                    await adapter.embed_batch([f"{prefix}{i}" for i in range(3)])

                asyncio.run(run())

            with patch(
                "app.tasks.embeddings.provider_embed_batch", side_effect=fake_batch
            ):
                threads = [
                    threading.Thread(target=run_worker, args=(f"t{i}",))
                    for i in range(3)
                ]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join()

        assert state["max"] == 1
