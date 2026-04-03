from __future__ import annotations

import asyncio
from dataclasses import dataclass
from functools import lru_cache
import shutil
from threading import Thread
from typing import Awaitable, Callable, Mapping, TypeVar

from .errors import JavaScriptRequiredError
from .http import DEFAULT_HEADERS


DEFAULT_RENDER_WAIT = 0.75
DEFAULT_RENDER_SCROLL_PAUSE = 0.35
_MIN_SCROLL_TEXT_GROWTH = 40
_MAX_RENDER_SCROLL_STEPS = 100
_MIN_TIMEOUT_BUDGET = 0.25
_PAGE_METRICS_JS = """
(() => ({
  url: window.location.href,
  readyState: document.readyState,
  textLength: (document.body && document.body.innerText ? document.body.innerText.trim().length : 0),
  scrollY: (typeof window.scrollY === "number" ? window.scrollY : (window.pageYOffset || 0)),
  innerHeight: (window.innerHeight || 0),
  scrollHeight: Math.max(
    document.body ? document.body.scrollHeight : 0,
    document.documentElement ? document.documentElement.scrollHeight : 0,
    document.body ? document.body.offsetHeight : 0,
    document.documentElement ? document.documentElement.offsetHeight : 0,
    document.body ? document.body.clientHeight : 0,
    document.documentElement ? document.documentElement.clientHeight : 0
  )
}))()
""".strip()
_VISIBLE_TEXT_JS = """
(() => (document.body && document.body.innerText ? document.body.innerText : ""))()
""".strip()
_SCROLL_ONE_VIEWPORT_JS = """
(() => {
  const currentY = (typeof window.scrollY === "number" ? window.scrollY : (window.pageYOffset || 0));
  const innerHeight = (window.innerHeight || 0);
  const scrollHeight = Math.max(
    document.body ? document.body.scrollHeight : 0,
    document.documentElement ? document.documentElement.scrollHeight : 0,
    document.body ? document.body.offsetHeight : 0,
    document.documentElement ? document.documentElement.offsetHeight : 0,
    document.body ? document.body.clientHeight : 0,
    document.documentElement ? document.documentElement.clientHeight : 0
  );
  const maxY = Math.max(scrollHeight - innerHeight, 0);
  const targetY = Math.min(currentY + Math.max(innerHeight, 1), maxY);
  window.scrollTo(0, targetY);
  return targetY;
})()
""".strip()
T = TypeVar("T")


@dataclass(frozen=True)
class RenderedPage:
    url: str
    html: str
    visible_text: str
    ready_state: str = ""
    requested_scroll_steps: int = 0
    scroll_to_bottom: bool = False
    completed_scroll_steps: int = 0
    scroll_stop_reason: str = ""


@dataclass(frozen=True)
class PageMetrics:
    url: str = ""
    ready_state: str = ""
    text_length: int = 0
    scroll_y: int = 0
    inner_height: int = 0
    scroll_height: int = 0


@dataclass
class RenderDebugInfo:
    requested_url: str = ""
    final_url: str = ""
    ready_state: str = ""
    visible_text_length: int = 0
    html_length: int = 0
    visible_text_preview: str = ""
    rendered_html: str = ""
    requested_scroll_steps: int = 0
    scroll_to_bottom: bool = False
    completed_scroll_steps: int = 0
    scroll_stop_reason: str = ""

    def record(self, page: RenderedPage, *, requested_url: str) -> None:
        preview = page.visible_text.strip().replace("\r\n", "\n")
        if len(preview) > 500:
            preview = preview[:500].rstrip() + "..."
        self.requested_url = requested_url
        self.final_url = page.url
        self.ready_state = page.ready_state
        self.visible_text_length = len(page.visible_text.strip())
        self.html_length = len(page.html)
        self.visible_text_preview = preview
        self.rendered_html = page.html
        self.requested_scroll_steps = page.requested_scroll_steps
        self.scroll_to_bottom = page.scroll_to_bottom
        self.completed_scroll_steps = page.completed_scroll_steps
        self.scroll_stop_reason = page.scroll_stop_reason


@lru_cache(maxsize=1)
def _load_nodriver():
    try:
        import nodriver
    except ImportError as exc:
        raise JavaScriptRequiredError(
            "JavaScript rendering is unavailable; install weblens[render]"
        ) from exc

    return nodriver


def _validate_render_options(*, timeout: float, wait: float, scroll: int) -> tuple[float, float, int]:
    normalized_timeout = float(timeout)
    normalized_wait = float(wait)
    normalized_scroll = int(scroll)
    if normalized_timeout <= 0:
        raise ValueError("render timeout must be greater than zero")
    if normalized_wait < 0:
        raise ValueError("render wait cannot be negative")
    if normalized_scroll < 0:
        raise ValueError("render scroll cannot be negative")
    return normalized_timeout, normalized_wait, normalized_scroll


async def _evaluate_value(tab, nodriver, expression: str):
    runtime = nodriver.cdp.runtime
    result, exception = await tab.send(
        runtime.evaluate(
            expression=expression,
            return_by_value=True,
            await_promise=True,
        )
    )
    if exception is not None:
        return None
    return result.value


def _page_metrics(value: object) -> PageMetrics:
    if not isinstance(value, dict):
        return PageMetrics()

    return PageMetrics(
        url=str(value.get("url") or ""),
        ready_state=str(value.get("readyState") or ""),
        text_length=max(0, int(value.get("textLength") or 0)),
        scroll_y=max(0, int(value.get("scrollY") or 0)),
        inner_height=max(0, int(value.get("innerHeight") or 0)),
        scroll_height=max(0, int(value.get("scrollHeight") or 0)),
    )


async def _get_page_metrics(tab, nodriver) -> PageMetrics:
    return _page_metrics(await _evaluate_value(tab, nodriver, _PAGE_METRICS_JS))


def _browser_extra_headers(headers: Mapping[str, str]) -> dict[str, str]:
    extra_headers: dict[str, str] = {}
    for key, value in headers.items():
        default_value = DEFAULT_HEADERS.get(key)
        if default_value is not None and default_value == value:
            continue
        extra_headers[str(key)] = str(value)
    return extra_headers


async def _prepare_browser_identity(tab, nodriver, *, headers: Mapping[str, str], headless: bool) -> None:
    if not headless:
        return

    user_agent = await _evaluate_value(tab, nodriver, "navigator.userAgent")
    if not isinstance(user_agent, str) or "HeadlessChrome" not in user_agent:
        return

    normalized_user_agent = user_agent.replace("HeadlessChrome", "Chrome")
    accept_language = headers.get("Accept-Language")
    await tab.send(
        nodriver.cdp.network.set_user_agent_override(
            user_agent=normalized_user_agent,
            accept_language=accept_language,
        )
    )


async def _wait_for_render_settle(tab, nodriver, *, wait: float) -> dict[str, object]:
    if wait <= 0:
        return await _get_page_metrics(tab, nodriver)

    deadline = asyncio.get_running_loop().time() + wait
    last_state = PageMetrics()
    while True:
        state = await _get_page_metrics(tab, nodriver)
        if state.ready_state:
            last_state = state
            if state.ready_state == "complete" and state.text_length >= 120:
                return last_state

        if asyncio.get_running_loop().time() >= deadline:
            return last_state
        await tab.sleep(0.25)


def _remaining_timeout(deadline: float) -> float:
    remaining = deadline - asyncio.get_running_loop().time()
    if remaining <= 0:
        raise TimeoutError("render timeout exceeded")
    return remaining


def _scroll_iteration_is_stable(before: PageMetrics, after: PageMetrics) -> bool:
    moved_down = after.scroll_y > before.scroll_y + 1
    grew_taller = after.scroll_height > before.scroll_height + 1
    grew_text = after.text_length >= before.text_length + _MIN_SCROLL_TEXT_GROWTH
    return not moved_down and not grew_taller and not grew_text


async def _scroll_once(tab, nodriver) -> None:
    await _evaluate_value(tab, nodriver, _SCROLL_ONE_VIEWPORT_JS)


async def _run_scroll_loop(
    tab,
    nodriver,
    *,
    deadline: float,
    render_scroll: int,
    render_scroll_to_bottom: bool,
) -> tuple[int, str]:
    if render_scroll <= 0 and not render_scroll_to_bottom:
        return 0, ""

    max_steps = _MAX_RENDER_SCROLL_STEPS if render_scroll_to_bottom else min(render_scroll, _MAX_RENDER_SCROLL_STEPS)
    stop_reason = "safety_cap" if render_scroll_to_bottom else "max_steps"
    completed_steps = 0

    while completed_steps < max_steps:
        if _remaining_timeout(deadline) <= _MIN_TIMEOUT_BUDGET:
            stop_reason = "timeout_budget"
            break

        before = await _get_page_metrics(tab, nodriver)
        await _scroll_once(tab, nodriver)
        completed_steps += 1

        if _remaining_timeout(deadline) <= _MIN_TIMEOUT_BUDGET:
            stop_reason = "timeout_budget"
            break

        await tab.sleep(min(DEFAULT_RENDER_SCROLL_PAUSE, max(_remaining_timeout(deadline) - 0.05, 0.05)))
        after = await _get_page_metrics(tab, nodriver)
        if _scroll_iteration_is_stable(before, after):
            stop_reason = "stable_page"
            break

    return completed_steps, stop_reason


async def _configure_tab_network(
    tab,
    nodriver,
    *,
    url: str,
    headers: Mapping[str, str],
    cookies: Mapping[str, str],
    headless: bool,
) -> None:
    if not headers and not cookies:
        return

    network = nodriver.cdp.network
    await tab.send(network.enable())
    await _prepare_browser_identity(tab, nodriver, headers=headers, headless=headless)

    extra_headers = _browser_extra_headers(headers)
    if extra_headers:
        await tab.send(
            network.set_extra_http_headers(
                network.Headers(extra_headers)
            )
        )
    if cookies:
        cookie_params = [
            network.CookieParam(name=str(name), value=str(value), url=url)
            for name, value in cookies.items()
        ]
        await tab.send(network.set_cookies(cookie_params))


async def _render_page_async(
    url: str,
    *,
    cookies: Mapping[str, str] | None = None,
    headers: Mapping[str, str] | None = None,
    proxy: str | None = None,
    browser_executable: str | None = None,
    timeout: float,
    wait: float,
    render_scroll: int,
    render_scroll_to_bottom: bool,
) -> RenderedPage:
    nodriver = _load_nodriver()
    headless = True
    browser_args: list[str] = []
    if proxy:
        browser_args.append(f"--proxy-server={proxy}")

    browser = None
    try:
        deadline = asyncio.get_running_loop().time() + timeout
        start_kwargs = {
            "headless": headless,
            "browser_args": browser_args,
        }
        if browser_executable:
            start_kwargs["browser_executable_path"] = browser_executable
        browser = await nodriver.start(**start_kwargs)
        tab = await asyncio.wait_for(browser.get("about:blank"), timeout=_remaining_timeout(deadline))
        await asyncio.wait_for(
            _configure_tab_network(
                tab,
                nodriver,
                url=url,
                headers=headers or {},
                cookies=cookies or {},
                headless=headless,
            ),
            timeout=_remaining_timeout(deadline),
        )

        navigate = getattr(tab, "get", None)
        if callable(navigate):
            tab = await asyncio.wait_for(navigate(url), timeout=_remaining_timeout(deadline))
        else:
            tab = await asyncio.wait_for(browser.get(url), timeout=_remaining_timeout(deadline))

        state = await asyncio.wait_for(
            _wait_for_render_settle(tab, nodriver, wait=wait),
            timeout=_remaining_timeout(deadline),
        )
        completed_scroll_steps = 0
        scroll_stop_reason = ""
        if render_scroll > 0 or render_scroll_to_bottom:
            completed_scroll_steps, scroll_stop_reason = await asyncio.wait_for(
                _run_scroll_loop(
                    tab,
                    nodriver,
                    deadline=deadline,
                    render_scroll=render_scroll,
                    render_scroll_to_bottom=render_scroll_to_bottom,
                ),
                timeout=_remaining_timeout(deadline),
            )
            state = await asyncio.wait_for(
                _wait_for_render_settle(tab, nodriver, wait=min(wait, 1.0)),
                timeout=_remaining_timeout(deadline),
            )

        html = await asyncio.wait_for(tab.get_content(), timeout=_remaining_timeout(deadline))
        visible_text = await asyncio.wait_for(
            _evaluate_value(tab, nodriver, _VISIBLE_TEXT_JS),
            timeout=_remaining_timeout(deadline),
        )
        final_url = state.url or url
        return RenderedPage(
            url=final_url,
            html=str(html or ""),
            visible_text=str(visible_text or ""),
            ready_state=state.ready_state,
            requested_scroll_steps=render_scroll,
            scroll_to_bottom=render_scroll_to_bottom,
            completed_scroll_steps=completed_scroll_steps,
            scroll_stop_reason=scroll_stop_reason,
        )
    except JavaScriptRequiredError:
        raise
    except FileNotFoundError as exc:
        raise JavaScriptRequiredError(
            "JavaScript rendering requires a local Chromium-based browser binary"
        ) from exc
    except Exception as exc:  # pragma: no cover - depends on optional runtime/browser setup
        raise JavaScriptRequiredError(f"JavaScript rendering failed: {exc}") from exc
    finally:
        try:
            if browser is not None:
                connection = getattr(browser, "connection", None)
                if connection is not None:
                    try:
                        await asyncio.wait_for(connection.disconnect(), timeout=2.0)
                    except Exception:
                        pass

                process = getattr(browser, "_process", None)
                if process is not None and getattr(process, "returncode", None) is None:
                    try:
                        process.terminate()
                    except Exception:
                        try:
                            process.kill()
                        except Exception:
                            pass

                config = getattr(browser, "config", None)
                user_data_dir = getattr(config, "user_data_dir", None)
                uses_custom_data_dir = bool(getattr(config, "uses_custom_data_dir", False))
                if user_data_dir and not uses_custom_data_dir:
                    shutil.rmtree(user_data_dir, ignore_errors=True)
        except Exception:  # pragma: no cover - best effort cleanup
            pass


def _run_render_operation(
    operation: Callable[..., Awaitable[T]],
    url: str,
    *,
    cookies: Mapping[str, str] | None = None,
    headers: Mapping[str, str] | None = None,
    proxy: str | None = None,
    browser_executable: str | None = None,
    timeout: float,
    wait: float = DEFAULT_RENDER_WAIT,
    render_scroll: int = 0,
    render_scroll_to_bottom: bool = False,
) -> T:
    normalized_timeout, normalized_wait, normalized_scroll = _validate_render_options(
        timeout=timeout,
        wait=wait,
        scroll=render_scroll,
    )

    try:
        running_loop = asyncio.get_running_loop()
    except RuntimeError:
        running_loop = None

    if running_loop is not None and running_loop.is_running():
        result: dict[str, str] = {}
        error: dict[str, BaseException] = {}

        def _worker() -> None:
            try:
                result["value"] = _run_render_loop(
                    operation,
                    url,
                    cookies=cookies,
                    headers=headers,
                    proxy=proxy,
                    browser_executable=browser_executable,
                    timeout=normalized_timeout,
                    wait=normalized_wait,
                    render_scroll=normalized_scroll,
                    render_scroll_to_bottom=render_scroll_to_bottom,
                )
            except BaseException as exc:  # pragma: no cover - simple thread bridge
                error["exc"] = exc

        thread = Thread(target=_worker, daemon=True)
        thread.start()
        thread.join()
        if "exc" in error:
            raise error["exc"]
        return result["value"]

    return _run_render_loop(
        operation,
        url,
        cookies=cookies,
        headers=headers,
        proxy=proxy,
        browser_executable=browser_executable,
        timeout=normalized_timeout,
        wait=normalized_wait,
        render_scroll=normalized_scroll,
        render_scroll_to_bottom=render_scroll_to_bottom,
    )


def render_page(
    url: str,
    *,
    cookies: Mapping[str, str] | None = None,
    headers: Mapping[str, str] | None = None,
    proxy: str | None = None,
    browser_executable: str | None = None,
    timeout: float,
    wait: float = DEFAULT_RENDER_WAIT,
    render_scroll: int = 0,
    render_scroll_to_bottom: bool = False,
) -> RenderedPage:
    return _run_render_operation(
        _render_page_async,
        url,
        cookies=cookies,
        headers=headers,
        proxy=proxy,
        browser_executable=browser_executable,
        timeout=timeout,
        wait=wait,
        render_scroll=render_scroll,
        render_scroll_to_bottom=render_scroll_to_bottom,
    )


def render_html(
    url: str,
    *,
    cookies: Mapping[str, str] | None = None,
    headers: Mapping[str, str] | None = None,
    proxy: str | None = None,
    browser_executable: str | None = None,
    timeout: float,
    wait: float = DEFAULT_RENDER_WAIT,
    render_scroll: int = 0,
    render_scroll_to_bottom: bool = False,
) -> str:
    return render_page(
        url,
        cookies=cookies,
        headers=headers,
        proxy=proxy,
        browser_executable=browser_executable,
        timeout=timeout,
        wait=wait,
        render_scroll=render_scroll,
        render_scroll_to_bottom=render_scroll_to_bottom,
    ).html


def _run_render_loop(
    operation: Callable[..., Awaitable[T]],
    url: str,
    *,
    cookies: Mapping[str, str] | None = None,
    headers: Mapping[str, str] | None = None,
    proxy: str | None = None,
    browser_executable: str | None = None,
    timeout: float,
    wait: float,
    render_scroll: int,
    render_scroll_to_bottom: bool,
) -> T:
    loop = asyncio.new_event_loop()
    try:
        asyncio.set_event_loop(loop)
        return loop.run_until_complete(
            operation(
                url,
                cookies=cookies,
                headers=headers,
                proxy=proxy,
                browser_executable=browser_executable,
                timeout=timeout,
                wait=wait,
                render_scroll=render_scroll,
                render_scroll_to_bottom=render_scroll_to_bottom,
            )
        )
    finally:
        pending = [task for task in asyncio.all_tasks(loop) if not task.done()]
        for task in pending:
            task.cancel()
        if pending:
            loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        asyncio.set_event_loop(None)
        loop.close()
