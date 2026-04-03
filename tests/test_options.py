from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from weblens.http import DEFAULT_HEADERS, normalize_request_options


class NormalizeRequestOptionsTests(unittest.TestCase):
    def test_merges_defaults_and_user_values(self) -> None:
        options = normalize_request_options(
            cookies={"session": 123},
            headers={"X-Test": 99, "Accept-Language": "fr-FR"},
            proxy=" https://proxy.test:9000 ",
            timeout=7,
        )

        self.assertEqual(options.cookies, {"session": "123"})
        self.assertEqual(options.headers["X-Test"], "99")
        self.assertEqual(options.headers["Accept-Language"], "fr-FR")
        self.assertEqual(options.proxy, "https://proxy.test:9000")
        self.assertEqual(options.timeout, 7.0)
        self.assertEqual(options.headers["Accept"], DEFAULT_HEADERS["Accept"])

    def test_rejects_non_positive_timeout(self) -> None:
        with self.assertRaises(ValueError):
            normalize_request_options(timeout=0)
