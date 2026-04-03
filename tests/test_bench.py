from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from weblens.bench import (
    LiveBenchmarkResult,
    ThroughputBenchmarkResult,
    format_comparison_report,
    format_live_comparison_report,
    format_live_report,
    format_report,
    format_throughput_report,
    live_benchmark_cases,
    main,
    run_comparison_suite,
    run_live_comparison_suite,
    run_live_suite,
    run_live_throughput_suite,
    run_suite,
)
from weblens.http import ResponseData


class BenchTests(unittest.TestCase):
    def test_run_suite_returns_results(self) -> None:
        with patch("weblens.bench._trafilatura_available", return_value=False):
            results = run_suite(iterations=1, warmup=0)

        self.assertGreaterEqual(len(results), 4)
        self.assertTrue(all(result.fast_ms >= 0 for result in results))
        self.assertTrue(all(result.full_ms >= 0 for result in results))
        self.assertTrue(all(result.trafilatura_ms is None for result in results))

    def test_format_report_includes_headers(self) -> None:
        with patch("weblens.bench._trafilatura_available", return_value=False):
            report = format_report(run_suite(iterations=1, warmup=0))

        self.assertIn("Weblens benchmark report", report)
        self.assertIn("fast_ms", report)
        self.assertIn("full_ms", report)

    def test_run_comparison_suite_returns_backend_rows(self) -> None:
        with patch(
            "weblens.bench._selected_backends",
            return_value=[
                SimpleNamespace(
                    name="weblens_full",
                    label="Weblens full",
                    description="full extractor",
                    extractor=lambda html: "# Result",
                    unavailable_reason=None,
                )
            ],
        ):
            results = run_comparison_suite(iterations=1, warmup=0)

        self.assertGreaterEqual(len(results), 1)
        self.assertEqual(results[0].timings[0].backend, "weblens_full")

    def test_format_comparison_report_includes_backend_names(self) -> None:
        report = format_comparison_report(
            run_comparison_suite(
                iterations=1,
                warmup=0,
                backend_names=["weblens_full", "weblens_fast_htmlparser", "stdlib_text"],
            )
        )

        self.assertIn("Weblens comparison benchmark report", report)
        self.assertIn("weblens_full", report)
        self.assertIn("weblens_fast_htmlparser", report)
        self.assertIn("stdlib_text", report)

    def test_live_benchmark_cases_can_load_from_file(self) -> None:
        with tempfile.NamedTemporaryFile("w+", encoding="utf-8", delete=False) as handle:
            handle.write("# comment\nhttps://example.com\nhttps://docs.python.org/3/\n")
            path = handle.name

        try:
            cases = live_benchmark_cases(url_file=path)
        finally:
            Path(path).unlink(missing_ok=True)

        self.assertEqual([case.url for case in cases], ["https://example.com", "https://docs.python.org/3/"])

    def test_live_benchmark_cases_rejects_missing_file(self) -> None:
        with self.assertRaises(ValueError):
            live_benchmark_cases(url_file="/tmp/definitely-missing-weblens-urls.txt")

    def test_run_live_suite_returns_successful_result(self) -> None:
        response = ResponseData(
            url="https://example.com",
            status_code=200,
            headers={"content-type": "text/html"},
            text="<html><body><article><h1>Title</h1><p>Body copy</p></article></body></html>",
        )
        with patch("weblens.bench.fetch_response", return_value=response), patch(
            "weblens.bench.extract_markdown", return_value="# Title\n\nBody copy"
        ):
            results = run_live_suite(iterations=1, warmup=0, urls=["https://example.com"])

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].status, "ok")
        self.assertEqual(results[0].status_code, 200)
        self.assertGreaterEqual(results[0].content_chars, 1)

    def test_format_live_report_includes_status_and_url(self) -> None:
        report = format_live_report(
            [
                LiveBenchmarkResult(
                    name="example",
                    url="https://example.com",
                    status="ok",
                    status_code=200,
                    fetch_ms=12.3,
                    extract_ms=0.4,
                    total_ms=12.7,
                    content_chars=512,
                )
            ]
        )

        self.assertIn("Weblens live benchmark report", report)
        self.assertIn("https://example.com", report)
        self.assertIn("ok(200)", report)

    def test_run_live_comparison_suite_returns_backend_rows(self) -> None:
        response = ResponseData(
            url="https://example.com",
            status_code=200,
            headers={"content-type": "text/html"},
            text="<html><body><article><h1>Title</h1><p>Body copy</p></article></body></html>",
        )
        with patch("weblens.bench.fetch_response", return_value=response):
            results = run_live_comparison_suite(
                iterations=1,
                warmup=0,
                urls=["https://example.com"],
                backend_names=["weblens_full", "stdlib_text"],
            )

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].status, "ok")
        self.assertEqual([timing.backend for timing in results[0].timings], ["weblens_full", "stdlib_text"])

    def test_format_live_comparison_report_includes_case_and_url(self) -> None:
        response = ResponseData(
            url="https://example.com",
            status_code=200,
            headers={"content-type": "text/html"},
            text="<html><body><article><h1>Title</h1><p>Body copy</p></article></body></html>",
        )
        with patch("weblens.bench.fetch_response", return_value=response):
            report = format_live_comparison_report(
                run_live_comparison_suite(
                    iterations=1,
                    warmup=0,
                    urls=["https://example.com"],
                    backend_names=["weblens_full"],
                )
            )

        self.assertIn("Weblens live comparison report", report)
        self.assertIn("https://example.com", report)

    def test_run_live_throughput_suite_returns_batch_result(self) -> None:
        with patch(
            "weblens.bench.fetch_many",
            side_effect=[
                ["# one", "# two"],
                ["# one", "# two"],
            ],
        ):
            results = run_live_throughput_suite(
                iterations=1,
                warmup=0,
                urls=["https://example.com/one", "https://example.com/two"],
                concurrency=2,
            )

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].status, "ok(2/2)")
        self.assertEqual(results[0].url_count, 2)
        self.assertEqual(results[0].concurrency, 2)

    def test_format_throughput_report_includes_speedup_columns(self) -> None:
        report = format_throughput_report(
            [
                ThroughputBenchmarkResult(
                    name="custom_url_batch",
                    status="ok(2/2)",
                    url_count=2,
                    concurrency=4,
                    serial_ms=40.0,
                    parallel_ms=20.0,
                    speedup=2.0,
                    urls_per_second=100.0,
                    content_chars=512,
                )
            ]
        )

        self.assertIn("Weblens throughput benchmark report", report)
        self.assertIn("speedup", report)
        self.assertIn("custom_url_batch", report)

    def test_main_prints_report(self) -> None:
        stdout = StringIO()
        with patch("weblens.bench._trafilatura_available", return_value=False), redirect_stdout(stdout):
            code = main(["--iterations", "1", "--warmup", "0"])

        self.assertEqual(code, 0)
        self.assertIn("Weblens benchmark report", stdout.getvalue())

    def test_main_prints_live_report(self) -> None:
        stdout = StringIO()
        fake_results = [
            LiveBenchmarkResult(
                name="example",
                url="https://example.com",
                status="ok",
                status_code=200,
                fetch_ms=10.0,
                extract_ms=0.5,
                total_ms=10.5,
                content_chars=200,
            )
        ]
        with patch("weblens.bench.run_live_suite", return_value=fake_results), redirect_stdout(stdout):
            code = main(["--live-only", "--iterations", "1", "--warmup", "0", "--url", "https://example.com"])

        self.assertEqual(code, 0)
        self.assertIn("Weblens live benchmark report", stdout.getvalue())

    def test_main_prints_comparison_report(self) -> None:
        stdout = StringIO()
        with redirect_stdout(stdout):
            code = main(["--compare-only", "--iterations", "1", "--warmup", "0", "--backend", "weblens_full", "--backend", "stdlib_text"])

        self.assertEqual(code, 0)
        self.assertIn("Weblens comparison benchmark report", stdout.getvalue())

    def test_main_prints_throughput_report(self) -> None:
        stdout = StringIO()
        fake_results = [
            ThroughputBenchmarkResult(
                name="custom_url_batch",
                status="ok(2/2)",
                url_count=2,
                concurrency=2,
                serial_ms=40.0,
                parallel_ms=20.0,
                speedup=2.0,
                urls_per_second=100.0,
                content_chars=200,
            )
        ]
        with patch("weblens.bench.run_live_throughput_suite", return_value=fake_results), redirect_stdout(stdout):
            code = main(
                [
                    "--throughput-only",
                    "--iterations",
                    "1",
                    "--warmup",
                    "0",
                    "--url",
                    "https://example.com/one",
                    "--url",
                    "https://example.com/two",
                ]
            )

        self.assertEqual(code, 0)
        self.assertIn("Weblens throughput benchmark report", stdout.getvalue())

    def test_main_exits_cleanly_for_missing_url_file(self) -> None:
        stderr = StringIO()
        with self.assertRaises(SystemExit) as exc, redirect_stdout(StringIO()), redirect_stderr(stderr):
            main(["--live-only", "--url-file", "missing-urls.txt"])

        self.assertEqual(exc.exception.code, 2)
        self.assertIn("url file not found: missing-urls.txt", stderr.getvalue())
