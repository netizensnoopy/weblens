# Usage And Use Cases

## Best Fit

Weblens is best when you want:
- readable text from a page
- Markdown output
- something lighter than browser automation by default
- a Python API, CLI, and MCP tool with the same basic behavior

It is not built for:
- full browser automation
- clicking through workflows
- form submission flows
- media playback
- bypassing site protections

## Common Use Cases

### LLM Input Preparation

Use Weblens to fetch a page and turn it into Markdown before sending it into an LLM.

CLI:

```bash
weblens https://docs.python.org/3/
```

Python:

```python
import weblens

markdown = weblens.fetch("https://docs.python.org/3/")
```

### Agent Or MCP Tooling

Run Weblens as an MCP server when you want a local tool for fetching page content.

```bash
weblens --mcp
```

### Batch Scraping For Text

Use `fetch_many()` when you want to collect text from many URLs in parallel.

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

### Repeated Monitoring

Use `PageCache` when you fetch the same URLs repeatedly and want conditional requests.

```python
import weblens

cache = weblens.PageCache()
markdown = weblens.fetch("https://example.com", cache=cache)
```

### JavaScript-Heavy Sites

Use render mode for pages that need a real browser session.

```bash
weblens https://www.spotify.com/ \
  --render-js \
  --browser-executable "$WEBLENS_CHROME"
```

## Recommended Workflow

### 1. Start With The Fast Path

Try the normal fetch first:

```bash
weblens https://example.com
```

If that works, stay on that path. It is faster and simpler.

### 2. Switch To Render Mode Only When Needed

Use render mode if:
- the page is a JS app
- the site fails on the raw path
- the content is visible in a real browser but not in raw HTML

```bash
weblens https://example.com/app \
  --render-js \
  --browser-executable "$WEBLENS_CHROME"
```

### 3. Use Debug Mode On Hard Sites

If render mode still fails, inspect the rendered output:

```bash
weblens https://example.com/app \
  --render-js \
  --browser-executable "$WEBLENS_CHROME" \
  --debug-render \
  --debug-render-html /tmp/page.html
```

This helps you answer:
- what final URL did we land on?
- did the page finish loading?
- how much visible text was there?
- what HTML did Chromium actually render?

### 4. Load More Of The Current Page

If a page lazy-loads content as you move down, Weblens can scroll in bounded render mode.

Use a small bounded step count for feeds or lazy pages:

```bash
weblens https://example.com/feed \
  --render-js \
  --render-scroll 3 \
  --browser-executable "$WEBLENS_CHROME"
```

Use bounded scroll-to-bottom for long but finite pages:

```bash
weblens https://example.com/long-page \
  --render-js \
  --render-scroll-to-bottom \
  --browser-executable "$WEBLENS_CHROME"
```

This is still read-only and bounded. It is meant to load more of the current page, not to crawl or chase infinite timelines forever.

## Practical Examples

### Example: Docs Page

```bash
weblens https://docs.python.org/3/
```

This is the ideal case for Weblens.

### Example: Authenticated Read

```bash
weblens https://example.com/private \
  --cookie session=abc123 \
  --header "X-Account: my-team"
```

### Example: Proxy

```bash
weblens https://example.com \
  --proxy http://127.0.0.1:8080
```

### Example: Spotify With Render Mode

```bash
weblens https://www.spotify.com/ \
  --render-js \
  --render-wait 5 \
  --render-scroll-to-bottom \
  --browser-executable "$WEBLENS_CHROME"
```

### Example: Benchmark A Few Live Sites

```bash
weblens-bench --live-only \
  --url https://www.wikipedia.org/ \
  --url https://docs.python.org/3/ \
  --url https://news.ycombinator.com/
```

## How To Think About Weblens

Weblens is a text-first web fetcher.

That means:
- it optimizes for useful text, not full browser automation
- it tries the cheapest correct path first
- it only uses Chromium when you ask for it
- it returns Markdown so the result is easy to store, diff, and feed into other tools

## Current Limits

- Some sites still need render mode
- Some rendered app pages may still be noisy
- Render mode needs a local Chromium-based browser binary
- Weblens is still pre-`1.0`, so edge-case polish is still ongoing
