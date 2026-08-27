import asyncio
import pytest
from unittest.mock import patch

from app.core.timing import timed


class TestTimed:
    @pytest.mark.asyncio
    async def test_logs_duration(self):
        with patch("app.core.timing.logger") as mock_logger:
            async with timed("test_op", provider="test"):
                await asyncio.sleep(0.05)

            mock_logger.info.assert_called_once()
            kwargs = mock_logger.info.call_args.kwargs
            assert kwargs["stage"] == "test_op"
            assert kwargs["provider"] == "test"
            assert kwargs["duration_ms"] >= 40

    @pytest.mark.asyncio
    async def test_logs_even_on_error(self):
        with patch("app.core.timing.logger") as mock_logger:
            with pytest.raises(ValueError):
                async with timed("failing_op"):
                    raise ValueError("boom")

            mock_logger.info.assert_called_once()
            assert mock_logger.info.call_args.kwargs["stage"] == "failing_op"
