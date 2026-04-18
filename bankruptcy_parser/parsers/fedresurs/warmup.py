from __future__ import annotations

import asyncio

from loguru import logger

from ...config import Settings
from ...schemas import TransientParserError
from ..browser import launch_browser_context
from .http_client import BASE_URL, QRATOR_BAN_MARKER, QratorBanned


class FedresursWarmup:
    """Одноразовый прогон Qrator-челленджа через headed/headless Chrome"""

    def __init__(self, settings: Settings, proxy: str) -> None:
        self._settings = settings
        self._proxy = proxy

        self._ban_detected = asyncio.Event()
        self._qrator_ok = asyncio.Event()
        self._backend_ok = asyncio.Event()
        self._response_tasks: set[asyncio.Task] = set()

    async def run(self) -> dict[str, str]:
        """Внешний обёрткой накрыт watchdog, warmup не может висеть дольше 60 секунд"""
        try:
            return await asyncio.wait_for(self._run_impl(), timeout=60)
        except asyncio.TimeoutError as exc:
            logger.error(
                "[fedresurs] warmup watchdog: warmup висит >60 секунд, прерываем "
                "(proxy={})",
                self._proxy or "<direct>",
            )
            raise TransientParserError(
                f"warmup: превышен watchdog 60s ({self._proxy or '<direct>'})"
            ) from exc

    async def _run_impl(self) -> dict[str, str]:
        from patchright.async_api import async_playwright

        logger.info(
            "[fedresurs] warmup (headless={}, proxy={})",
            self._settings.browser_headless,
            self._proxy or "<direct>",
        )

        browser = None
        async with async_playwright() as pw:
            try:
                logger.debug("[fedresurs] запускаю браузер...")
                browser, ctx = await launch_browser_context(pw, self._settings, self._proxy)
                page = await ctx.new_page()
                page.on("response", self._schedule_on_response)
                logger.debug("[fedresurs] браузер готов, вешаю колбэки")

                logger.info("[fedresurs] переход на {}/", BASE_URL)
                goto_task = asyncio.create_task(
                    page.goto(f"{BASE_URL}/", wait_until="commit", timeout=10_000)
                )
                ban_task = asyncio.create_task(self._ban_detected.wait())
                try:
                    done, _ = await asyncio.wait(
                        {goto_task, ban_task},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    if ban_task in done:
                        logger.info("[fedresurs] бан пойман во время goto, прерываем")
                    elif goto_task in done:
                        exc = goto_task.exception()
                        if exc is not None:
                            logger.debug(
                                "[fedresurs] goto завершился с {}: {}",
                                type(exc).__name__, exc,
                            )
                        else:
                            logger.debug("[fedresurs] goto успешен")
                finally:
                    for t in (goto_task, ban_task):
                        if not t.done():
                            t.cancel()
                    await asyncio.gather(goto_task, ban_task, return_exceptions=True)

                logger.debug("[fedresurs] post-goto, ban_detected={}", self._ban_detected.is_set())

                await self._wait_for_ban_or_backend(timeout=25)

                if self._ban_detected.is_set():
                    logger.warning(
                        "[fedresurs] БАН ПОДТВЕРЖДЁН, закрываю браузер ({})",
                        self._proxy or "<direct>",
                    )
                    raise QratorBanned(
                        f"warmup: IP забанен Qrator ({self._proxy or '<direct>'})"
                    )

                if not self._backend_ok.is_set():
                    raise TransientParserError(
                        "fedresurs: /backend/* недоступен и бан не зафиксирован"
                    )

                return await self._collect_cookies(ctx)
            finally:
                logger.debug("[fedresurs] cleanup: отменяю response tasks")
                await self._cleanup_response_tasks()
                if browser is not None:
                    logger.debug("[fedresurs] cleanup: закрываю браузер")
                    try:
                        await asyncio.wait_for(browser.close(), timeout=10)
                    except asyncio.TimeoutError:
                        logger.warning("[fedresurs] browser.close() >10s, идём дальше")
                    except Exception as exc:
                        logger.warning("[fedresurs] browser.close() failed: {}", exc)
                    logger.debug("[fedresurs] cleanup: done")

    def _schedule_on_response(self, response) -> None:
        """Sync-колбэк от patchright: заворачиваем async-обработчик в task"""
        task = asyncio.ensure_future(self._on_response(response))
        self._response_tasks.add(task)
        task.add_done_callback(self._response_tasks.discard)

    async def _on_response(self, resp) -> None:
        if resp.status == 403 and "fedresurs.ru" in resp.url:
            logger.warning("[fedresurs] warmup: HTTP 403 на {}", resp.url)
            self._ban_detected.set()
            return

        if resp.status != 200 or "fedresurs.ru" not in resp.url:
            return

        if "/__qrator/validate" in resp.url:
            self._qrator_ok.set()
        if "/backend/" in resp.url:
            self._backend_ok.set()

        try:
            content_type = resp.headers.get("content-type", "")
            if "json" in content_type:
                return
            body = await resp.text()
            if QRATOR_BAN_MARKER in body:
                logger.warning("[fedresurs] warmup: бан-маркер в теле на {}", resp.url)
                self._ban_detected.set()
        except Exception:
            pass

    async def _wait_for_ban_or_backend(self, timeout: float) -> None:

        ban_task = asyncio.create_task(self._ban_detected.wait())
        backend_task = asyncio.create_task(self._backend_ok.wait())
        try:
            done, _ = await asyncio.wait(
                {ban_task, backend_task},
                timeout=timeout,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if not done:
                logger.debug("[fedresurs] wait_for_ban_or_backend: таймаут {}с", timeout)
            elif ban_task in done:
                logger.debug("[fedresurs] wait_for_ban_or_backend: пойман бан")
            else:
                logger.debug("[fedresurs] wait_for_ban_or_backend: /backend/* ответил")
        finally:
            for t in (ban_task, backend_task):
                if not t.done():
                    t.cancel()
            await asyncio.gather(ban_task, backend_task, return_exceptions=True)

    @staticmethod
    async def _collect_cookies(ctx) -> dict[str, str]:
        cookies = await ctx.cookies()
        jar = {
            c["name"]: c["value"]
            for c in cookies
            if c["domain"].endswith("fedresurs.ru")
        }
        logger.info("[fedresurs] warmup done, {} cookies", len(jar))
        return jar

    async def _cleanup_response_tasks(self) -> None:
        for task in list(self._response_tasks):
            task.cancel()
        if self._response_tasks:
            await asyncio.gather(*self._response_tasks, return_exceptions=True)
