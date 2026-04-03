from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from weblens.cache import PageCache


class PageCacheTests(unittest.TestCase):
    def test_store_and_retrieve_conditional_headers(self) -> None:
        cache = PageCache(max_entries=2)
        cache.store(
            "https://example.com",
            {"ETag": '"abc"', "Last-Modified": "Mon, 01 Jan 2024 00:00:00 GMT"},
            "# Result",
        )

        self.assertEqual(
            cache.conditional_headers("https://example.com"),
            {
                "If-None-Match": '"abc"',
                "If-Modified-Since": "Mon, 01 Jan 2024 00:00:00 GMT",
            },
        )
        self.assertEqual(cache.get_markdown("https://example.com"), "# Result")

    def test_ignores_entries_without_validators(self) -> None:
        cache = PageCache()
        cache.store("https://example.com", {"Content-Type": "text/html"}, "# Result")

        self.assertEqual(len(cache), 0)
        self.assertEqual(cache.conditional_headers("https://example.com"), {})

    def test_evicts_oldest_entry_when_full(self) -> None:
        cache = PageCache(max_entries=1)
        cache.store("https://a.example", {"ETag": '"a"'}, "# A")
        cache.store("https://b.example", {"ETag": '"b"'}, "# B")

        self.assertIsNone(cache.get_markdown("https://a.example"))
        self.assertEqual(cache.get_markdown("https://b.example"), "# B")
