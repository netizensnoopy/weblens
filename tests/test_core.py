from pathlib import Path
import sys
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from weblens.cache import PageCache
from weblens.core import fetch
from weblens.errors import (
    AuthenticationError,
    BlockedError,
    ExtractionError,
    JavaScriptRequiredError,
    NetworkError,
)
from weblens.http import ResponseData
from weblens import core as core_module


def make_response(*, status_code: int = 200, text: str = "<html></html>", url: str = "https://example.com") -> ResponseData:
    return ResponseData(
        url=url,
        status_code=status_code,
        headers={"content-type": "text/html"},
        text=text,
    )


class FetchTests(unittest.TestCase):
    def test_returns_markdown_on_success(self) -> None:
        response = make_response(text="<html><body>ok</body></html>")
        with patch("weblens.core.fetch_response", return_value=response), patch(
            "weblens.core.extract_markdown", return_value="# Title\n\nBody"
        ):
            markdown = fetch("https://example.com", cookies={"session": "abc"})

        self.assertEqual(markdown, "# Title\n\nBody")

    def test_maps_request_failures_to_network_error(self) -> None:
        with patch("weblens.core.fetch_response", side_effect=RuntimeError("boom")):
            with self.assertRaises(NetworkError):
                fetch("https://example.com")

    def test_raises_for_403_blocks(self) -> None:
        response = make_response(status_code=403, text="<html>Forbidden</html>")
        with patch("weblens.core.fetch_response", return_value=response):
            with self.assertRaises(BlockedError):
                fetch("https://example.com")

    def test_raises_for_401_authentication(self) -> None:
        response = make_response(status_code=401, text="<html><body><h1>Sign in</h1></body></html>")
        with patch("weblens.core.fetch_response", return_value=response):
            with self.assertRaises(AuthenticationError):
                fetch("https://example.com")

    def test_raises_for_javascript_shell(self) -> None:
        html = """
        <html><head>
        <script>window.__NEXT_DATA__={}</script>
        <script src="a.js"></script>
        <script src="b.js"></script>
        <script src="c.js"></script>
        </head><body><div id="__next"></div></body></html>
        """
        response = make_response(text=html)
        with patch("weblens.core.fetch_response", return_value=response), patch(
            "weblens.core.extract_markdown", return_value=""
        ):
            with self.assertRaises(JavaScriptRequiredError):
                fetch("https://example.com")

    def test_raises_for_empty_extraction(self) -> None:
        response = make_response(text="<html><body></body></html>")
        with patch("weblens.core.fetch_response", return_value=response), patch(
            "weblens.core.extract_markdown", return_value=""
        ):
            with self.assertRaises(ExtractionError):
                fetch("https://example.com")

    def test_render_js_retries_with_rendered_html(self) -> None:
        with patch("weblens.core.fetch_response") as mocked_fetch_response, patch(
            "weblens.core.extract_rendered_markdown",
            return_value="# Rendered\n\nReady",
        ), patch(
            "weblens.core.render_page",
            return_value=SimpleNamespace(
                url="https://example.com/final",
                html="<html><body><h1>Rendered</h1><p>Ready</p></body></html>",
                visible_text="Rendered\nReady",
            ),
        ) as mocked_render:
            markdown = fetch(
                "https://example.com/start",
                cookies={"session": "abc"},
                headers={"X-Test": "1"},
                proxy="http://proxy.test:8080",
                timeout=9.0,
                render_js=True,
                render_wait=1.25,
                render_timeout=12.0,
                render_scroll=3,
                render_scroll_to_bottom=True,
                browser_executable="/tmp/chrome",
            )

        self.assertEqual(markdown, "# Rendered\n\nReady")
        mocked_fetch_response.assert_not_called()
        mocked_render.assert_called_once_with(
            "https://example.com/start",
            cookies={"session": "abc"},
            headers={"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8", "Accept-Language": "en-US,en;q=0.9", "Cache-Control": "no-cache", "Pragma": "no-cache", "Upgrade-Insecure-Requests": "1", "X-Test": "1"},
            proxy="http://proxy.test:8080",
            browser_executable="/tmp/chrome",
            timeout=12.0,
            wait=1.25,
            render_scroll=3,
            render_scroll_to_bottom=True,
        )

    def test_render_js_bypasses_blocked_http_path(self) -> None:
        with patch("weblens.core.fetch_response", side_effect=BlockedError("request blocked")) as mocked_fetch_response, patch(
            "weblens.core.render_page",
            return_value=SimpleNamespace(
                url="https://youtube.com/",
                html="<html><body><h1>Watch</h1><p>Rendered page</p></body></html>",
                visible_text="Watch\nRendered page",
            ),
        ), patch("weblens.core.extract_rendered_markdown", return_value="# Watch\n\nRendered page"):
            markdown = fetch("https://youtube.com/", render_js=True)

        self.assertEqual(markdown, "# Watch\n\nRendered page")
        mocked_fetch_response.assert_not_called()

    def test_rendered_shell_raises_extraction_error_not_js_required(self) -> None:
        rendered_html = """
        <html><head>
        <script>window.__NEXT_DATA__={}</script>
        <script src="a.js"></script>
        <script src="b.js"></script>
        <script src="c.js"></script>
        </head><body><div id="__next"></div></body></html>
        """
        with patch(
            "weblens.core.render_page",
            return_value=SimpleNamespace(
                url="https://spotify.com/",
                html=rendered_html,
                visible_text="",
            ),
        ), patch(
            "weblens.core.extract_rendered_markdown", return_value=""
        ):
            with self.assertRaises(ExtractionError) as exc:
                fetch("https://spotify.com/", render_js=True)

        self.assertEqual(str(exc.exception), "rendered page did not produce readable content")

    def test_uses_cache_for_conditional_304_response(self) -> None:
        cache = PageCache()
        initial = ResponseData(
            url="https://example.com",
            status_code=200,
            headers={"etag": '"abc"', "content-type": "text/html"},
            text="<html><body>first</body></html>",
        )
        cached = ResponseData(
            url="https://example.com",
            status_code=304,
            headers={"etag": '"abc"'},
            text="",
        )

        with patch("weblens.core.fetch_response", side_effect=[initial, cached]), patch(
            "weblens.core.extract_markdown",
            return_value="# Cached",
        ):
            first = fetch("https://example.com", cache=cache)
            second = fetch("https://example.com", cache=cache)

        self.assertEqual(first, "# Cached")
        self.assertEqual(second, "# Cached")

    def test_fetch_many_preserves_input_order(self) -> None:
        def fake_fetch(
            url: str,
            *,
            options,
            cache=None,
            render_js=False,
            render_wait=0.75,
            render_timeout=None,
            render_scroll=0,
            render_scroll_to_bottom=False,
            browser_executable=None,
            render_debug=None,
        ) -> str:
            if url.endswith("slow"):
                time.sleep(0.02)
            return f"# {url.rsplit('/', 1)[-1]}"

        with patch("weblens.core._fetch_one", side_effect=fake_fetch):
            results = core_module.fetch_many(
                [
                    "https://example.com/slow",
                    "https://example.com/fast",
                ],
                concurrency=2,
            )

        self.assertEqual(results, ["# slow", "# fast"])

    def test_fetch_many_can_return_typed_exceptions(self) -> None:
        def fake_fetch(
            url: str,
            *,
            options,
            cache=None,
            render_js=False,
            render_wait=0.75,
            render_timeout=None,
            render_scroll=0,
            render_scroll_to_bottom=False,
            browser_executable=None,
            render_debug=None,
        ) -> str:
            if url.endswith("bad"):
                raise BlockedError("request blocked")
            return "# ok"

        with patch("weblens.core._fetch_one", side_effect=fake_fetch):
            results = core_module.fetch_many(
                [
                    "https://example.com/good",
                    "https://example.com/bad",
                ],
                concurrency=2,
                return_exceptions=True,
            )

        self.assertEqual(results[0], "# ok")
        self.assertIsInstance(results[1], BlockedError)

    def test_fetch_many_raises_first_ordered_error_by_default(self) -> None:
        def fake_fetch(
            url: str,
            *,
            options,
            cache=None,
            render_js=False,
            render_wait=0.75,
            render_timeout=None,
            render_scroll=0,
            render_scroll_to_bottom=False,
            browser_executable=None,
            render_debug=None,
        ) -> str:
            if url.endswith("a"):
                raise BlockedError("first failure")
            if url.endswith("b"):
                raise NetworkError("second failure")
            return "# ok"

        with patch("weblens.core._fetch_one", side_effect=fake_fetch):
            with self.assertRaises(BlockedError) as exc:
                core_module.fetch_many(
                    [
                        "https://example.com/a",
                        "https://example.com/b",
                    ],
                    concurrency=2,
                )

        self.assertEqual(str(exc.exception), "first failure")

    def test_fetch_many_rejects_non_positive_concurrency(self) -> None:
        with self.assertRaises(ValueError):
            core_module.fetch_many(["https://example.com"], concurrency=0)

    def test_fetch_many_passes_render_options_to_workers(self) -> None:
        with patch("weblens.core._fetch_one", return_value="# ok") as mocked_fetch:
            results = core_module.fetch_many(
                ["https://example.com/a", "https://example.com/b"],
                concurrency=2,
                render_js=True,
                render_wait=1.5,
                render_timeout=11.0,
                render_scroll=4,
                render_scroll_to_bottom=True,
                browser_executable="/tmp/chrome",
            )

        self.assertEqual(results, ["# ok", "# ok"])
        self.assertEqual(mocked_fetch.call_count, 2)
        for call in mocked_fetch.call_args_list:
            self.assertTrue(call.kwargs["render_js"])
            self.assertEqual(call.kwargs["render_wait"], 1.5)
            self.assertEqual(call.kwargs["render_timeout"], 11.0)
            self.assertEqual(call.kwargs["render_scroll"], 4)
            self.assertTrue(call.kwargs["render_scroll_to_bottom"])
            self.assertEqual(call.kwargs["browser_executable"], "/tmp/chrome")
