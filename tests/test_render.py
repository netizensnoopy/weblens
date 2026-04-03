from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from weblens.errors import JavaScriptRequiredError
from weblens.render import render_html, render_page


def _metrics(
    *,
    url: str = "https://example.com/page",
    ready_state: str = "complete",
    text_length: int = 180,
    scroll_y: int = 0,
    inner_height: int = 800,
    scroll_height: int = 1600,
):
    return {
        "url": url,
        "readyState": ready_state,
        "textLength": text_length,
        "scrollY": scroll_y,
        "innerHeight": inner_height,
        "scrollHeight": scroll_height,
    }


class _FakeTab:
    def __init__(self, *, metrics_sequence=None, html: str | None = None, visible_text: str = "Rendered\nReady") -> None:
        self.commands: list[object] = []
        self.navigated_to: list[str] = []
        self.sleeps: list[float] = []
        self.scroll_calls = 0
        self.metrics_sequence = metrics_sequence or [_metrics()]
        self.metrics_index = 0
        self.html = html or "<html><body><h1>Rendered</h1><p>Ready</p></body></html>"
        self.visible_text = visible_text

    async def send(self, command):
        self.commands.append(command)
        if command[0] == "evaluate":
            expression = command[1]
            if expression == "navigator.userAgent":
                return (
                    SimpleNamespace(
                        value="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) HeadlessChrome/147.0.0.0 Safari/537.36"
                    ),
                    None,
                )
            if "window.scrollTo" in expression:
                self.scroll_calls += 1
                if self.metrics_index < len(self.metrics_sequence) - 1:
                    self.metrics_index += 1
                return (SimpleNamespace(value=self.metrics_sequence[self.metrics_index]["scrollY"]), None)
            if "scrollY" in expression and "scrollHeight" in expression:
                return (
                    SimpleNamespace(
                        value=self.metrics_sequence[self.metrics_index]
                    ),
                    None,
                )
            return (SimpleNamespace(value=self.visible_text), None)
        return None

    async def get(self, url: str):
        self.navigated_to.append(url)
        return self

    async def sleep(self, seconds: float):
        self.sleeps.append(seconds)
        return None

    async def get_content(self):
        return self.html


class _FakeBrowser:
    def __init__(self, tab: _FakeTab) -> None:
        self.tab = tab
        self.urls: list[str] = []
        self.disconnected = False
        self.connection = SimpleNamespace(disconnect=self._disconnect)

    async def get(self, url: str):
        self.urls.append(url)
        return self.tab

    async def _disconnect(self):
        self.disconnected = True


class RenderTests(unittest.TestCase):
    def test_render_html_uses_nodriver_and_configures_network(self) -> None:
        tab = _FakeTab()
        browser = _FakeBrowser(tab)

        class FakeNetwork:
            class Headers(dict):
                pass

            @staticmethod
            def enable():
                return ("enable",)

            @staticmethod
            def set_extra_http_headers(headers):
                return ("headers", headers)

            @staticmethod
            def set_user_agent_override(user_agent, accept_language=None, platform=None, user_agent_metadata=None):
                return ("ua_override", user_agent, accept_language, platform, user_agent_metadata)

            @staticmethod
            def CookieParam(**kwargs):
                return kwargs

            @staticmethod
            def set_cookies(cookies):
                return ("cookies", cookies)

        class FakeRuntime:
            @staticmethod
            def evaluate(expression, **kwargs):
                return ("evaluate", expression, kwargs)

        fake_nodriver = SimpleNamespace(
            start=None,
            cdp=SimpleNamespace(network=FakeNetwork, runtime=FakeRuntime),
        )

        async def fake_start(**kwargs):
            self.assertTrue(kwargs["headless"])
            self.assertIn("--proxy-server=http://proxy.test:8080", kwargs["browser_args"])
            self.assertEqual(kwargs["browser_executable_path"], "/tmp/chrome")
            return browser

        fake_nodriver.start = fake_start

        with patch("weblens.render._load_nodriver", return_value=fake_nodriver):
            html = render_html(
                "https://example.com/page",
                cookies={"session": "abc"},
                headers={"X-Test": "1"},
                proxy="http://proxy.test:8080",
                browser_executable="/tmp/chrome",
                timeout=5.0,
                wait=0.25,
            )

        self.assertIn("Rendered", html)
        self.assertEqual(browser.urls, ["about:blank"])
        self.assertEqual(tab.navigated_to, ["https://example.com/page"])
        self.assertEqual(tab.sleeps, [])
        self.assertIn(("enable",), tab.commands)
        self.assertIn(
            (
                "ua_override",
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36",
                None,
                None,
                None,
            ),
            tab.commands,
        )
        self.assertIn(("headers", {"X-Test": "1"}), tab.commands)
        self.assertIn(
            ("cookies", [{"name": "session", "value": "abc", "url": "https://example.com/page"}]),
            tab.commands,
        )
        self.assertTrue(browser.disconnected)

    def test_render_page_returns_final_url_and_visible_text(self) -> None:
        class RichTab(_FakeTab):
            async def send(self, command):
                self.commands.append(command)
                if command[0] == "evaluate":
                    expression = command[1]
                    if "readyState" in expression:
                        return (
                            SimpleNamespace(
                                value={
                                    "url": "https://open.spotify.com/",
                                    "readyState": "complete",
                                    "textLength": 180,
                                }
                            ),
                            None,
                        )
                    return (SimpleNamespace(value="Spotify\nPlay millions of songs"), None)
                return None

        tab = RichTab()
        browser = _FakeBrowser(tab)

        class FakeNetwork:
            class Headers(dict):
                pass

            @staticmethod
            def enable():
                return ("enable",)

            @staticmethod
            def set_extra_http_headers(headers):
                return ("headers", headers)

            @staticmethod
            def set_user_agent_override(user_agent, accept_language=None, platform=None, user_agent_metadata=None):
                return ("ua_override", user_agent, accept_language, platform, user_agent_metadata)

            @staticmethod
            def CookieParam(**kwargs):
                return kwargs

            @staticmethod
            def set_cookies(cookies):
                return ("cookies", cookies)

        class FakeRuntime:
            @staticmethod
            def evaluate(expression, **kwargs):
                return ("evaluate", expression, kwargs)

        fake_nodriver = SimpleNamespace(
            start=None,
            cdp=SimpleNamespace(network=FakeNetwork, runtime=FakeRuntime),
        )

        async def fake_start(**kwargs):
            return browser

        fake_nodriver.start = fake_start

        with patch("weblens.render._load_nodriver", return_value=fake_nodriver):
            page = render_page(
                "https://www.spotify.com/",
                browser_executable="/tmp/chrome",
                timeout=5.0,
                wait=0.25,
            )

        self.assertEqual(page.url, "https://open.spotify.com/")
        self.assertIn("Rendered", page.html)
        self.assertIn("Spotify", page.visible_text)

    def test_render_scroll_zero_preserves_no_scroll_behavior(self) -> None:
        tab = _FakeTab()
        browser = _FakeBrowser(tab)

        class FakeNetwork:
            class Headers(dict):
                pass

            @staticmethod
            def enable():
                return ("enable",)

            @staticmethod
            def set_extra_http_headers(headers):
                return ("headers", headers)

            @staticmethod
            def set_user_agent_override(user_agent, accept_language=None, platform=None, user_agent_metadata=None):
                return ("ua_override", user_agent, accept_language, platform, user_agent_metadata)

            @staticmethod
            def CookieParam(**kwargs):
                return kwargs

            @staticmethod
            def set_cookies(cookies):
                return ("cookies", cookies)

        class FakeRuntime:
            @staticmethod
            def evaluate(expression, **kwargs):
                return ("evaluate", expression, kwargs)

        fake_nodriver = SimpleNamespace(start=None, cdp=SimpleNamespace(network=FakeNetwork, runtime=FakeRuntime))

        async def fake_start(**kwargs):
            return browser

        fake_nodriver.start = fake_start

        with patch("weblens.render._load_nodriver", return_value=fake_nodriver):
            page = render_page("https://example.com/page", timeout=5.0, wait=0.25, render_scroll=0)

        self.assertEqual(page.completed_scroll_steps, 0)
        self.assertEqual(page.scroll_stop_reason, "")
        self.assertEqual(tab.scroll_calls, 0)

    def test_render_scroll_performs_expected_iterations_and_stops_on_stable_page(self) -> None:
        tab = _FakeTab(
            metrics_sequence=[
                _metrics(text_length=180, scroll_y=0, scroll_height=1600),
                _metrics(text_length=260, scroll_y=800, scroll_height=2400),
                _metrics(text_length=320, scroll_y=1600, scroll_height=3200),
                _metrics(text_length=320, scroll_y=1600, scroll_height=3200),
            ]
        )
        browser = _FakeBrowser(tab)

        class FakeNetwork:
            class Headers(dict):
                pass

            @staticmethod
            def enable():
                return ("enable",)

            @staticmethod
            def set_extra_http_headers(headers):
                return ("headers", headers)

            @staticmethod
            def set_user_agent_override(user_agent, accept_language=None, platform=None, user_agent_metadata=None):
                return ("ua_override", user_agent, accept_language, platform, user_agent_metadata)

            @staticmethod
            def CookieParam(**kwargs):
                return kwargs

            @staticmethod
            def set_cookies(cookies):
                return ("cookies", cookies)

        class FakeRuntime:
            @staticmethod
            def evaluate(expression, **kwargs):
                return ("evaluate", expression, kwargs)

        fake_nodriver = SimpleNamespace(start=None, cdp=SimpleNamespace(network=FakeNetwork, runtime=FakeRuntime))

        async def fake_start(**kwargs):
            return browser

        fake_nodriver.start = fake_start

        with patch("weblens.render._load_nodriver", return_value=fake_nodriver):
            page = render_page("https://example.com/page", timeout=5.0, wait=0.25, render_scroll=5)

        self.assertEqual(page.completed_scroll_steps, 3)
        self.assertEqual(page.scroll_stop_reason, "stable_page")
        self.assertEqual(tab.scroll_calls, 3)
        self.assertGreaterEqual(len(tab.sleeps), 3)

    def test_render_scroll_to_bottom_uses_safety_cap_for_never_stable_pages(self) -> None:
        growth_sequence = [
            _metrics(text_length=180 + (i * 60), scroll_y=i * 800, scroll_height=(i + 3) * 800)
            for i in range(120)
        ]
        tab = _FakeTab(metrics_sequence=growth_sequence)
        browser = _FakeBrowser(tab)

        class FakeNetwork:
            class Headers(dict):
                pass

            @staticmethod
            def enable():
                return ("enable",)

            @staticmethod
            def set_extra_http_headers(headers):
                return ("headers", headers)

            @staticmethod
            def set_user_agent_override(user_agent, accept_language=None, platform=None, user_agent_metadata=None):
                return ("ua_override", user_agent, accept_language, platform, user_agent_metadata)

            @staticmethod
            def CookieParam(**kwargs):
                return kwargs

            @staticmethod
            def set_cookies(cookies):
                return ("cookies", cookies)

        class FakeRuntime:
            @staticmethod
            def evaluate(expression, **kwargs):
                return ("evaluate", expression, kwargs)

        fake_nodriver = SimpleNamespace(start=None, cdp=SimpleNamespace(network=FakeNetwork, runtime=FakeRuntime))

        async def fake_start(**kwargs):
            return browser

        fake_nodriver.start = fake_start

        with patch("weblens.render._load_nodriver", return_value=fake_nodriver):
            page = render_page("https://example.com/page", timeout=20.0, wait=0.25, render_scroll_to_bottom=True)

        self.assertEqual(page.completed_scroll_steps, 100)
        self.assertEqual(page.scroll_stop_reason, "safety_cap")

    def test_render_scroll_negative_value_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            render_page("https://example.com/page", timeout=5.0, render_scroll=-1)

    def test_render_html_does_not_forward_default_http_headers_into_browser(self) -> None:
        tab = _FakeTab()
        browser = _FakeBrowser(tab)

        class FakeNetwork:
            class Headers(dict):
                pass

            @staticmethod
            def enable():
                return ("enable",)

            @staticmethod
            def set_extra_http_headers(headers):
                return ("headers", headers)

            @staticmethod
            def set_user_agent_override(user_agent, accept_language=None, platform=None, user_agent_metadata=None):
                return ("ua_override", user_agent, accept_language, platform, user_agent_metadata)

            @staticmethod
            def CookieParam(**kwargs):
                return kwargs

            @staticmethod
            def set_cookies(cookies):
                return ("cookies", cookies)

        class FakeRuntime:
            @staticmethod
            def evaluate(expression, **kwargs):
                return ("evaluate", expression, kwargs)

        fake_nodriver = SimpleNamespace(
            start=None,
            cdp=SimpleNamespace(network=FakeNetwork, runtime=FakeRuntime),
        )

        async def fake_start(**kwargs):
            return browser

        fake_nodriver.start = fake_start

        with patch("weblens.render._load_nodriver", return_value=fake_nodriver):
            render_html(
                "https://example.com/page",
                headers={
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Accept-Language": "en-US,en;q=0.9",
                    "Cache-Control": "no-cache",
                    "Pragma": "no-cache",
                    "Upgrade-Insecure-Requests": "1",
                    "X-Test": "1",
                },
                timeout=5.0,
                wait=0.25,
            )

        self.assertIn(("headers", {"X-Test": "1"}), tab.commands)

    def test_render_html_maps_missing_browser_binary_to_typed_error(self) -> None:
        fake_nodriver = SimpleNamespace()

        async def fake_start(**kwargs):
            raise FileNotFoundError("missing chrome")

        fake_nodriver.start = fake_start

        with patch("weblens.render._load_nodriver", return_value=fake_nodriver):
            with self.assertRaises(JavaScriptRequiredError) as exc:
                render_html("https://example.com/page", timeout=5.0)

        self.assertIn("Chromium-based browser binary", str(exc.exception))
