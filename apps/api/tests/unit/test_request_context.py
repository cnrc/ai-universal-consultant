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


class TestRequestId:
    def test_set_and_get(self):
        rid = set_request_id("test-abc-123")
        assert rid == "test-abc-123"
        assert get_request_id() == "test-abc-123"

    def test_auto_generate_12_chars(self):
        rid = set_request_id()
        assert len(rid) == 12
        assert rid.isalnum()
