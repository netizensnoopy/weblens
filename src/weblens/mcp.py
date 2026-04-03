from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from typing import Any

from .core import fetch
from .errors import (
    AuthenticationError,
    BlockedError,
    ExtractionError,
    JavaScriptRequiredError,
    NetworkError,
    WeblensError,
)


SERVER_INFO = {"name": "weblens", "version": "0.1.0"}
PROTOCOL_VERSION = "2024-11-05"


@dataclass
class MCPError(Exception):
    code: int
    message: str
    data: dict[str, Any] | None = None


def tool_definition() -> dict[str, Any]:
    return {
        "name": "fetch",
        "description": "Fetch a live web page and return readable Markdown.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "cookies": {
                    "type": "object",
                    "additionalProperties": {"type": "string"},
                },
                "headers": {
                    "type": "object",
                    "additionalProperties": {"type": "string"},
                },
                "proxy": {"type": "string"},
                "timeout": {"type": "number", "default": 20.0},
                "render_js": {"type": "boolean", "default": False},
                "render_wait": {"type": "number", "default": 0.75},
                "render_timeout": {"type": "number"},
                "render_scroll": {"type": "integer", "default": 0},
                "render_scroll_to_bottom": {"type": "boolean", "default": False},
                "browser_executable": {"type": "string"},
            },
            "required": ["url"],
            "additionalProperties": False,
        },
    }


def _map_weblens_error(exc: WeblensError) -> MCPError:
    if isinstance(exc, AuthenticationError):
        code = -32001
    elif isinstance(exc, BlockedError):
        code = -32002
    elif isinstance(exc, JavaScriptRequiredError):
        code = -32003
    elif isinstance(exc, ExtractionError):
        code = -32004
    elif isinstance(exc, NetworkError):
        code = -32005
    else:
        code = -32000

    return MCPError(
        code=code,
        message=str(exc),
        data={"type": exc.__class__.__name__, "detail": str(exc)},
    )


def handle_message(message: dict[str, Any]) -> dict[str, Any] | None:
    method = message.get("method")
    params = message.get("params", {})
    request_id = message.get("id")

    if method == "notifications/initialized":
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": request_id, "result": {}}

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {"tools": [tool_definition()]},
        }

    if method == "tools/call":
        try:
            result = _handle_tool_call(params)
        except MCPError as exc:
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "data": exc.data or {},
                },
            }

        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {
            "code": -32601,
            "message": f"method not found: {method}",
        },
    }


def _handle_tool_call(params: dict[str, Any]) -> dict[str, Any]:
    name = params.get("name")
    if name != "fetch":
        raise MCPError(code=-32602, message=f"unknown tool: {name}")

    arguments = params.get("arguments", {})
    url = arguments.get("url")
    if not isinstance(url, str) or not url.strip():
        raise MCPError(code=-32602, message="tool argument 'url' is required")

    try:
        markdown = fetch(
            url,
            cookies=arguments.get("cookies"),
            headers=arguments.get("headers"),
            proxy=arguments.get("proxy"),
            timeout=arguments.get("timeout", 20.0),
            render_js=arguments.get("render_js", False),
            render_wait=arguments.get("render_wait", 0.75),
            render_timeout=arguments.get("render_timeout"),
            render_scroll=arguments.get("render_scroll", 0),
            render_scroll_to_bottom=arguments.get("render_scroll_to_bottom", False),
            browser_executable=arguments.get("browser_executable"),
        )
    except WeblensError as exc:
        raise _map_weblens_error(exc) from exc

    return {
        "content": [{"type": "text", "text": markdown}],
        "structuredContent": {"markdown": markdown},
    }


def _read_message(stdin) -> dict[str, Any] | None:
    headers = {}
    while True:
        line = stdin.buffer.readline()
        if not line:
            return None
        if line in {b"\r\n", b"\n"}:
            break
        decoded = line.decode("utf-8").strip()
        if ":" in decoded:
            key, value = decoded.split(":", 1)
            headers[key.strip().lower()] = value.strip()

    content_length = int(headers.get("content-length", "0"))
    if content_length <= 0:
        return None

    body = stdin.buffer.read(content_length)
    return json.loads(body.decode("utf-8"))


def _write_message(stdout, message: dict[str, Any]) -> None:
    encoded = json.dumps(message).encode("utf-8")
    stdout.buffer.write(f"Content-Length: {len(encoded)}\r\n\r\n".encode("utf-8"))
    stdout.buffer.write(encoded)
    stdout.buffer.flush()


def serve_forever(stdin=None, stdout=None) -> None:
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    while True:
        message = _read_message(stdin)
        if message is None:
            break
        response = handle_message(message)
        if response is not None:
            _write_message(stdout, response)
