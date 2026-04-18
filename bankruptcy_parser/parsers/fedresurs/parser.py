from __future__ import annotations

import asyncio
from datetime import datetime

from loguru import logger

from ...schemas import (
    DataNotFoundError,
    FedresursResult,
    PermanentParserError,
)
from ..base import BaseParser
from ..proxy_pool import ProxyPool
from .http_client import BASE_URL, FedresursHttpClient, QratorBanned, QratorExpired
from .warmup import FedresursWarmup


class FedresursParser(BaseParser):
    """Парсер fedresurs.ru. Warmup через Patchright, запросы через curl_cffi"""

    name = "fedresurs"

    def __init__(self, settings=None) -> None:
        super().__init__(settings)
        self._client: FedresursHttpClient | None = None
        self._rewarmup_lock = asyncio.Lock()
        self._proxies = ProxyPool(self._settings.get_proxy_list(), owner="fedresurs")

    async def _open_resources(self) -> None:
        cookies = await self._with_retry(self._warmup_with_rotation, label="warmup")
        self._client = FedresursHttpClient(cookies, self._proxies.current)

    async def _close_resources(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    async def fetch(self, inn: str) -> FedresursResult:
        return await self._with_retry(self._fetch_once, inn, label=f"fetch({inn})")

    async def _warmup_with_rotation(self) -> dict[str, str]:
        """Пройти warmup, перебирая все доступные прокси при обнаружении бана"""
        if self._proxies.is_empty:
            try:
                return await FedresursWarmup(self._settings, "").run()
            except QratorBanned as exc:
                msg = (
                    "fedresurs: IP забанен Qrator, прокси не настроены. "
                    "Добавьте PROXY_URLS=http://user:pass@host:port,... в .env "
                    "для автоматической ротации"
                )
                logger.error("[fedresurs] {}", msg)
                raise PermanentParserError(msg) from exc

        attempts = self._proxies.size
        last_exc: QratorBanned | None = None

        for attempt in range(1, attempts + 1):
            proxy = self._proxies.current
            logger.info(
                "[fedresurs] warmup attempt {}/{} через {}",
                attempt, attempts, proxy,
            )
            try:
                return await FedresursWarmup(self._settings, proxy).run()
            except QratorBanned as exc:
                last_exc = exc
                logger.warning(
                    "[fedresurs] прокси {} забанен ({}/{}), пробуем следующий",
                    proxy, attempt, attempts,
                )
                self._proxies.rotate()

        msg = (
            f"fedresurs: все {attempts} прокси из PROXY_URLS забанены Qrator. "
            "Добавьте свежие прокси в .env и перезапустите"
        )
        logger.error("[fedresurs] {}", msg)
        raise PermanentParserError(msg) from last_exc

    async def _fetch_once(self, inn: str) -> FedresursResult:
        assert self._client is not None, "parser not opened"
        try:
            found = await asyncio.to_thread(self._search_by_inn, inn)
            if found is None:
                raise DataNotFoundError(f"ИНН {inn} не найден на fedresurs")

            guid = found["guid"]
            is_person = len(inn) == 12
            bankruptcy = await asyncio.to_thread(self._fetch_bankruptcy, guid, is_person)
        except DataNotFoundError:
            raise
        except QratorBanned:
            await self._handle_ban()
            raise
        except QratorExpired:
            await self._handle_cookie_expiry()
            raise

        case_number, last_date = self._extract_case_and_last_date(bankruptcy)
        return FedresursResult(
            inn=inn,
            name=found.get("name"),
            entity_guid=guid,
            case_number=case_number,
            last_publication_date=last_date,
        )

    async def _handle_ban(self) -> None:
        """Бан во время fetch: ротация прокси + re-warmup"""
        async with self._rewarmup_lock:
            self._proxies.rotate()
            logger.warning("[fedresurs] бан во время fetch — re-warmup со сменой прокси")
            cookies = await self._warmup_with_rotation()
            await self._rebuild_client(cookies)

    async def _handle_cookie_expiry(self) -> None:
        """401: cookies протухли, прокси не меняем — только re-warmup"""
        async with self._rewarmup_lock:
            logger.warning("[fedresurs] 401 — re-warmup")
            cookies = await self._warmup_with_rotation()
            await self._rebuild_client(cookies)

    async def _rebuild_client(self, cookies: dict[str, str]) -> None:
        if self._client is not None:
            self._client.close()
        self._client = FedresursHttpClient(cookies, self._proxies.current)

    def _search_by_inn(self, inn: str) -> dict | None:
        assert self._client is not None
        endpoint = "persons" if len(inn) == 12 else "companies"
        resp = self._client.get(
            f"{BASE_URL}/backend/{endpoint}",
            params={"searchString": inn, "limit": 15, "offset": 0, "isActive": "true"},
        )
        items = (resp.json() or {}).get("pageData") or []
        return items[0] if items else None

    def _fetch_bankruptcy(self, guid: str, is_person: bool) -> dict:
        assert self._client is not None
        kind = "persons" if is_person else "companies"
        resp = self._client.get(f"{BASE_URL}/backend/{kind}/{guid}/bankruptcy")
        return resp.json() or {}

    @staticmethod
    def _extract_case_and_last_date(
        bankruptcy: dict,
    ) -> tuple[str | None, datetime | None]:
        """Из ответа /backend/{kind}/{guid}/bankruptcy достать номер дела
        и дату последней публикации"""
        cases = bankruptcy.get("legalCases") or []
        if not cases:
            return None, None

        case = cases[0]
        case_number: str | None = case.get("number")

        pubs = case.get("lastPublications") or []
        dates_iso = [p.get("datePublish") for p in pubs if p.get("datePublish")]
        if not dates_iso:
            return case_number, None

        try:
            last_dt = max(
                datetime.fromisoformat(d.replace("Z", "+00:00")) for d in dates_iso
            )
        except ValueError:
            return case_number, None

        return case_number, last_dt
