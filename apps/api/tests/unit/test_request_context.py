import asyncio
import pytest
from app.core.request_context import TimeBudget, set_request_id, get_request_id


class TestTimeBudget:
    def test_fresh_budget_not_expired(self):
        budget = TimeBudget(10.0)
        assert not budget.expired
        assert budget.remaining() > 9.0

    def test_has_time_for_within_budget(self):
        budget = TimeBudget(10.0)
        assert budget.has_time_for(5.0) is True

    def test_has_time_for_over_budget(self):
        budget = TimeBudget(10.0)
        assert budget.has_time_for(11.0) is False

    @pytest.mark.asyncio
    async def test_budget_expires_after_sleep(self):
        budget = TimeBudget(0.05)  # 50ms
        await asyncio.sleep(0.06)
        assert budget.expired is True
        assert budget.remaining() == 0.0

    def test_elapsed_grows(self):
        budget = TimeBudget(100.0)
        assert budget.elapsed >= 0.0
        assert budget.elapsed < 1.0

    @pytest.mark.asyncio
    async def test_run_success(self):
        budget = TimeBudget(10.0)

        async def _quick_task():
            return "ok"

        result = await budget.run("quick", _quick_task())
        assert result == "ok"

    @pytest.mark.asyncio
    async def test_run_times_out_and_cancels(self):
        from app.core.provider_errors import ProviderBudgetExhaustedError

        budget = TimeBudget(10.0)
        task_cancelled = False

        async def _hanging_task():
            nonlocal task_cancelled
            try:
                await asyncio.sleep(5.0)
            except asyncio.CancelledError:
                task_cancelled = True
                raise

        budget._budget = 2.1
        budget._start = budget._start - 2.05
        from unittest.mock import patch

        with patch("app.core.config.settings.MIN_RETRY_BUDGET_SECONDS", 0.02):
            budget = TimeBudget(0.05)
            with pytest.raises(ProviderBudgetExhaustedError) as exc_info:
                await budget.run("hanging_stage", _hanging_task())

            assert exc_info.value.provider == "hanging_stage"
            assert task_cancelled is True

    @pytest.mark.asyncio
    async def test_run_precheck_fails(self):
        from app.core.provider_errors import ProviderBudgetExhaustedError

        budget = TimeBudget(1.0)
        called = False

        async def _task():
            nonlocal called
            called = True
            return "done"

        with pytest.raises(ProviderBudgetExhaustedError) as exc_info:
            await budget.run("precheck_stage", _task())

        assert exc_info.value.provider == "precheck_stage"
        assert called is False

    @pytest.mark.asyncio
    async def test_enforce_context_manager(self):
        from unittest.mock import patch
        from app.core.provider_errors import ProviderBudgetExhaustedError

        with patch("app.core.config.settings.MIN_RETRY_BUDGET_SECONDS", 0.02):
            budget = TimeBudget(0.05)
            with pytest.raises(ProviderBudgetExhaustedError) as exc_info:
                async with budget.enforce("enforce_stage"):
                    await asyncio.sleep(0.1)

            assert exc_info.value.provider == "enforce_stage"


class TestRequestId:
    def test_set_and_get(self):
        rid = set_request_id("test-abc-123")
        assert rid == "test-abc-123"
        assert get_request_id() == "test-abc-123"

    def test_auto_generate_12_chars(self):
        rid = set_request_id()
        assert len(rid) == 12
        assert rid.isalnum()
