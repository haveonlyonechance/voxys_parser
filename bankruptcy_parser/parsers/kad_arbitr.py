from __future__ import annotations

import asyncio
import re
from datetime import date, datetime
from typing import TYPE_CHECKING
from urllib.parse import quote

from loguru import logger
from selectolax.parser import HTMLParser

from ..schemas import (
    DataNotFoundError,
    KadDocument,
    KadResult,
    PermanentParserError,
    TransientParserError,
)
from .base import BaseParser
from .browser import launch_browser_context
from .proxy_pool import ProxyPool

if TYPE_CHECKING:
    from patchright.async_api import Browser, BrowserContext, Page, Playwright

BASE_URL = "https://kad.arbitr.ru"

_GUID_RE = re.compile(r"/Card/([0-9a-f\-]{36})")
_POPUP_CLOSE_SELECTORS = (".b-popup-close", ".popup-close", ".b-popup .close", "a.close")
_INPUT_SELECTOR = "#sug-cases input[type='text']"
_SUBMIT_SELECTOR = "#b-form-submit button"


class KadArbitrParser(BaseParser):
    """Парсер kad.arbitr.ru возвращает хронологию документов по номеру дела"""

    name = "kad.arbitr"

    def __init__(self, settings=None) -> None:
        super().__init__(settings)
        self._pw: Playwright | None = None
        self._browser: Browser | None = None
        self._ctx: BrowserContext | None = None
        self._rebuild_lock = asyncio.Lock()
        self._proxies = ProxyPool(self._settings.get_proxy_list(), owner="kad.arbitr")

    async def _open_resources(self) -> None:
        from patchright.async_api import async_playwright

        self._pw = await async_playwright().start()
        await self._build_browser()
        logger.info("[kad.arbitr] browser started")

    async def _build_browser(self) -> None:
        """Поднять browser+context на текущем прокси из пула"""
        assert self._pw is not None, "playwright not started"
        self._browser, self._ctx = await launch_browser_context(
            self._pw, self._settings, self._proxies.current
        )

    async def _rotate_and_rebuild(self) -> None:
        """Сменить прокси и пересоздать браузер"""
        async with self._rebuild_lock:
            self._proxies.rotate()
            logger.warning(
                "[kad.arbitr] пересоздаю браузер на новом прокси: {}",
                self._proxies.current or "<direct>",
            )

            if self._ctx is not None:
                try:
                    await asyncio.wait_for(self._ctx.close(), timeout=10)
                except Exception as exc:
                    logger.warning("[kad.arbitr] ctx.close failed: {}", exc)
                self._ctx = None
            if self._browser is not None:
                try:
                    await asyncio.wait_for(self._browser.close(), timeout=10)
                except Exception as exc:
                    logger.warning("[kad.arbitr] browser.close failed: {}", exc)
                self._browser = None
            await self._build_browser()

    async def _close_resources(self) -> None:
        if self._ctx is not None:
            await self._ctx.close()
            self._ctx = None
        if self._browser is not None:
            await self._browser.close()
            self._browser = None
        if self._pw is not None:
            await self._pw.stop()
            self._pw = None

    async def fetch(self, case_number: str) -> KadResult:
        return await self._with_retry(self._fetch_once, case_number, label=f"fetch({case_number})")

    async def _fetch_once(self, case_number: str) -> KadResult:
        assert self._ctx is not None, "parser not opened"
        page = await self._ctx.new_page()
        try:
            try:
                guid = await self._find_guid(page, case_number)
                if guid is None:
                    raise DataNotFoundError(f"дело {case_number!r} не найдено в kad.arbitr")
                html = await self._load_card_html(page, guid)
            except TransientParserError:

                if not self._proxies.is_empty:
                    await page.close()
                    page = None
                    await self._rotate_and_rebuild()
                raise

            documents = self._parse_card(html)
            return KadResult(case_number=case_number, case_guid=guid, documents=documents)
        finally:
            if page is not None:
                try:
                    await page.close()
                except Exception:
                    pass

    async def _find_guid(self, page: Page, case_number: str) -> str | None:
        """Найти guid карточки дела тремя способами: форма -> DOM -> query-string fallback"""
        search_body: dict[str, str | None] = {"body": None}

        async def on_response(resp) -> None:
            if resp.url.endswith("/Kad/SearchInstances") and resp.status == 200:
                try:
                    search_body["body"] = await resp.text()
                except Exception:
                    pass

        page.on("response", lambda r: asyncio.create_task(on_response(r)))

        await self._goto(page, f"{BASE_URL}/")

        await page.wait_for_timeout(1_500)
        await self._close_popup(page)
        await self._submit_search_form(page, case_number)

        for _ in range(30):
            if search_body["body"]:
                break
            await page.wait_for_timeout(500)

        if search_body["body"]:
            if m := _GUID_RE.search(search_body["body"]):
                return m.group(1)

        if m := _GUID_RE.search(await page.content()):
            return m.group(1)

        await self._goto(page, f"{BASE_URL}/?CaseNumbers={quote(case_number)}")

        await page.wait_for_timeout(2_000)
        if m := _GUID_RE.search(await page.content()):
            return m.group(1)

        return None

    @staticmethod
    async def _close_popup(page: Page) -> None:
        for sel in _POPUP_CLOSE_SELECTORS:
            try:
                el = await page.query_selector(sel)
                if el and await el.is_visible():
                    await el.click()
                    await page.wait_for_timeout(500)
                    return
            except Exception:
                continue
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(300)

    @staticmethod
    async def _submit_search_form(page: Page, case_number: str) -> None:
        try:
            await page.wait_for_selector(_INPUT_SELECTOR, state="visible", timeout=10_000)
        except Exception as exc:
            raise TransientParserError(f"поле поиска не появилось: {exc}") from exc

        el = await page.query_selector(_INPUT_SELECTOR)
        if el is None:
            raise PermanentParserError("сломан селектор #sug-cases input")

        await el.click()
        await el.fill("")

        await page.keyboard.type(case_number, delay=40)
        await page.wait_for_timeout(500)
        await page.keyboard.press("Escape")

        btn = await page.query_selector(_SUBMIT_SELECTOR)
        if btn is None:
            await el.focus()
            await page.keyboard.press("Enter")
            return
        await btn.click()

    @staticmethod
    async def _goto(page: Page, url: str) -> None:
        try:
            resp = await page.goto(url, wait_until="domcontentloaded", timeout=60_000)
        except Exception as exc:
            raise TransientParserError(f"goto {url} failed: {exc}") from exc

        if resp is None:
            return
        if resp.status in (403, 408, 429) or resp.status >= 500:
            raise TransientParserError(f"{resp.status} on {url}")
        if resp.status >= 400:
            raise PermanentParserError(f"{resp.status} on {url}")

    async def _load_card_html(self, page: Page, guid: str) -> str:
        await self._goto(page, f"{BASE_URL}/Card/{guid}")

        try:
            await page.wait_for_selector(".js-chrono-item-header, .b-chrono-item",
                                         timeout=15_000)
        except Exception:
            logger.debug("[kad.arbitr] no chrono items in /Card/{}", guid)

        await page.wait_for_timeout(1_000)
        return await page.content()

    @staticmethod
    def _parse_card(html: str) -> list[KadDocument]:
        tree = HTMLParser(html)
        docs: list[KadDocument] = []

        for node in tree.css(".js-chrono-item-header"):
            date_node = node.css_first(".b-reg-date")
            if date_node is None:
                continue

            parsed_date = _parse_ru_date(date_node.text(strip=True))
            if parsed_date is None:
                continue

            link_node = node.css_first(".b-case-result a")
            if link_node is None:
                continue

            docs.append(KadDocument(
                date=parsed_date,
                title=link_node.text(strip=True),
                pdf_url=link_node.attributes.get("href"),
                court=node.attributes.get("data-court"),
                item_id=node.attributes.get("data-id"),
            ))
        return docs


def _parse_ru_date(s: str) -> date | None:
    """Разобрать дату формата '24.09.2025'. Вернуть None при невалидном значении"""
    try:
        return datetime.strptime(s, "%d.%m.%Y").date()
    except ValueError:
        return None
