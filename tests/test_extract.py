from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from weblens.extract import (
    _extract_body_html,
    _extract_fast_markdown_htmlparser,
    _strip_html_noise,
    extract_markdown,
    extract_rendered_markdown,
)


FIXTURES = Path(__file__).parent / "fixtures"


class ExtractMarkdownTests(unittest.TestCase):
    def _read_fixture(self, name: str) -> str:
        return (FIXTURES / name).read_text(encoding="utf-8")

    def test_extracts_article_markdown(self) -> None:
        html = self._read_fixture("article.html")
        with patch("weblens.extract._load_trafilatura", side_effect=ImportError):
            markdown = extract_markdown(html)

        self.assertIn("Launch Notes", markdown)
        self.assertIn("Weblens turns live pages", markdown)

    def test_extracts_table_like_listing_content(self) -> None:
        html = self._read_fixture("ecommerce.html")
        with patch("weblens.extract._load_trafilatura", side_effect=ImportError):
            markdown = extract_markdown(html)

        self.assertIn("Retro Keyboard", markdown)
        self.assertIn("| Color | Price |", markdown)
        self.assertIn("| White | $120 |", markdown)

    def test_login_fixture_stays_readable(self) -> None:
        html = self._read_fixture("login.html")
        with patch("weblens.extract._load_trafilatura", side_effect=ImportError):
            markdown = extract_markdown(html)

        self.assertIn("Sign in", markdown)

    def test_spa_shell_extracts_little_content(self) -> None:
        html = self._read_fixture("spa_shell.html")
        with patch("weblens.extract._load_trafilatura", side_effect=ImportError):
            markdown = extract_markdown(html)

        self.assertLess(len(markdown), 100)

    def test_obvious_spa_shell_skips_trafilatura(self) -> None:
        html = self._read_fixture("spa_shell.html")
        with patch("weblens.extract._extract_with_trafilatura") as slow_path, patch(
            "weblens.extract._extract_fast_markdown"
        ) as fast_path:
            markdown = extract_markdown(html)

        self.assertLess(len(markdown), 100)
        slow_path.assert_not_called()
        fast_path.assert_not_called()

    def test_uses_fast_path_without_trafilatura_when_content_is_good(self) -> None:
        html = self._read_fixture("article.html")
        with patch("weblens.extract._extract_with_trafilatura") as slow_path:
            markdown = extract_markdown(html)

        self.assertIn("Launch Notes", markdown)
        slow_path.assert_not_called()

    def test_falls_back_to_trafilatura_when_fast_path_is_thin(self) -> None:
        html = """
        <html><body>
        <div class="hero">Read more</div>
        <div class="teaser">Tiny page</div>
        </body></html>
        """
        fake_trafilatura = SimpleNamespace(extract=lambda *args, **kwargs: "# Better Output\n\nExpanded copy")
        with patch("weblens.extract._load_trafilatura", return_value=fake_trafilatura):
            markdown = extract_markdown(html)

        self.assertEqual(markdown, "# Better Output\n\nExpanded copy")

    def test_keeps_useful_content_inside_and_outside_main(self) -> None:
        html = """
        <html>
          <body>
            <nav>Navigation junk</nav>
            <main>
              <h1>Docs</h1>
              <p>Main content that should be extracted first.</p>
              <p>Another paragraph to keep the fast path happy.</p>
            </main>
            <section>
              <h2>Release notes</h2>
              <p>Important body content outside main.</p>
            </section>
            <footer>Footer junk</footer>
          </body>
        </html>
        """
        with patch("weblens.extract._load_trafilatura", side_effect=ImportError):
            markdown = extract_markdown(html)

        self.assertIn("Docs", markdown)
        self.assertIn("Main content that should be extracted first.", markdown)
        self.assertIn("Release notes", markdown)
        self.assertIn("Important body content outside main.", markdown)
        self.assertNotIn("Navigation junk", markdown)

    def test_wiki_like_fixture_preserves_multiple_body_regions(self) -> None:
        html = self._read_fixture("wiki_like.html")
        with patch("weblens.extract._load_trafilatura", side_effect=ImportError):
            markdown = extract_markdown(html)

        self.assertIn("Wikipedia", markdown)
        self.assertIn("25 years of the free encyclopedia", markdown)
        self.assertIn("From today's featured article", markdown)
        self.assertNotIn("Main page", markdown)

    def test_fast_backend_char_count_does_not_collapse_vs_baseline(self) -> None:
        html = self._read_fixture("wiki_like.html")
        baseline_markdown, _ = _extract_fast_markdown_htmlparser(_strip_html_noise(_extract_body_html(html)))
        with patch("weblens.extract._load_trafilatura", side_effect=ImportError):
            markdown = extract_markdown(html)

        self.assertGreaterEqual(len(markdown), int(len(baseline_markdown) * 0.9))

    def test_rendered_extraction_can_fallback_to_visible_text(self) -> None:
        html = self._read_fixture("spa_shell.html")
        with patch("weblens.extract._load_trafilatura", side_effect=ImportError):
            markdown = extract_rendered_markdown(
                html,
                visible_text="Spotify\nPlay millions of songs and podcasts for free.\nPreview popular tracks.",
            )

        self.assertIn("Spotify", markdown)
        self.assertIn("Play millions of songs", markdown)
