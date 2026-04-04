# Documentation

Weblens reads the web and turns pages into readable Markdown.

This page covers the current CLI, Python, MCP, render, scrolling, and benchmark workflow in one place.

## What Weblens Is Good At

Weblens is best when you want:
- readable text from a page
- Markdown output instead of raw DOM noise
- something lighter than browser automation by default
- a single tool that works as a CLI, Python library, and MCP server

Weblens is not built for:
- full browser automation
- clicking through workflows
- submitting forms
- media playback
- write actions on websites

## Install

From this repo:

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

- `speed`: enables `selectolax` for a faster primary extractor
- `render`: enables JavaScript rendering with `nodriver`
- `bench-compare`: enables extra benchmark backends like BeautifulSoup

## Quick Start

Basic fetch:

```bash
weblens https://www.wikipedia.org/
```

Render a JS-heavy page:

```bash
weblens https://www.spotify.com/ \
  --render-js \
  --browser-executable "$WEBLENS_CHROME"
```

Scroll a little more on a lazy page:

```bash
weblens https://example.com/feed \
  --render-js \
  --render-scroll 3 \
  --browser-executable "$WEBLENS_CHROME"
```

Scroll to the bottom of a long finite page:

```bash
weblens https://example.com/long-page \
  --render-js \
  --render-scroll-to-bottom \
  --browser-executable "$WEBLENS_CHROME"
```

## CLI

Basic fetch:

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

Render a JS-heavy page:

```bash
weblens https://example.com/app \
  --render-js \
  --browser-executable "$WEBLENS_CHROME"
```

Use bounded scrolling on a lazy page:

```bash
weblens https://example.com/feed \
  --render-js \
  --render-scroll 3 \
  --browser-executable "$WEBLENS_CHROME"
```

Scroll to the bottom of a long finite page:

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

## Python

Simple fetch:

```python
import weblens

markdown = weblens.fetch("https://example.com")
```

Render mode:

```python
import weblens

markdown = weblens.fetch(
    "https://example.com/app",
    render_js=True,
    browser_executable="/path/to/chrome",
    render_wait=2.0,
)
```

Render mode with bounded scroll:

```python
import weblens

markdown = weblens.fetch(
    "https://example.com/feed",
    render_js=True,
    browser_executable="/path/to/chrome",
    render_scroll=3,
)
```

Render mode with bounded scroll-to-bottom:

```python
import weblens

markdown = weblens.fetch(
    "https://example.com/long-page",
    render_js=True,
    browser_executable="/path/to/chrome",
    render_scroll_to_bottom=True,
)
```

Use `fetch_many()` for ordered concurrent reads:

```python
import weblens

results = weblens.fetch_many(
    [
        "https://www.wikipedia.org/",
        "https://docs.python.org/3/",
        "https://news.ycombinator.com/",
    ],
    concurrency=8,
)
```

Cache repeated requests:

```python
import weblens

cache = weblens.PageCache()
markdown = weblens.fetch("https://example.com", cache=cache)
```

## Render Mode

Use render mode when:
- the page is a JavaScript app
- the fast path returns `JavaScriptRequiredError`
- the site blocks the raw fetch path but works in a real Chromium session

Weblens does not bundle Chromium. Point it at a local Chromium-based browser:

```bash
export WEBLENS_CHROME=/path/to/chrome
weblens https://open.spotify.com/ --render-js --browser-executable "$WEBLENS_CHROME"
```

### Scrolling

`--render-scroll` is for bounded extra loading on lazy pages or feeds.

`--render-scroll-to-bottom` is for long but finite pages where a true bottom usually exists.

Both modes are bounded. They are meant to load more of the current page, not to crawl or chase infinite timelines forever.

If you are reading something like a feed, start with a small value such as `--render-scroll 3`.

If you are reading something like a long playlist, archive page, or long app view with a real bottom, try `--render-scroll-to-bottom`.

## Errors

Weblens raises typed errors:

- `NetworkError`
- `BlockedError`
- `AuthenticationError`
- `JavaScriptRequiredError`
- `ExtractionError`

If a rendered page still does not produce useful readable content, Weblens raises `ExtractionError`.

## Common Use Cases

- save docs, articles, and product pages as readable Markdown
- feed clean page text into LLMs
- build terminal and Python automation around web reading
- use one MCP tool for page reading
- batch-read lots of URLs
- inspect JS-heavy pages only when needed

## MCP

Run the MCP server:

```bash
weblens --mcp
```

The MCP tool exposes the same main reading controls, including render mode, render wait, browser executable, cookies, headers, and the scrolling options.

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

## Practical Examples

Docs page:

```bash
weblens https://docs.python.org/3/
```

Authenticated read:

```bash
weblens https://example.com/private \
  --cookie session=abc123 \
  --header "X-Account: my-team"
```

Spotify with render mode and bounded bottom scrolling:

```bash
weblens https://www.spotify.com/ \
  --render-js \
  --render-wait 5 \
  --render-scroll-to-bottom \
  --browser-executable "$WEBLENS_CHROME"
```
