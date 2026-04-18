from __future__ import annotations

from itertools import cycle
from typing import Iterator

from loguru import logger


class ProxyPool:
    """
    Циклическая ротация прокси, общая для всех парсеров
    `owner` это префикс для логов, чтобы было видно, какой парсер ротирует прокси
    """

    def __init__(self, proxies: list[str], owner: str = "parser") -> None:
        self._proxies: list[str] = list(proxies)
        self._cycle: Iterator[str] | None = cycle(self._proxies) if self._proxies else None
        self._current: str = next(self._cycle) if self._cycle else ""
        self._owner = owner
        if self._proxies:
            logger.info("[{}] {} прокси загружено", owner, len(self._proxies))

    @property
    def current(self) -> str:
        return self._current

    @property
    def is_empty(self) -> bool:
        return self._cycle is None

    @property
    def size(self) -> int:
        return len(self._proxies)

    def rotate(self) -> str:
        """Перейти к следующему прокси и вернуть его"""
        if self._cycle is None:
            logger.warning(
                "[{}] смена прокси запрошена, но список пуст — "
                "добавьте PROXY_URLS в .env",
                self._owner,
            )
            return ""
        old = self._current
        self._current = next(self._cycle)
        logger.warning(
            "[{}] смена прокси: {} → {}",
            self._owner,
            old or "<direct>",
            self._current or "<direct>",
        )
        return self._current
