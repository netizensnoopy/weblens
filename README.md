<p align="center">
  <img src="docs/assets/weblensfullcrop.png" alt="Weblens" width="720">
</p>

<p align="center">
  <a href="docs/USAGE.md#install"><img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white"></a>
  <a href="docs/USAGE.md#what-weblens-is-good-at"><img alt="Markdown output" src="https://img.shields.io/badge/output-markdown-444444"></a>
  <a href="docs/USAGE.md#render-mode"><img alt="Optional Chromium rendering" src="https://img.shields.io/badge/render-optional%20chromium-555555"></a>
  <a href="docs/USAGE.md"><img alt="CLI Python MCP" src="https://img.shields.io/badge/interfaces-cli%20%7C%20python%20%7C%20mcp-666666"></a>
  <a href="https://www.tensorblock.co/mcp/servers/github-netizensnoopy-weblens-bee59ded"><img src="https://mcp-index.tensorblock.co/v1/servers/github-netizensnoopy-weblens-bee59ded/badge.svg" alt="Indexed on TensorBlock MCP Index" /></a>
</p>

<p align="center">
  Weblens reads the web and turns pages into readable Markdown.
</p>

<p align="center">
  Built for the terminal, scripts, automation, MCP tools, and AI workflows.
</p>

<p align="center">
  <a href="docs/USAGE.md">Documentation</a> •
  <a href="docs/USAGE.md#cli">CLI</a> •
  <a href="docs/USAGE.md#python">Python</a> •
  <a href="docs/USAGE.md#render-mode">Render Mode</a> •
  <a href="docs/USAGE.md#benchmarks">Benchmarks</a>
</p>

## Why Weblens

Weblens is a read tool for the web.

Use it when you want:
- the useful text from a page
- Markdown instead of DOM noise
- a fast HTTP path first
- optional Chromium rendering when a page really needs it
- one tool that works in the CLI, Python, and MCP

## What It Does

- Fetches a URL with browser-like HTTP defaults
- Extracts readable content as Markdown
- Supports cookies, headers, proxies, and timeouts
- Supports JavaScript rendering with a local Chromium-based browser
- Supports bounded render scrolling for lazy-loaded pages
- Supports ordered concurrent batch fetching with `fetch_many()`
- Supports validator-based caching with `PageCache`
- Supports benchmarking for extraction and throughput

# Starting with Agensi
Weblens also works well using Agensi: https://www.agensi.io/skills/weblens-fetch-any-website-into-a-markdown-file

## Manual Install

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

Basic CLI use:

```bash
weblens https://www.wikipedia.org/
```

Basic Python use:

```python
import weblens

markdown = weblens.fetch("https://www.wikipedia.org/")
print(markdown)
```

Render a JS-heavy page:

```bash
weblens https://www.spotify.com/ \
  --render-js \
  --browser-executable "$WEBLENS_CHROME"
```

Load more of a lazy page:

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

Python render example:

```python
import weblens

markdown = weblens.fetch(
    "https://www.spotify.com/",
    render_js=True,
    browser_executable="/path/to/chrome",
    render_wait=5.0,
    render_scroll_to_bottom=True,
)
```

## Render Mode

Use `--render-js` when:
- the page is a JavaScript app
- the fast path returns `JavaScriptRequiredError`
- the page works in a real browser session but not in raw HTML

Weblens does not bundle Chromium. Point it at a local Chromium-based browser:

```bash
export WEBLENS_CHROME=/path/to/chrome
weblens https://open.spotify.com/ --render-js --browser-executable "$WEBLENS_CHROME"
```

## Documentation

- [Documentation and Examples](docs/USAGE.md)

## Where It Shines

Weblens is especially good for:
- saving articles, docs, and product pages as readable Markdown
- feeding clean web content into LLMs
- building terminal and Python automation around web reading
- using one MCP tool to read the internet
- reading JS-heavy pages only when needed
- batch text collection across many URLs

## Benchmarking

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
