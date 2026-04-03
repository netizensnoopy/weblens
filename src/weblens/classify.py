from __future__ import annotations

import re

from .errors import AuthenticationError, BlockedError, ExtractionError, JavaScriptRequiredError
from .http import ResponseData


_BLOCK_PATTERNS = (
    "cloudflare",
    "captcha",
    "access denied",
    "forbidden",
    "unusual traffic",
    "bot detection",
    "verify you are human",
)
_WHITESPACE_RE = re.compile(r"\s+")
_OBVIOUS_JS_SHELL_MARKERS = (
    "__next",
    "__nuxt",
    "webpack",
    "__remix_context",
    'id="__next"',
    "id='__next'",
    'id="app"',
)


def _normalized_text(value: str) -> str:
    return _WHITESPACE_RE.sub(" ", value).lower()


def looks_like_blocked(response: ResponseData) -> bool:
    haystack = _normalized_text(response.text)
    return any(pattern in haystack for pattern in _BLOCK_PATTERNS)


def looks_like_obvious_javascript_shell(html: str) -> bool:
    lowered_html = html.lower()
    if lowered_html.count("<script") < 3:
        return False
    return any(marker in lowered_html for marker in _OBVIOUS_JS_SHELL_MARKERS)


def looks_like_javascript_shell(html: str, markdown: str) -> bool:
    text_length = len(markdown.strip())
    if text_length >= 100:
        return False

    lowered_html = html.lower()
    script_count = lowered_html.count("<script")
    if script_count < 3:
        return False

    if looks_like_obvious_javascript_shell(html):
        return True

    large_script_blob = "__next" in lowered_html or "__nuxt" in lowered_html or "webpack" in lowered_html
    return text_length < 100 and script_count >= 3 and (large_script_blob or len(html) > 2000)


def raise_for_response(response: ResponseData) -> None:
    if response.status_code == 401:
        raise AuthenticationError("authentication required")
    if response.status_code == 403:
        raise BlockedError("request blocked")
    if looks_like_blocked(response):
        raise BlockedError("request blocked")


def raise_for_extraction(response: ResponseData, markdown: str) -> None:
    if looks_like_javascript_shell(response.text, markdown):
        raise JavaScriptRequiredError("page requires JavaScript rendering")
    if not markdown.strip():
        raise ExtractionError("no readable content found")


def raise_for_rendered_extraction(response: ResponseData, markdown: str) -> None:
    if looks_like_javascript_shell(response.text, markdown):
        raise ExtractionError("rendered page did not produce readable content")
    if not markdown.strip():
        raise ExtractionError("rendered page did not produce readable content")
