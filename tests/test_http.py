from pathlib import Path
import sys
import threading
import unittest
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from weblens.http import fetch_response, normalize_request_options


class _FakeCookies:
    def __init__(self) -> None:
        self.clear_calls = 0

    def clear(self) -> None:
        self.clear_calls += 1


class _FakeSession:
    def __init__(self) -> None:
        self.headers = {}
        self.cookies = _FakeCookies()
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return SimpleNamespace(
            url=url,
            status_code=200,
            headers={"content-type": "text/html"},
            text="<html><body>ok</body></html>",
        )


class _FakeRequestsModule:
    def __init__(self) -> None:
        self.session_instances = []

    def Session(self):
        session = _FakeSession()
        self.session_instances.append(session)
        return session


class FetchResponseTests(unittest.TestCase):
    def setUp(self) -> None:
        from weblens import http

        http._load_curl_requests.cache_clear()
        http._reset_session_for_testing()

    def tearDown(self) -> None:
        from weblens import http

        http._load_curl_requests.cache_clear()
        http._reset_session_for_testing()

    def test_reuses_a_single_session_across_calls(self) -> None:
        fake_requests = _FakeRequestsModule()
        options = normalize_request_options(timeout=5)

        with unittest.mock.patch("weblens.http._load_curl_requests", return_value=fake_requests):
            first = fetch_response("https://example.com/one", options)
            second = fetch_response("https://example.com/two", options)

        self.assertEqual(first.url, "https://example.com/one")
        self.assertEqual(second.url, "https://example.com/two")
        self.assertEqual(len(fake_requests.session_instances), 1)
        session = fake_requests.session_instances[0]
        self.assertEqual(len(session.calls), 2)
        self.assertEqual(session.cookies.clear_calls, 4)

    def test_uses_separate_sessions_per_thread(self) -> None:
        fake_requests = _FakeRequestsModule()
        options = normalize_request_options(timeout=5)
        ready = threading.Barrier(2)

        def run(url: str) -> None:
            ready.wait()
            fetch_response(url, options)

        with unittest.mock.patch("weblens.http._load_curl_requests", return_value=fake_requests):
            threads = [
                threading.Thread(target=run, args=("https://example.com/one",)),
                threading.Thread(target=run, args=("https://example.com/two",)),
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

        self.assertEqual(len(fake_requests.session_instances), 2)
