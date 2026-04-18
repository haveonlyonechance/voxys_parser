from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ...schemas import PermanentParserError, TransientParserError
from ...user_agents import random_user_agent

if TYPE_CHECKING:
    from curl_cffi import requests as cffi_requests


BASE_URL = "https://fedresurs.ru"

_SEARCH_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ru,en;q=0.9",
    "Referer": f"{BASE_URL}/",
}

QRATOR_BAN_MARKER = "Доступ к сайту fedresurs.ru запрещен"


class QratorExpired(TransientParserError):
    """401 от Qrator, cookies протухли, нужен re-warmup без смены прокси"""


class QratorBanned(TransientParserError):
    """Qrator забанил IP — нужна смена прокси и re-warmup"""


class FedresursHttpClient:
    """Обёртка над curl_cffi-сессией с детекцией Qrator-банов"""

    def __init__(self, cookies: dict[str, str], proxy: str) -> None:
        self._session = self._build_session(cookies, proxy)

    @staticmethod
    def _build_session(cookies: dict[str, str], proxy: str) -> cffi_requests.Session:
        from curl_cffi import requests as cffi_requests

        kwargs: dict[str, Any] = {"impersonate": "chrome131"}
        if proxy:
            kwargs["proxies"] = {"http": proxy, "https": proxy}

        session = cffi_requests.Session(**kwargs)
        session.cookies.update(cookies)
        session.headers.update({**_SEARCH_HEADERS, "User-Agent": random_user_agent()})
        return session

    def close(self) -> None:
        self._session.close()

    def get(self, url: str, **kwargs: Any) -> cffi_requests.Response:
        try:
            resp = self._session.get(url, timeout=20, **kwargs)
        except Exception as exc:
            raise TransientParserError(f"network error: {exc}") from exc

        self._raise_for_status(url, resp)
        return resp

    @staticmethod
    def _raise_for_status(url: str, resp: cffi_requests.Response) -> None:
        status = resp.status_code

        if status == 401:
            raise QratorExpired(url)
        if status == 403:
            raise QratorBanned(f"IP забанен Qrator (HTTP 403): {url}")
        if status in (408, 429) or status >= 500:
            raise TransientParserError(f"{status} on {url}")
        if status >= 400:
            raise PermanentParserError(f"{status} on {url}: {resp.text[:200]}")

        content_type = resp.headers.get("content-type", "")
        if "json" not in content_type and QRATOR_BAN_MARKER in resp.text:
            raise QratorBanned(f"IP забанен Qrator (HTML 200 ban-page): {url}")
