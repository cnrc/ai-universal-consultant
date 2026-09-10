"""Замер времени этапов запроса."""

from __future__ import annotations

import time
from contextlib import asynccontextmanager
from typing import AsyncIterator

import structlog

logger = structlog.get_logger(__name__)


@asynccontextmanager
async def timed(stage: str, **extra) -> AsyncIterator[None]:
    """Замеряет время async-операции и записывает в лог."""
    start = time.monotonic()
    try:
        yield
    finally:
        duration_ms = (time.monotonic() - start) * 1000
        logger.info(
            f"timing_{stage}",
            stage=stage,
            duration_ms=round(duration_ms, 1),
            **extra,
        )
