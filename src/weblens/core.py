from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
from typing import Mapping, Sequence

from .cache import PageCache
from .classify import raise_for_extraction, raise_for_rendered_extraction, raise_for_response
from .errors import ExtractionError, NetworkError, WeblensError
from .extract import extract_markdown, extract_rendered_markdown
from .http import RequestOptions, ResponseData, fetch_response, normalize_request_options
from .render import DEFAULT_RENDER_WAIT, RenderDebugInfo, render_page


def _options_for_url(options: RequestOptions, url: str, cache: PageCache | None) -> RequestOptions:
    if cache is None:
        return options

    conditional_headers = cache.conditional_headers(url)
    if not conditional_headers:
        return options

    merged_headers = dict(options.headers)
    merged_headers.update(conditional_headers)
    return replace(options, headers=merged_headers)


def _normalize_render_settings(
    *,
    render_wait: float = DEFAULT_RENDER_WAIT,
    render_timeout: float | None = None,
    render_scroll: int = 0,
    request_timeout: float,
) -> tuple[float, float, int]:
    normalized_wait = float(render_wait)
    normalized_scroll = int(render_scroll)
    if normalized_wait < 0:
        raise ValueError("render_wait cannot be negative")
    if normalized_scroll < 0:
        raise ValueError("render_scroll cannot be negative")

    if render_timeout is None:
        normalized_timeout = request_timeout
    else:
        normalized_timeout = float(render_timeout)
        if normalized_timeout <= 0:
            raise ValueError("render_timeout must be greater than zero")

    return normalized_wait, normalized_timeout, normalized_scroll


def _fetch_rendered_markdown(
    url: str,
    *,
    options: RequestOptions,
    render_wait: float,
    render_timeout: float,
    render_scroll: int,
    render_scroll_to_bottom: bool,
    browser_executable: str | None = None,
    render_debug: RenderDebugInfo | None = None,
) -> str:
    page = render_page(
        url,
        cookies=options.cookies,
        headers=options.headers,
        proxy=options.proxy,
        browser_executable=browser_executable,
        timeout=render_timeout,
        wait=render_wait,
        render_scroll=render_scroll,
        render_scroll_to_bottom=render_scroll_to_bottom,
    )
    if render_debug is not None:
        render_debug.record(page, requested_url=url)
    rendered_response = ResponseData(
        url=page.url,
        status_code=200,
        headers={"content-type": "text/html"},
        text=page.html,
    )
    rendered_markdown = extract_rendered_markdown(page.html, visible_text=page.visible_text)
    raise_for_rendered_extraction(rendered_response, rendered_markdown)
    return rendered_markdown


def _fetch_one(
    url: str,
    *,
    options: RequestOptions,
    cache: PageCache | None = None,
    render_js: bool = False,
    render_wait: float = DEFAULT_RENDER_WAIT,
    render_timeout: float | None = None,
    render_scroll: int = 0,
    render_scroll_to_bottom: bool = False,
    browser_executable: str | None = None,
    render_debug: RenderDebugInfo | None = None,
) -> str:
    normalized_render_wait, normalized_render_timeout, normalized_render_scroll = _normalize_render_settings(
        render_wait=render_wait,
        render_timeout=render_timeout,
        render_scroll=render_scroll,
        request_timeout=options.timeout,
    )
    request_options = _options_for_url(options, url, cache)

    if render_js:
        markdown = _fetch_rendered_markdown(
            url,
            options=request_options,
            render_wait=normalized_render_wait,
            render_timeout=normalized_render_timeout,
            render_scroll=normalized_render_scroll,
            render_scroll_to_bottom=render_scroll_to_bottom,
            browser_executable=browser_executable,
            render_debug=render_debug,
        )
        if cache is not None:
            cache.store(url, {}, markdown)
        return markdown

    try:
        response = fetch_response(url, request_options)
    except Exception as exc:  # pragma: no cover - dependency-specific exception types vary
        raise NetworkError(str(exc) or "request failed") from exc

    if response.status_code == 304:
        if cache is not None:
            cached_markdown = cache.get_markdown(url)
            if cached_markdown is not None:
                return cached_markdown
        raise ExtractionError("conditional request returned 304 without cached content")

    raise_for_response(response)
    markdown = extract_markdown(response.text)
    raise_for_extraction(response, markdown)
    if cache is not None and 200 <= response.status_code < 300:
        cache.store(url, response.headers, markdown)
    return markdown


def fetch(
    url: str,
    *,
    cookies: Mapping[str, str] | None = None,
    headers: Mapping[str, str] | None = None,
    proxy: str | None = None,
    timeout: float = 20.0,
    cache: PageCache | None = None,
    render_js: bool = False,
    render_wait: float = DEFAULT_RENDER_WAIT,
    render_timeout: float | None = None,
    render_scroll: int = 0,
    render_scroll_to_bottom: bool = False,
    browser_executable: str | None = None,
    render_debug: RenderDebugInfo | None = None,
) -> str:
    options = normalize_request_options(
        cookies=cookies,
        headers=headers,
        proxy=proxy,
        timeout=timeout,
    )
    return _fetch_one(
        url,
        options=options,
        cache=cache,
        render_js=render_js,
        render_wait=render_wait,
        render_timeout=render_timeout,
        render_scroll=render_scroll,
        render_scroll_to_bottom=render_scroll_to_bottom,
        browser_executable=browser_executable,
        render_debug=render_debug,
    )


def fetch_many(
    urls: Sequence[str],
    *,
    cookies: Mapping[str, str] | None = None,
    headers: Mapping[str, str] | None = None,
    proxy: str | None = None,
    timeout: float = 20.0,
    concurrency: int = 8,
    return_exceptions: bool = False,
    cache: PageCache | None = None,
    render_js: bool = False,
    render_wait: float = DEFAULT_RENDER_WAIT,
    render_timeout: float | None = None,
    render_scroll: int = 0,
    render_scroll_to_bottom: bool = False,
    browser_executable: str | None = None,
    render_debug: RenderDebugInfo | None = None,
) -> list[str] | list[str | WeblensError]:
    normalized_concurrency = int(concurrency)
    if normalized_concurrency <= 0:
        raise ValueError("concurrency must be greater than zero")

    url_list = [str(url) for url in urls]
    if not url_list:
        return []

    options = normalize_request_options(
        cookies=cookies,
        headers=headers,
        proxy=proxy,
        timeout=timeout,
    )

    if normalized_concurrency == 1 or len(url_list) == 1:
        results: list[str | WeblensError] = []
        for url in url_list:
            try:
                results.append(
                    _fetch_one(
                        url,
                        options=options,
                        cache=cache,
                        render_js=render_js,
                        render_wait=render_wait,
                        render_timeout=render_timeout,
                        render_scroll=render_scroll,
                        render_scroll_to_bottom=render_scroll_to_bottom,
                        browser_executable=browser_executable,
                        render_debug=render_debug,
                    )
                )
            except WeblensError as exc:
                if not return_exceptions:
                    raise
                results.append(exc)

        return results

    results: list[str | WeblensError | None] = [None] * len(url_list)
    with ThreadPoolExecutor(max_workers=min(normalized_concurrency, len(url_list))) as executor:
        futures = {
            executor.submit(
                _fetch_one,
                url,
                options=options,
                cache=cache,
                render_js=render_js,
                render_wait=render_wait,
                render_timeout=render_timeout,
                render_scroll=render_scroll,
                render_scroll_to_bottom=render_scroll_to_bottom,
                browser_executable=browser_executable,
                render_debug=render_debug,
            ): index
            for index, url in enumerate(url_list)
        }
        for future in as_completed(futures):
            index = futures[future]
            try:
                results[index] = future.result()
            except WeblensError as exc:
                results[index] = exc

    if not return_exceptions:
        first_error = next((item for item in results if isinstance(item, WeblensError)), None)
        if first_error is not None:
            raise first_error

    return [item for item in results if item is not None]
