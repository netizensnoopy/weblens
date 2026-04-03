from __future__ import annotations

import argparse
from pathlib import Path
import sys

from .core import fetch
from .errors import WeblensError
from .mcp import serve_forever
from .render import RenderDebugInfo


def _parse_key_value(pairs: list[str], option_name: str) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for item in pairs:
        if "=" not in item:
            raise ValueError(f"{option_name} must use key=value format")
        key, value = item.split("=", 1)
        key = key.strip()
        if not key:
            raise ValueError(f"{option_name} key cannot be empty")
        parsed[key] = value.strip()
    return parsed


def _parse_headers(values: list[str]) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for item in values:
        if ":" not in item:
            raise ValueError("--header must use 'Name: Value' format")
        key, value = item.split(":", 1)
        key = key.strip()
        if not key:
            raise ValueError("--header name cannot be empty")
        parsed[key] = value.strip()
    return parsed


def _format_render_debug(info: RenderDebugInfo) -> str:
    lines = [
        "Render debug:",
        f"- requested_url: {info.requested_url or 'n/a'}",
        f"- final_url: {info.final_url or 'n/a'}",
        f"- ready_state: {info.ready_state or 'n/a'}",
        f"- visible_text_length: {info.visible_text_length}",
        f"- html_length: {info.html_length}",
    ]
    if info.requested_scroll_steps or info.scroll_to_bottom or info.completed_scroll_steps or info.scroll_stop_reason:
        lines.append(f"- requested_scroll_steps: {info.requested_scroll_steps}")
        lines.append(f"- scroll_to_bottom: {info.scroll_to_bottom}")
        lines.append(f"- completed_scroll_steps: {info.completed_scroll_steps}")
        lines.append(f"- scroll_stop_reason: {info.scroll_stop_reason or 'n/a'}")
    if info.visible_text_preview:
        lines.append("- visible_text_preview:")
        lines.append(info.visible_text_preview)
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="weblens")
    parser.add_argument("url", nargs="?")
    parser.add_argument("--cookie", action="append", default=[], dest="cookies")
    parser.add_argument("--header", action="append", default=[], dest="headers")
    parser.add_argument("--proxy")
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--render-js", action="store_true")
    parser.add_argument("--render-wait", type=float, default=0.75)
    parser.add_argument("--render-timeout", type=float)
    parser.add_argument("--render-scroll", type=int, default=0)
    parser.add_argument("--render-scroll-to-bottom", action="store_true")
    parser.add_argument("--browser-executable")
    parser.add_argument("--debug-render", action="store_true")
    parser.add_argument("--debug-render-html")
    parser.add_argument("--mcp", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.mcp:
        serve_forever()
        return 0

    if not args.url:
        parser.error("the following arguments are required: url")

    render_debug = RenderDebugInfo() if (args.debug_render or args.debug_render_html) else None
    try:
        cookies = _parse_key_value(args.cookies, "--cookie")
        headers = _parse_headers(args.headers)
        markdown = fetch(
            args.url,
            cookies=cookies or None,
            headers=headers or None,
            proxy=args.proxy,
            timeout=args.timeout,
            render_js=args.render_js,
            render_wait=args.render_wait,
            render_timeout=args.render_timeout,
            render_scroll=args.render_scroll,
            render_scroll_to_bottom=args.render_scroll_to_bottom,
            browser_executable=args.browser_executable,
            render_debug=render_debug,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except WeblensError as exc:
        if render_debug is not None and render_debug.final_url:
            print(_format_render_debug(render_debug), file=sys.stderr)
            if args.debug_render_html and render_debug.rendered_html:
                Path(args.debug_render_html).write_text(render_debug.rendered_html, encoding="utf-8")
                print(f"saved rendered html to {args.debug_render_html}", file=sys.stderr)
        print(f"{exc.__class__.__name__}: {exc}", file=sys.stderr)
        return 1

    if render_debug is not None and render_debug.final_url:
        print(_format_render_debug(render_debug), file=sys.stderr)
        if args.debug_render_html and render_debug.rendered_html:
            Path(args.debug_render_html).write_text(render_debug.rendered_html, encoding="utf-8")
            print(f"saved rendered html to {args.debug_render_html}", file=sys.stderr)

    print(markdown)
    return 0
