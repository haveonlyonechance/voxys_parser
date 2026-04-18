from __future__ import annotations

from typing import TYPE_CHECKING

from ..config import Settings
from ..user_agents import random_user_agent

if TYPE_CHECKING:
    from patchright.async_api import Browser, BrowserContext, Playwright


async def launch_browser_context(
    pw: Playwright,
    settings: Settings,
    proxy: str = "",
) -> tuple[Browser, BrowserContext]:
    """Запустить Chromium с единой для всех парсеров конфигурацией"""
    launch_kwargs: dict = {
        "headless": settings.browser_headless,
        "channel": "chrome",
    }
    if proxy:
        launch_kwargs["proxy"] = {"server": proxy}

    browser = await pw.chromium.launch(**launch_kwargs)
    ctx = await browser.new_context(
        locale="ru-RU",
        timezone_id="Europe/Moscow",
        viewport={"width": 1400, "height": 900},
        user_agent=random_user_agent(),
    )
    return browser, ctx
