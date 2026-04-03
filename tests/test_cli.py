from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from weblens.cli import main
from weblens.errors import BlockedError
from weblens.render import RenderDebugInfo


class CLITests(unittest.TestCase):
    def test_prints_markdown_to_stdout(self) -> None:
        stdout = StringIO()
        stderr = StringIO()
        with patch("weblens.cli.fetch", return_value="# Result"), redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(["https://example.com"])

        self.assertEqual(code, 0)
        self.assertEqual(stdout.getvalue().strip(), "# Result")
        self.assertEqual(stderr.getvalue(), "")

    def test_returns_non_zero_for_typed_error(self) -> None:
        stdout = StringIO()
        stderr = StringIO()
        with patch("weblens.cli.fetch", side_effect=BlockedError("request blocked")), redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(["https://example.com"])

        self.assertEqual(code, 1)
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("BlockedError: request blocked", stderr.getvalue())

    def test_parses_repeated_cookie_and_header_flags(self) -> None:
        stdout = StringIO()
        stderr = StringIO()
        with patch("weblens.cli.fetch", return_value="# OK") as mocked_fetch, redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(
                [
                    "https://example.com",
                    "--cookie",
                    "session=abc",
                    "--cookie",
                    "mode=full",
                    "--header",
                    "X-Test: 1",
                    "--header",
                    "Accept-Language: en-GB",
                    "--proxy",
                    "http://proxy.test:8080",
                    "--timeout",
                    "9",
                ]
            )

        self.assertEqual(code, 0)
        self.assertEqual(stdout.getvalue().strip(), "# OK")
        self.assertEqual(stderr.getvalue(), "")
        mocked_fetch.assert_called_once_with(
            "https://example.com",
            cookies={"session": "abc", "mode": "full"},
            headers={"X-Test": "1", "Accept-Language": "en-GB"},
            proxy="http://proxy.test:8080",
            timeout=9.0,
            render_js=False,
            render_wait=0.75,
            render_timeout=None,
            render_scroll=0,
            render_scroll_to_bottom=False,
            browser_executable=None,
            render_debug=None,
        )

    def test_parses_render_flags(self) -> None:
        stdout = StringIO()
        stderr = StringIO()
        with patch("weblens.cli.fetch", return_value="# OK") as mocked_fetch, redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(
                [
                    "https://example.com",
                    "--render-js",
                    "--render-wait",
                    "1.5",
                    "--render-timeout",
                    "12",
                    "--render-scroll",
                    "3",
                    "--render-scroll-to-bottom",
                    "--browser-executable",
                    "/tmp/chrome",
                ]
            )

        self.assertEqual(code, 0)
        mocked_fetch.assert_called_once_with(
            "https://example.com",
            cookies=None,
            headers=None,
            proxy=None,
            timeout=20.0,
            render_js=True,
            render_wait=1.5,
            render_timeout=12.0,
            render_scroll=3,
            render_scroll_to_bottom=True,
            browser_executable="/tmp/chrome",
            render_debug=None,
        )

    def test_debug_render_prints_summary_and_saves_html_on_error(self) -> None:
        stdout = StringIO()
        stderr = StringIO()
        debug_html_path = Path("tests/tmp-render-debug.html")
        if debug_html_path.exists():
            debug_html_path.unlink()

        def fake_fetch(*args, **kwargs):
            info = kwargs["render_debug"]
            self.assertIsInstance(info, RenderDebugInfo)
            info.requested_url = "https://www.spotify.com/"
            info.final_url = "https://open.spotify.com/"
            info.ready_state = "complete"
            info.visible_text_length = 42
            info.html_length = 1234
            info.requested_scroll_steps = 3
            info.scroll_to_bottom = False
            info.completed_scroll_steps = 2
            info.scroll_stop_reason = "stable_page"
            info.visible_text_preview = "Spotify\nPlay millions of songs"
            info.rendered_html = "<html><body>Spotify</body></html>"
            raise BlockedError("request blocked")

        with patch("weblens.cli.fetch", side_effect=fake_fetch), redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(
                [
                    "https://www.spotify.com/",
                    "--render-js",
                    "--debug-render",
                    "--debug-render-html",
                    str(debug_html_path),
                ]
            )

        self.assertEqual(code, 1)
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("Render debug:", stderr.getvalue())
        self.assertIn("final_url: https://open.spotify.com/", stderr.getvalue())
        self.assertIn("completed_scroll_steps: 2", stderr.getvalue())
        self.assertIn("scroll_stop_reason: stable_page", stderr.getvalue())
        self.assertIn("saved rendered html to", stderr.getvalue())
        self.assertIn("BlockedError: request blocked", stderr.getvalue())
        self.assertEqual(
            debug_html_path.read_text(encoding="utf-8"),
            "<html><body>Spotify</body></html>",
        )
        debug_html_path.unlink()
