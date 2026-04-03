# Weblens

Weblens fetches web pages and turns them into readable Markdown.

It is built for:
- scripts and automation
- LLM and agent pipelines
- CLI use
- MCP tool use

Weblens has two modes:
- fast HTTP fetch for normal pages
- optional Chromium rendering for JavaScript-heavy pages

## What It Does

- Fetches a URL with browser-like HTTP defaults
- Extracts readable text as Markdown
- Supports cookies, headers, proxies, and timeouts
- Can batch requests with `fetch_many()`
- Can cache validator-based responses with `PageCache`
- Can run as a CLI or MCP server
- Can benchmark extraction and throughput

## Install

Install from this repo:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -U pip
pip install -e .
```

Optional extras:

```bash
pip install -e ".[speed]"
pip install -e ".[render]"
pip install -e ".[bench-compare]"
```

What they do:
- `speed`: enables `selectolax` for a faster primary extractor
- `render`: enables JavaScript rendering with `nodriver`
- `bench-compare`: enables extra benchmark backends like BeautifulSoup

## Quick Start

CLI:

```bash
weblens https://www.wikipedia.org/
```

Python:

```python
import weblens

markdown = weblens.fetch("https://www.wikipedia.org/")
print(markdown)
```

## When To Use `--render-js`

Use render mode when:
- the site is a JavaScript app
- the fast path returns `JavaScriptRequiredError`
- the site blocks the raw fetch path but works in a real Chromium session

Example:

```bash
weblens https://www.spotify.com/ --render-js --browser-executable "$WEBLENS_CHROME"
```

## Chromium Setup For Render Mode

Weblens does not bundle Chromium. For render mode, install a Chromium-based browser or point Weblens at one.

If you downloaded Chrome for Testing, you can use it directly:

```bash
export WEBLENS_CHROME=/path/to/chrome
weblens https://open.spotify.com/ --render-js --browser-executable "$WEBLENS_CHROME"
```

## CLI Usage

Basic:

```bash
weblens https://example.com
```

With cookies, headers, proxy, and timeout:

```bash
weblens https://example.com \
  --cookie session=abc123 \
  --header "Accept-Language: en-US" \
  --proxy http://127.0.0.1:8080 \
  --timeout 15
```

Render mode:

```bash
weblens https://example.com/app \
  --render-js \
  --render-wait 2 \
  --render-scroll 3 \
  --browser-executable "$WEBLENS_CHROME"
```

Render mode with bounded scroll-to-bottom:

```bash
weblens https://example.com/long-page \
  --render-js \
  --render-scroll-to-bottom \
  --browser-executable "$WEBLENS_CHROME"
```

Render debug mode:

```bash
weblens https://example.com/app \
  --render-js \
  --browser-executable "$WEBLENS_CHROME" \
  --debug-render \
  --debug-render-html /tmp/page.html
```

Run as MCP:

```bash
weblens --mcp
```

## Python Usage

Simple fetch:

```python
import weblens

markdown = weblens.fetch("https://example.com")
```

With render mode:

```python
import weblens

markdown = weblens.fetch(
    "https://example.com/app",
    render_js=True,
    browser_executable="/path/to/chrome",
    render_wait=2.0,
    render_scroll=3,
)
```

With bounded scroll-to-bottom:

```python
import weblens

markdown = weblens.fetch(
    "https://example.com/long-page",
    render_js=True,
    browser_executable="/path/to/chrome",
    render_scroll_to_bottom=True,
)
```

Use `render_scroll` when you want a bounded amount of additional content from a lazy-loaded page or feed. Use `render_scroll_to_bottom` for long but finite pages where a real bottom usually exists. Bottom mode is still bounded and is not intended for infinite feeds.

Batch fetch:

```python
import weblens

results = weblens.fetch_many(
    [
        "https://www.wikipedia.org/",
        "https://docs.python.org/3/",
        "https://news.ycombinator.com/",
    ],
    concurrency=4,
)
```

Cache repeated requests:

```python
import weblens

cache = weblens.PageCache()

first = weblens.fetch("https://docs.python.org/3/", cache=cache)
second = weblens.fetch("https://docs.python.org/3/", cache=cache)
```

## Errors

Weblens raises typed errors:

- `NetworkError`
- `BlockedError`
- `AuthenticationError`
- `JavaScriptRequiredError`
- `ExtractionError`

In render mode, if the browser succeeds but the final page still has no useful readable content, Weblens raises `ExtractionError`.

## Benchmarks

Local extractor benchmarks:

```bash
weblens-bench
weblens-bench --iterations 20 --warmup 5
```

Live benchmarks:

```bash
weblens-bench --live-only \
  --url https://www.wikipedia.org/ \
  --url https://docs.python.org/3/
```

Comparison benchmarks:

```bash
weblens-bench --compare-only
weblens-bench --live-only --compare --url https://www.wikipedia.org/
```

Throughput benchmarks:

```bash
weblens-bench --throughput-only \
  --url https://www.wikipedia.org/ \
  --url https://docs.python.org/3/
```

## Current Status

Weblens is already useful as a real tool, but it is still a `0.x` project.

Strong today:
- fast text extraction
- good CLI and Python ergonomics
- useful render mode for harder sites
- benchmark tooling

Still improving:
- broader hard-site compatibility
- render-mode polish
- more production polish before a `1.0` release

## More Docs

- [Usage And Use Cases](docs/USAGE.md)
