from __future__ import annotations

import argparse
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from statistics import median
import time
from typing import Callable
from urllib.parse import urlsplit

from .classify import looks_like_javascript_shell, raise_for_extraction, raise_for_response
from .errors import NetworkError, WeblensError
from .core import fetch_many
from .extract import (
    _extract_body_html,
    _extract_fast_markdown,
    _extract_fast_markdown_htmlparser,
    _extract_fast_markdown_selectolax,
    _extract_with_trafilatura,
    _load_trafilatura,
    _strip_html_noise,
    extract_markdown,
)
from .http import fetch_response, normalize_request_options


def _article_html() -> str:
    return """
<!doctype html>
<html>
  <body>
    <article>
      <h1>Launch Notes</h1>
      <p>Weblens turns live pages into readable markdown for scripts and agents.</p>
      <p>It works well for docs, articles, product pages, and general knowledge sites.</p>
      <p>Benchmarks help us protect quality while we keep shaving latency out of the hot path.</p>
    </article>
  </body>
</html>
""".strip()


def _listing_html() -> str:
    return """
<!doctype html>
<html>
  <body>
    <main>
      <h1>Retro Keyboard</h1>
      <p>In stock and ready to ship.</p>
      <table>
        <tr><th>Color</th><th>Price</th><th>Switch</th></tr>
        <tr><td>White</td><td>$120</td><td>Tactile</td></tr>
        <tr><td>Black</td><td>$125</td><td>Linear</td></tr>
        <tr><td>Navy</td><td>$130</td><td>Clicky</td></tr>
      </table>
    </main>
  </body>
</html>
""".strip()


def _spa_shell_html() -> str:
    return """
<!doctype html>
<html>
  <head>
    <script>window.__NEXT_DATA__ = {"buildId":"abc"};</script>
    <script src="/static/runtime.js"></script>
    <script src="/static/main.js"></script>
    <script src="/static/chunk.js"></script>
  </head>
  <body>
    <div id="__next"></div>
  </body>
</html>
""".strip()


def _large_article_html() -> str:
    paragraph = (
        "<p>Weblens keeps the request path lean, avoids browser overhead, and only pays for heavier "
        "extraction when the fast path is too weak to trust.</p>"
    )
    paragraphs = "\n".join(paragraph for _ in range(80))
    return f"""
<!doctype html>
<html>
  <body>
    <article>
      <h1>Performance Study</h1>
      {paragraphs}
    </article>
  </body>
</html>
""".strip()


def _docs_portal_html() -> str:
    return """
<!doctype html>
<html>
  <body>
    <nav>
      <a href="/start">Start</a>
      <a href="/guides">Guides</a>
      <a href="/api">API</a>
    </nav>
    <main>
      <h1>Configuration Guide</h1>
      <p>Use Weblens when you want a predictable text extraction layer for agents and scripts.</p>
      <p>The fast path stays on the full document body and only falls back when the content is too thin to trust.</p>
      <ul>
        <li>High-signal text output</li>
        <li>Optional proxy and cookie support</li>
        <li>Benchmarks that catch regressions</li>
      </ul>
    </main>
    <aside>
      <p>Related pages</p>
    </aside>
  </body>
</html>
""".strip()


def _forum_thread_html() -> str:
    return """
<!doctype html>
<html>
  <body>
    <header>Community Forum</header>
    <section>
      <h1>How are you measuring extraction quality?</h1>
      <div class="post">
        <h2>Maintainer</h2>
        <p>We compare character counts, required phrases, and whether the output stays focused on the main body text.</p>
      </div>
      <div class="post">
        <h2>User</h2>
        <p>That makes sense. Speed only matters if the extracted text still helps downstream models.</p>
      </div>
      <div class="post">
        <h2>Maintainer</h2>
        <p>Exactly. The benchmark suite protects both latency and usefulness at the same time.</p>
      </div>
    </section>
  </body>
</html>
""".strip()


@dataclass(frozen=True)
class BenchmarkCase:
    name: str
    html: str


@dataclass(frozen=True)
class BenchmarkResult:
    name: str
    size_bytes: int
    fast_ms: float
    full_ms: float
    trafilatura_ms: float | None
    shell_check_ms: float


@dataclass(frozen=True)
class ComparisonBackend:
    name: str
    label: str
    description: str
    extractor: Callable[[str], str] | None
    unavailable_reason: str | None = None


@dataclass(frozen=True)
class ComparisonTiming:
    backend: str
    label: str
    status: str
    median_ms: float | None
    content_chars: int
    description: str


@dataclass(frozen=True)
class ComparisonResult:
    name: str
    size_bytes: int
    timings: list[ComparisonTiming]


@dataclass(frozen=True)
class LiveBenchmarkCase:
    name: str
    url: str


@dataclass(frozen=True)
class LiveBenchmarkResult:
    name: str
    url: str
    status: str
    status_code: int | None
    fetch_ms: float
    extract_ms: float | None
    total_ms: float
    content_chars: int


@dataclass(frozen=True)
class LiveComparisonResult:
    name: str
    url: str
    status: str
    status_code: int | None
    size_bytes: int
    timings: list[ComparisonTiming]


@dataclass(frozen=True)
class ThroughputBenchmarkResult:
    name: str
    status: str
    url_count: int
    concurrency: int
    serial_ms: float
    parallel_ms: float
    speedup: float
    urls_per_second: float
    content_chars: int


@dataclass(frozen=True)
class _ThroughputSample:
    elapsed_ms: float
    success_count: int
    content_chars: int
    error_types: tuple[str, ...]


DEFAULT_LIVE_CASES = (
    LiveBenchmarkCase("wikipedia", "https://www.wikipedia.org/"),
    LiveBenchmarkCase("python_docs", "https://docs.python.org/3/"),
    LiveBenchmarkCase("pep_8", "https://peps.python.org/pep-0008/"),
    LiveBenchmarkCase("mdn_fetch", "https://developer.mozilla.org/en-US/docs/Web/API/Fetch_API"),
    LiveBenchmarkCase("hacker_news", "https://news.ycombinator.com/"),
    LiveBenchmarkCase("pypi_pip", "https://pypi.org/project/pip/"),
)


def benchmark_cases() -> list[BenchmarkCase]:
    return [
        BenchmarkCase("article", _article_html()),
        BenchmarkCase("listing", _listing_html()),
        BenchmarkCase("docs_portal", _docs_portal_html()),
        BenchmarkCase("forum_thread", _forum_thread_html()),
        BenchmarkCase("spa_shell", _spa_shell_html()),
        BenchmarkCase("large_article", _large_article_html()),
    ]


class _PlainTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._parts: list[str] = []
        self._ignore_depth = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in {"script", "style", "noscript"}:
            self._ignore_depth += 1
            return
        if self._ignore_depth:
            return
        if tag in {"p", "article", "section", "div", "main", "header", "footer", "li", "br", "tr"}:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript"}:
            self._ignore_depth = max(0, self._ignore_depth - 1)
            return
        if self._ignore_depth:
            return
        if tag in {"p", "article", "section", "div", "main", "li", "tr"}:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._ignore_depth:
            return
        stripped = data.strip()
        if stripped:
            self._parts.append(stripped + " ")

    def text(self) -> str:
        return " ".join(part.strip() for part in "".join(self._parts).splitlines() if part.strip()).strip()


def _extract_stdlib_text(html: str) -> str:
    parser = _PlainTextExtractor()
    parser.feed(_strip_html_noise(html))
    parser.close()
    return parser.text()


def _extract_weblens_fast_only(html: str) -> str:
    body_html = _extract_body_html(html)
    return _extract_fast_markdown(_strip_html_noise(body_html))[0]


def _extract_weblens_fast_htmlparser_only(html: str) -> str:
    body_html = _extract_body_html(html)
    return _extract_fast_markdown_htmlparser(_strip_html_noise(body_html))[0]


def _extract_weblens_fast_selectolax_only(html: str) -> str:
    body_html = _extract_body_html(html)
    return _extract_fast_markdown_selectolax(_strip_html_noise(body_html))[0]


def _load_bs4():
    from bs4 import BeautifulSoup

    return BeautifulSoup


def _extract_bs4_text(html: str) -> str:
    BeautifulSoup = _load_bs4()
    soup = BeautifulSoup(html, "html.parser")
    return soup.get_text("\n", strip=True)


def _load_selectolax():
    from selectolax.parser import HTMLParser as SelectolaxHTMLParser

    return SelectolaxHTMLParser


def _extract_selectolax_text(html: str) -> str:
    SelectolaxHTMLParser = _load_selectolax()
    parser = SelectolaxHTMLParser(html)
    if parser.body is not None:
        return parser.body.text(separator="\n", strip=True)
    return parser.text(separator="\n", strip=True)


def comparison_backends() -> list[ComparisonBackend]:
    backends = [
        ComparisonBackend(
            name="weblens_full",
            label="Weblens full",
            description="production extractor with fast path and fallback",
            extractor=extract_markdown,
        ),
        ComparisonBackend(
            name="weblens_fast",
            label="Weblens fast",
            description="fast path only, no fallback",
            extractor=_extract_weblens_fast_only,
        ),
        ComparisonBackend(
            name="weblens_fast_htmlparser",
            label="Weblens fast (html.parser)",
            description="baseline fast path using html.parser",
            extractor=_extract_weblens_fast_htmlparser_only,
        ),
        ComparisonBackend(
            name="trafilatura",
            label="Trafilatura",
            description="direct trafilatura extraction",
            extractor=_extract_with_trafilatura if _trafilatura_available() else None,
            unavailable_reason="install trafilatura",
        ),
        ComparisonBackend(
            name="stdlib_text",
            label="Stdlib text",
            description="simple html.parser text extraction",
            extractor=_extract_stdlib_text,
        ),
    ]

    try:
        _load_bs4()
    except ImportError:
        backends.append(
            ComparisonBackend(
                name="bs4_text",
                label="BeautifulSoup text",
                description="BeautifulSoup get_text baseline",
                extractor=None,
                unavailable_reason="install beautifulsoup4",
            )
        )
    else:
        backends.append(
            ComparisonBackend(
                name="bs4_text",
                label="BeautifulSoup text",
                description="BeautifulSoup get_text baseline",
                extractor=_extract_bs4_text,
            )
        )

    try:
        _load_selectolax()
    except ImportError:
        backends.append(
            ComparisonBackend(
                name="selectolax_text",
                label="Selectolax text",
                description="selectolax HTML parser baseline",
                extractor=None,
                unavailable_reason="install selectolax",
            )
        )
    else:
        backends.append(
            ComparisonBackend(
                name="weblens_fast_selectolax",
                label="Weblens fast (selectolax)",
                description="fast path using selectolax on the full body",
                extractor=_extract_weblens_fast_selectolax_only,
            )
        )
        backends.append(
            ComparisonBackend(
                name="selectolax_text",
                label="Selectolax text",
                description="selectolax HTML parser baseline",
                extractor=_extract_selectolax_text,
            )
        )

    return backends


def _selected_backends(backend_names: list[str] | None = None) -> list[ComparisonBackend]:
    backends = comparison_backends()
    if not backend_names:
        return backends

    requested = {name.strip() for name in backend_names if name.strip()}
    selected = [backend for backend in backends if backend.name in requested]
    missing = sorted(requested - {backend.name for backend in selected})
    if missing:
        raise ValueError(f"unknown comparison backend(s): {', '.join(missing)}")
    return selected


def _case_name_from_url(url: str) -> str:
    parsed = urlsplit(url)
    host = (parsed.netloc or parsed.path).lower().strip("/")
    host = host.replace("www.", "").replace(".", "_").replace("-", "_")
    if parsed.path and parsed.path != "/":
        suffix = parsed.path.strip("/").replace("/", "_").replace(".", "_").replace("-", "_")
        if suffix:
            return f"{host}_{suffix}"
    return host or "custom_url"


def live_benchmark_cases(*, urls: list[str] | None = None, url_file: str | None = None) -> list[LiveBenchmarkCase]:
    cases: list[LiveBenchmarkCase] = list(DEFAULT_LIVE_CASES)
    extra_urls: list[str] = []

    if url_file:
        path = Path(url_file)
        if not path.exists():
            raise ValueError(f"url file not found: {url_file}")
        if not path.is_file():
            raise ValueError(f"url file is not a regular file: {url_file}")

        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                extra_urls.append(stripped)

    if urls:
        extra_urls.extend(urls)

    if extra_urls:
        cases = [LiveBenchmarkCase(_case_name_from_url(url), url) for url in extra_urls]

    return cases


def _measure_ms(fn: Callable[[], object], *, iterations: int, warmup: int) -> float:
    for _ in range(warmup):
        fn()

    samples = []
    for _ in range(iterations):
        start = time.perf_counter_ns()
        fn()
        elapsed_ns = time.perf_counter_ns() - start
        samples.append(elapsed_ns / 1_000_000)
    return median(samples)


def _trafilatura_available() -> bool:
    try:
        _load_trafilatura()
    except ImportError:
        return False
    return True


def _measure_backend(
    backend: ComparisonBackend,
    html: str,
    *,
    iterations: int,
    warmup: int,
) -> ComparisonTiming:
    if backend.extractor is None:
        return ComparisonTiming(
            backend=backend.name,
            label=backend.label,
            status=backend.unavailable_reason or "unavailable",
            median_ms=None,
            content_chars=0,
            description=backend.description,
        )

    sample = backend.extractor(html)
    median_ms = _measure_ms(lambda extractor=backend.extractor, content=html: extractor(content), iterations=iterations, warmup=warmup)
    return ComparisonTiming(
        backend=backend.name,
        label=backend.label,
        status="ok",
        median_ms=median_ms,
        content_chars=len(sample),
        description=backend.description,
    )


def _run_live_once(case: LiveBenchmarkCase, *, proxy: str | None, timeout: float) -> LiveBenchmarkResult:
    options = normalize_request_options(proxy=proxy, timeout=timeout)
    total_start = time.perf_counter_ns()
    response = None
    fetch_ms = 0.0

    try:
        fetch_start = time.perf_counter_ns()
        response = fetch_response(case.url, options)
        fetch_ms = (time.perf_counter_ns() - fetch_start) / 1_000_000

        raise_for_response(response)

        extract_start = time.perf_counter_ns()
        markdown = extract_markdown(response.text)
        raise_for_extraction(response, markdown)
        extract_ms = (time.perf_counter_ns() - extract_start) / 1_000_000

        total_ms = (time.perf_counter_ns() - total_start) / 1_000_000
        return LiveBenchmarkResult(
            name=case.name,
            url=case.url,
            status="ok",
            status_code=response.status_code,
            fetch_ms=fetch_ms,
            extract_ms=extract_ms,
            total_ms=total_ms,
            content_chars=len(markdown),
        )
    except WeblensError as exc:
        total_ms = (time.perf_counter_ns() - total_start) / 1_000_000
        extract_ms = None
        if response is not None:
            extract_ms = max(total_ms - fetch_ms, 0.0)
        return LiveBenchmarkResult(
            name=case.name,
            url=case.url,
            status=exc.__class__.__name__,
            status_code=response.status_code if response is not None else None,
            fetch_ms=fetch_ms,
            extract_ms=extract_ms,
            total_ms=total_ms,
            content_chars=0,
        )
    except Exception as exc:
        total_ms = (time.perf_counter_ns() - total_start) / 1_000_000
        error = NetworkError(str(exc) or "request failed")
        return LiveBenchmarkResult(
            name=case.name,
            url=case.url,
            status=error.__class__.__name__,
            status_code=response.status_code if response is not None else None,
            fetch_ms=total_ms,
            extract_ms=None,
            total_ms=total_ms,
            content_chars=0,
        )


def run_suite(*, iterations: int = 25, warmup: int = 5) -> list[BenchmarkResult]:
    results = []
    trafilatura_enabled = _trafilatura_available()

    for case in benchmark_cases():
        stripped_html = _strip_html_noise(case.html)

        fast_ms = _measure_ms(
            lambda html=stripped_html: _extract_fast_markdown(html),
            iterations=iterations,
            warmup=warmup,
        )
        full_ms = _measure_ms(
            lambda html=case.html: extract_markdown(html),
            iterations=iterations,
            warmup=warmup,
        )
        shell_check_ms = _measure_ms(
            lambda html=case.html: looks_like_javascript_shell(html, ""),
            iterations=iterations,
            warmup=warmup,
        )

        trafilatura_ms = None
        if trafilatura_enabled:
            trafilatura_ms = _measure_ms(
                lambda html=case.html: _extract_with_trafilatura(html),
                iterations=iterations,
                warmup=warmup,
            )

        results.append(
            BenchmarkResult(
                name=case.name,
                size_bytes=len(case.html.encode("utf-8")),
                fast_ms=fast_ms,
                full_ms=full_ms,
                trafilatura_ms=trafilatura_ms,
                shell_check_ms=shell_check_ms,
            )
        )

    return results


def run_comparison_suite(
    *,
    iterations: int = 25,
    warmup: int = 5,
    backend_names: list[str] | None = None,
) -> list[ComparisonResult]:
    results = []
    backends = _selected_backends(backend_names)

    for case in benchmark_cases():
        timings = [
            _measure_backend(backend, case.html, iterations=iterations, warmup=warmup)
            for backend in backends
        ]
        results.append(
            ComparisonResult(
                name=case.name,
                size_bytes=len(case.html.encode("utf-8")),
                timings=timings,
            )
        )

    return results


def run_live_suite(
    *,
    iterations: int = 3,
    warmup: int = 0,
    urls: list[str] | None = None,
    url_file: str | None = None,
    proxy: str | None = None,
    timeout: float = 20.0,
) -> list[LiveBenchmarkResult]:
    results = []

    for case in live_benchmark_cases(urls=urls, url_file=url_file):
        failed_warmup = None
        for _ in range(warmup):
            warmup_result = _run_live_once(case, proxy=proxy, timeout=timeout)
            if warmup_result.status != "ok":
                failed_warmup = warmup_result
                break

        if failed_warmup is not None:
            results.append(failed_warmup)
            continue

        run_results = [_run_live_once(case, proxy=proxy, timeout=timeout) for _ in range(iterations)]
        if any(result.status != "ok" for result in run_results):
            failing = next(result for result in run_results if result.status != "ok")
            results.append(failing)
            continue

        fetch_samples = [result.fetch_ms for result in run_results]
        extract_samples = [result.extract_ms for result in run_results if result.extract_ms is not None]
        total_samples = [result.total_ms for result in run_results]
        content_samples = [result.content_chars for result in run_results]
        sample = run_results[0]
        results.append(
            LiveBenchmarkResult(
                name=case.name,
                url=case.url,
                status="ok",
                status_code=sample.status_code,
                fetch_ms=median(fetch_samples),
                extract_ms=median(extract_samples) if extract_samples else None,
                total_ms=median(total_samples),
                content_chars=int(median(content_samples)),
            )
        )

    return results


def run_live_comparison_suite(
    *,
    iterations: int = 25,
    warmup: int = 5,
    urls: list[str] | None = None,
    url_file: str | None = None,
    proxy: str | None = None,
    timeout: float = 20.0,
    backend_names: list[str] | None = None,
) -> list[LiveComparisonResult]:
    results = []
    backends = _selected_backends(backend_names)
    options = normalize_request_options(proxy=proxy, timeout=timeout)

    for case in live_benchmark_cases(urls=urls, url_file=url_file):
        response = None
        try:
            response = fetch_response(case.url, options)
            raise_for_response(response)
        except WeblensError as exc:
            results.append(
                LiveComparisonResult(
                    name=case.name,
                    url=case.url,
                    status=exc.__class__.__name__,
                    status_code=response.status_code if response is not None else None,
                    size_bytes=0,
                    timings=[],
                )
            )
            continue
        except Exception as exc:
            results.append(
                LiveComparisonResult(
                    name=case.name,
                    url=case.url,
                    status=NetworkError(str(exc) or "request failed").__class__.__name__,
                    status_code=response.status_code if response is not None else None,
                    size_bytes=0,
                    timings=[],
                )
            )
            continue

        timings = [
            _measure_backend(backend, response.text, iterations=iterations, warmup=warmup)
            for backend in backends
        ]
        results.append(
            LiveComparisonResult(
                name=case.name,
                url=case.url,
                status="ok",
                status_code=response.status_code,
                size_bytes=len(response.text.encode("utf-8")),
                timings=timings,
            )
        )

    return results


def _batch_name_for_live_cases(cases: list[LiveBenchmarkCase], *, custom_urls: bool) -> str:
    if custom_urls:
        return "custom_url_batch"
    if not cases:
        return "empty_batch"
    return "default_live_corpus"


def _throughput_status(*, url_count: int, success_count: int, error_types: tuple[str, ...]) -> str:
    if success_count >= url_count:
        return f"ok({url_count}/{url_count})"
    if success_count == 0 and len(set(error_types)) == 1 and error_types:
        return f"{error_types[0]}(0/{url_count})"
    return f"partial({success_count}/{url_count})"


def _run_fetch_many_once(
    urls: list[str],
    *,
    concurrency: int,
    proxy: str | None,
    timeout: float,
    render_js: bool,
    render_wait: float,
    render_timeout: float | None,
    browser_executable: str | None,
) -> _ThroughputSample:
    start = time.perf_counter_ns()
    results = fetch_many(
        urls,
        proxy=proxy,
        timeout=timeout,
        concurrency=concurrency,
        return_exceptions=True,
        render_js=render_js,
        render_wait=render_wait,
        render_timeout=render_timeout,
        browser_executable=browser_executable,
    )
    elapsed_ms = (time.perf_counter_ns() - start) / 1_000_000

    success_count = 0
    content_chars = 0
    error_types: list[str] = []
    for result in results:
        if isinstance(result, str):
            success_count += 1
            content_chars += len(result)
        else:
            error_types.append(result.__class__.__name__)

    return _ThroughputSample(
        elapsed_ms=elapsed_ms,
        success_count=success_count,
        content_chars=content_chars,
        error_types=tuple(sorted(error_types)),
    )


def run_live_throughput_suite(
    *,
    iterations: int = 3,
    warmup: int = 0,
    urls: list[str] | None = None,
    url_file: str | None = None,
    proxy: str | None = None,
    timeout: float = 20.0,
    concurrency: int = 4,
    render_js: bool = False,
    render_wait: float = 0.75,
    render_timeout: float | None = None,
    browser_executable: str | None = None,
) -> list[ThroughputBenchmarkResult]:
    if concurrency <= 0:
        raise ValueError("concurrency must be greater than zero")

    cases = live_benchmark_cases(urls=urls, url_file=url_file)
    url_list = [case.url for case in cases]
    if not url_list:
        return []

    for _ in range(warmup):
        _run_fetch_many_once(
            url_list,
            concurrency=1,
            proxy=proxy,
            timeout=timeout,
            render_js=render_js,
            render_wait=render_wait,
            render_timeout=render_timeout,
            browser_executable=browser_executable,
        )
        if concurrency != 1:
            _run_fetch_many_once(
                url_list,
                concurrency=concurrency,
                proxy=proxy,
                timeout=timeout,
                render_js=render_js,
                render_wait=render_wait,
                render_timeout=render_timeout,
                browser_executable=browser_executable,
            )

    serial_samples = [
        _run_fetch_many_once(
            url_list,
            concurrency=1,
            proxy=proxy,
            timeout=timeout,
            render_js=render_js,
            render_wait=render_wait,
            render_timeout=render_timeout,
            browser_executable=browser_executable,
        )
        for _ in range(iterations)
    ]
    parallel_samples = [
        _run_fetch_many_once(
            url_list,
            concurrency=concurrency,
            proxy=proxy,
            timeout=timeout,
            render_js=render_js,
            render_wait=render_wait,
            render_timeout=render_timeout,
            browser_executable=browser_executable,
        )
        for _ in range(iterations)
    ]

    serial_ms = median(sample.elapsed_ms for sample in serial_samples)
    parallel_ms = median(sample.elapsed_ms for sample in parallel_samples)
    speedup = serial_ms / parallel_ms if parallel_ms > 0 else 0.0
    urls_per_second = len(url_list) / (parallel_ms / 1_000) if parallel_ms > 0 else 0.0

    success_count = int(median(sample.success_count for sample in parallel_samples))
    content_chars = int(median(sample.content_chars for sample in parallel_samples))
    error_types = parallel_samples[0].error_types

    return [
        ThroughputBenchmarkResult(
            name=_batch_name_for_live_cases(cases, custom_urls=bool(urls or url_file)),
            status=_throughput_status(
                url_count=len(url_list),
                success_count=success_count,
                error_types=error_types,
            ),
            url_count=len(url_list),
            concurrency=concurrency,
            serial_ms=serial_ms,
            parallel_ms=parallel_ms,
            speedup=speedup,
            urls_per_second=urls_per_second,
            content_chars=content_chars,
        )
    ]


def format_report(results: list[BenchmarkResult]) -> str:
    lines = []
    lines.append("Weblens benchmark report")
    lines.append("")
    lines.append("case           size_kb  fast_ms  full_ms  trafilatura_ms  shell_check_ms")
    lines.append("-------------  -------  -------  -------  --------------  --------------")
    for result in results:
        trafilatura = f"{result.trafilatura_ms:14.3f}" if result.trafilatura_ms is not None else f"{'n/a':>14}"
        lines.append(
            f"{result.name:<13}  {result.size_bytes / 1024:7.1f}  "
            f"{result.fast_ms:7.3f}  {result.full_ms:7.3f}  {trafilatura}  {result.shell_check_ms:14.3f}"
        )

    lines.append("")
    lines.append("Notes:")
    lines.append("- fast_ms measures the lightweight parser after cheap HTML noise stripping")
    lines.append("- full_ms measures the production extraction path, including fallback decisions")
    lines.append("- trafilatura_ms is shown only when trafilatura is installed")
    return "\n".join(lines)


def format_live_report(results: list[LiveBenchmarkResult]) -> str:
    lines = []
    lines.append("Weblens live benchmark report")
    lines.append("")
    lines.append("case           status                fetch_ms  extract_ms  total_ms  chars  url")
    lines.append("-------------  --------------------  --------  ----------  --------  -----  ---")
    for result in results:
        extract_ms = f"{result.extract_ms:10.3f}" if result.extract_ms is not None else f"{'n/a':>10}"
        status = result.status if result.status_code is None else f"{result.status}({result.status_code})"
        lines.append(
            f"{result.name:<13}  {status:<20}  {result.fetch_ms:8.3f}  {extract_ms}  "
            f"{result.total_ms:8.3f}  {result.content_chars:5d}  {result.url}"
        )

    lines.append("")
    lines.append("Notes:")
    lines.append("- live benchmarks include real network time and are noisier than local fixture timing")
    lines.append("- if a site is blocked, JS-only, or fails, the report keeps that status instead of crashing")
    return "\n".join(lines)


def format_comparison_report(results: list[ComparisonResult]) -> str:
    lines = []
    lines.append("Weblens comparison benchmark report")
    for result in results:
        lines.append("")
        lines.append(f"Case: {result.name} ({result.size_bytes / 1024:.1f} KB)")
        lines.append("backend              status                 median_ms  chars  description")
        lines.append("-------------------  ---------------------  ---------  -----  -----------")
        for timing in result.timings:
            median_ms = f"{timing.median_ms:9.3f}" if timing.median_ms is not None else f"{'n/a':>9}"
            lines.append(
                f"{timing.backend:<19}  {timing.status:<21}  {median_ms}  {timing.content_chars:5d}  {timing.description}"
            )

    lines.append("")
    lines.append("Notes:")
    lines.append("- comparison mode benchmarks multiple extractors against the same HTML for fairness")
    lines.append("- optional backends show an install hint instead of failing the run")
    return "\n".join(lines)


def format_live_comparison_report(results: list[LiveComparisonResult]) -> str:
    lines = []
    lines.append("Weblens live comparison report")
    for result in results:
        lines.append("")
        status = result.status if result.status_code is None else f"{result.status}({result.status_code})"
        lines.append(f"Case: {result.name} [{status}] {result.url}")
        if not result.timings:
            lines.append("No comparison timings available for this page.")
            continue
        lines.append(f"HTML size: {result.size_bytes / 1024:.1f} KB")
        lines.append("backend              status                 median_ms  chars  description")
        lines.append("-------------------  ---------------------  ---------  -----  -----------")
        for timing in result.timings:
            median_ms = f"{timing.median_ms:9.3f}" if timing.median_ms is not None else f"{'n/a':>9}"
            lines.append(
                f"{timing.backend:<19}  {timing.status:<21}  {median_ms}  {timing.content_chars:5d}  {timing.description}"
            )

    lines.append("")
    lines.append("Notes:")
    lines.append("- live comparison fetches each page once, then benchmarks extractors on the same HTML")
    lines.append("- this isolates extractor speed from network jitter")
    return "\n".join(lines)


def format_throughput_report(results: list[ThroughputBenchmarkResult]) -> str:
    lines = []
    lines.append("Weblens throughput benchmark report")
    lines.append("")
    lines.append("batch                 status           urls  concurrency  serial_ms  batch_ms  speedup  urls_per_sec  chars")
    lines.append("--------------------  ---------------  ----  -----------  ---------  --------  -------  ------------  -----")
    for result in results:
        lines.append(
            f"{result.name:<20}  {result.status:<15}  {result.url_count:4d}  {result.concurrency:11d}  "
            f"{result.serial_ms:9.3f}  {result.parallel_ms:8.3f}  {result.speedup:7.2f}x  "
            f"{result.urls_per_second:12.2f}  {result.content_chars:5d}"
        )

    lines.append("")
    lines.append("Notes:")
    lines.append("- throughput mode benchmarks fetch_many() directly against the same live URL batch")
    lines.append("- serial_ms uses concurrency=1, while batch_ms uses the requested concurrency")
    lines.append("- live throughput includes real network time and is noisier than local extraction benchmarks")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="weblens-bench")
    parser.add_argument("--iterations", type=int, default=25)
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--live-only", action="store_true")
    parser.add_argument("--throughput", action="store_true")
    parser.add_argument("--throughput-only", action="store_true")
    parser.add_argument("--compare", action="store_true")
    parser.add_argument("--compare-only", action="store_true")
    parser.add_argument("--backend", action="append", default=[])
    parser.add_argument("--url", action="append", default=[])
    parser.add_argument("--url-file")
    parser.add_argument("--proxy")
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--render-js", action="store_true")
    parser.add_argument("--render-wait", type=float, default=0.75)
    parser.add_argument("--render-timeout", type=float)
    parser.add_argument("--browser-executable")
    args = parser.parse_args(argv)

    if args.iterations <= 0:
        parser.error("--iterations must be greater than zero")
    if args.warmup < 0:
        parser.error("--warmup cannot be negative")
    if args.timeout <= 0:
        parser.error("--timeout must be greater than zero")
    if args.concurrency <= 0:
        parser.error("--concurrency must be greater than zero")
    if args.live_only and not args.live:
        args.live = True
    if args.throughput_only and not args.throughput:
        args.throughput = True
    if args.compare_only and not args.compare:
        args.compare = True
    if args.url or args.url_file:
        args.live = True
    if args.backend:
        args.compare = True
    if args.throughput:
        args.live = True

    try:
        sections = []
        if not args.live_only and not args.compare_only and not args.throughput_only:
            sections.append(format_report(run_suite(iterations=args.iterations, warmup=args.warmup)))
        if args.compare and not args.live_only and not args.throughput_only:
            sections.append(
                format_comparison_report(
                    run_comparison_suite(
                        iterations=args.iterations,
                        warmup=args.warmup,
                        backend_names=args.backend,
                    )
                )
            )
        if args.live:
            if not args.compare_only and not args.throughput_only:
                sections.append(
                    format_live_report(
                        run_live_suite(
                            iterations=args.iterations,
                            warmup=args.warmup,
                            urls=args.url,
                            url_file=args.url_file,
                            proxy=args.proxy,
                            timeout=args.timeout,
                        )
                    )
                )
            if args.compare and not args.throughput_only:
                sections.append(
                    format_live_comparison_report(
                        run_live_comparison_suite(
                            iterations=args.iterations,
                            warmup=args.warmup,
                            urls=args.url,
                            url_file=args.url_file,
                            proxy=args.proxy,
                            timeout=args.timeout,
                            backend_names=args.backend,
                        )
                    )
                )
            if args.throughput:
                sections.append(
                    format_throughput_report(
                        run_live_throughput_suite(
                            iterations=args.iterations,
                            warmup=args.warmup,
                            urls=args.url,
                            url_file=args.url_file,
                            proxy=args.proxy,
                            timeout=args.timeout,
                            concurrency=args.concurrency,
                            render_js=args.render_js,
                            render_wait=args.render_wait,
                            render_timeout=args.render_timeout,
                            browser_executable=args.browser_executable,
                        )
                    )
                )
    except ValueError as exc:
        parser.error(str(exc))

    print("\n\n".join(sections))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
