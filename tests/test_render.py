from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from weblens.errors import JavaScriptRequiredError
from weblens.render import render_html, render_page


class _FakeTab:
    def __init__(self) -> None:
        self.commands: list[object] = []
        self.navigated_to: list[str] = []
        self.sleeps: list[float] = []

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
            if "readyState" in expression:
                return (
                    SimpleNamespace(
                        value={
                            "url": "https://example.com/page",
                            "readyState": "complete",
                            "textLength": 180,
                        }
                    ),
                    None,
                )
            return (SimpleNamespace(value="Rendered\nReady"), None)
        return None

    async def get(self, url: str):
        self.navigated_to.append(url)
        return self

    async def sleep(self, seconds: float):
        self.sleeps.append(seconds)
        return None

    async def get_content(self):
        return "<html><body><h1>Rendered</h1><p>Ready</p></body></html>"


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
