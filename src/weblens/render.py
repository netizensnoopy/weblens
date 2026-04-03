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
_READY_STATE_JS = """
(() => ({
  url: window.location.href,
  readyState: document.readyState,
  textLength: (document.body && document.body.innerText ? document.body.innerText.trim().length : 0)
}))()
""".strip()
_VISIBLE_TEXT_JS = """
(() => (document.body && document.body.innerText ? document.body.innerText : ""))()
""".strip()
T = TypeVar("T")


@dataclass(frozen=True)
class RenderedPage:
    url: str
    html: str
    visible_text: str
    ready_state: str = ""


@dataclass
class RenderDebugInfo:
    requested_url: str = ""
    final_url: str = ""
    ready_state: str = ""
    visible_text_length: int = 0
    html_length: int = 0
    visible_text_preview: str = ""
    rendered_html: str = ""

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


@lru_cache(maxsize=1)
def _load_nodriver():
    try:
        import nodriver
    except ImportError as exc:
        raise JavaScriptRequiredError(
            "JavaScript rendering is unavailable; install weblens[render]"
        ) from exc

    return nodriver


def _validate_render_options(*, timeout: float, wait: float) -> tuple[float, float]:
    normalized_timeout = float(timeout)
    normalized_wait = float(wait)
    if normalized_timeout <= 0:
        raise ValueError("render timeout must be greater than zero")
    if normalized_wait < 0:
        raise ValueError("render wait cannot be negative")
    return normalized_timeout, normalized_wait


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
        state = await _evaluate_value(tab, nodriver, _READY_STATE_JS)
        return state if isinstance(state, dict) else {}

    deadline = asyncio.get_running_loop().time() + wait
    last_state: dict[str, object] = {}
    while True:
        state = await _evaluate_value(tab, nodriver, _READY_STATE_JS)
        if isinstance(state, dict):
            last_state = state
            ready = state.get("readyState") == "complete"
            text_length = int(state.get("textLength") or 0)
            if ready and text_length >= 120:
                return last_state

        if asyncio.get_running_loop().time() >= deadline:
            return last_state
        await tab.sleep(0.25)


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
) -> RenderedPage:
    nodriver = _load_nodriver()
    headless = True
    browser_args: list[str] = []
    if proxy:
        browser_args.append(f"--proxy-server={proxy}")

    browser = None
    try:
        start_kwargs = {
            "headless": headless,
            "browser_args": browser_args,
        }
        if browser_executable:
            start_kwargs["browser_executable_path"] = browser_executable
        browser = await nodriver.start(**start_kwargs)
        tab = await asyncio.wait_for(browser.get("about:blank"), timeout=timeout)
        await asyncio.wait_for(
            _configure_tab_network(
                tab,
                nodriver,
                url=url,
                headers=headers or {},
                cookies=cookies or {},
                headless=headless,
            ),
            timeout=timeout,
        )

        navigate = getattr(tab, "get", None)
        if callable(navigate):
            tab = await asyncio.wait_for(navigate(url), timeout=timeout)
        else:
            tab = await asyncio.wait_for(browser.get(url), timeout=timeout)

        state = await asyncio.wait_for(
            _wait_for_render_settle(tab, nodriver, wait=wait),
            timeout=max(timeout, wait + 1.0),
        )

        html = await asyncio.wait_for(tab.get_content(), timeout=timeout)
        visible_text = await asyncio.wait_for(
            _evaluate_value(tab, nodriver, _VISIBLE_TEXT_JS),
            timeout=timeout,
        )
        final_url = str(state.get("url") or url)
        return RenderedPage(
            url=final_url,
            html=str(html or ""),
            visible_text=str(visible_text or ""),
            ready_state=str(state.get("readyState") or ""),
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
) -> T:
    normalized_timeout, normalized_wait = _validate_render_options(timeout=timeout, wait=wait)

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
) -> str:
    return render_page(
        url,
        cookies=cookies,
        headers=headers,
        proxy=proxy,
        browser_executable=browser_executable,
        timeout=timeout,
        wait=wait,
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
