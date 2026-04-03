from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from threading import local
from typing import Mapping


DEFAULT_TIMEOUT = 20.0
DEFAULT_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Upgrade-Insecure-Requests": "1",
}
_THREAD_STATE = local()


@dataclass(frozen=True)
class RequestOptions:
    cookies: dict[str, str]
    headers: dict[str, str]
    proxy: str | None
    timeout: float


@dataclass(frozen=True)
class ResponseData:
    url: str
    status_code: int
    headers: dict[str, str]
    text: str


def normalize_request_options(
    *,
    cookies: Mapping[str, str] | None = None,
    headers: Mapping[str, str] | None = None,
    proxy: str | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> RequestOptions:
    normalized_headers = dict(DEFAULT_HEADERS)
    if headers:
        normalized_headers.update({str(key): str(value) for key, value in headers.items()})

    normalized_cookies = {}
    if cookies:
        normalized_cookies = {str(key): str(value) for key, value in cookies.items()}

    normalized_proxy = proxy.strip() if proxy else None
    normalized_timeout = float(timeout)
    if normalized_timeout <= 0:
        raise ValueError("timeout must be greater than zero")

    return RequestOptions(
        cookies=normalized_cookies,
        headers=normalized_headers,
        proxy=normalized_proxy,
        timeout=normalized_timeout,
    )


@lru_cache(maxsize=1)
def _load_curl_requests():
    from curl_cffi import requests as curl_requests

    return curl_requests


def _get_session():
    session = getattr(_THREAD_STATE, "session", None)
    if session is not None:
        return session

    curl_requests = _load_curl_requests()
    session = curl_requests.Session()
    session.headers.update(DEFAULT_HEADERS)
    _THREAD_STATE.session = session
    return session


def _reset_session_for_testing() -> None:
    if hasattr(_THREAD_STATE, "session"):
        delattr(_THREAD_STATE, "session")


def fetch_response(url: str, options: RequestOptions) -> ResponseData:
    session = _get_session()
    proxies = None
    if options.proxy:
        proxies = {"http": options.proxy, "https": options.proxy}

    cookie_jar = getattr(session, "cookies", None)
    if cookie_jar is not None:
        cookie_jar.clear()

    try:
        response = session.get(
            url,
            impersonate="chrome",
            headers=options.headers,
            cookies=options.cookies or None,
            proxies=proxies,
            allow_redirects=True,
            timeout=options.timeout,
        )
    finally:
        if cookie_jar is not None:
            cookie_jar.clear()

    response_headers = {str(key): str(value) for key, value in response.headers.items()}
    return ResponseData(
        url=str(response.url),
        status_code=int(response.status_code),
        headers=response_headers,
        text=str(response.text),
    )
