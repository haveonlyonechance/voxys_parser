from __future__ import annotations

import asyncio
import random
from abc import ABC, abstractmethod
from typing import Any, Awaitable, Callable, TypeVar

from loguru import logger
from tenacity import (
    AsyncRetrying,
    before_sleep_log,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
    wait_random,
)

from ..config import Settings, get_settings
from ..schemas import TransientParserError

T = TypeVar("T")


class AsyncRateLimiter:

    __slots__ = ("_delay", "_lock", "_last")

    def __init__(self, delay: float) -> None:
        self._delay = max(0.0, delay)
        self._lock = asyncio.Lock()
        self._last = 0.0

    async def wait(self) -> None:
        if self._delay == 0.0:
            return
        async with self._lock:
            loop = asyncio.get_running_loop()
            now = loop.time()
            sleep_for = self._delay - (now - self._last)
            if sleep_for > 0:
                await asyncio.sleep(sleep_for + random.uniform(0, 0.3))
            self._last = loop.time()


class BaseParser(ABC):
    """Базовый класс для всех парсеров"""

    name: str = "base"

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._rate_limiter = AsyncRateLimiter(self._settings.request_delay)
        self._started = False

    async def __aenter__(self) -> "BaseParser":
        await self.open()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.close()

    async def open(self) -> None:
        if self._started:
            return
        await self._open_resources()
        self._started = True

    async def close(self) -> None:
        if not self._started:
            return
        try:
            await self._close_resources()
        finally:
            self._started = False

    @abstractmethod
    async def _open_resources(self) -> None: ...

    @abstractmethod
    async def _close_resources(self) -> None: ...

    async def _with_retry(
        self,
        func: Callable[..., Awaitable[T]],
        *args: Any,
        label: str = "",
        **kwargs: Any,
    ) -> T:
        """Выполнить func с повторными попытками при TransientParserError
        Использует экспоненциальный backoff с джиттером. Перманентные ошибки
        (PermanentParserError, DataNotFoundError) не ретраятся, tenacity их
        не перехватывает, они сразу пробрасываются выше
        """
        s = self._settings
        retrying = AsyncRetrying(
            stop=stop_after_attempt(s.retry_max_attempts),
            wait=(
                wait_exponential(multiplier=s.retry_backoff_base, max=s.retry_backoff_max)
                + wait_random(0, 1)
            ),
            retry=retry_if_exception_type(TransientParserError),
            before_sleep=before_sleep_log(logger, "WARNING"),  # type: ignore[arg-type]
            reraise=True,
        )
        op_name = label or func.__name__
        async for attempt in retrying:
            with attempt:
                logger.debug("[{}] {} attempt {}", self.name, op_name, attempt.retry_state.attempt_number)
                await self._rate_limiter.wait()
                return await func(*args, **kwargs)

        raise RuntimeError("unreachable")
