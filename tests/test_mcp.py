from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from weblens.errors import BlockedError
from weblens.mcp import handle_message, tool_definition


class MCPTests(unittest.TestCase):
    def test_tool_definition_matches_contract(self) -> None:
        tool = tool_definition()

        self.assertEqual(tool["name"], "fetch")
        self.assertEqual(tool["inputSchema"]["required"], ["url"])
        self.assertIn("cookies", tool["inputSchema"]["properties"])
        self.assertIn("headers", tool["inputSchema"]["properties"])
        self.assertIn("proxy", tool["inputSchema"]["properties"])
        self.assertIn("timeout", tool["inputSchema"]["properties"])
        self.assertIn("render_js", tool["inputSchema"]["properties"])
        self.assertIn("render_wait", tool["inputSchema"]["properties"])
        self.assertIn("render_timeout", tool["inputSchema"]["properties"])
        self.assertIn("render_scroll", tool["inputSchema"]["properties"])
        self.assertIn("render_scroll_to_bottom", tool["inputSchema"]["properties"])
        self.assertIn("browser_executable", tool["inputSchema"]["properties"])

    def test_tools_call_returns_markdown_content(self) -> None:
        with patch("weblens.mcp.fetch", return_value="# Result"):
            response = handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "fetch", "arguments": {"url": "https://example.com"}},
                }
            )

        self.assertEqual(response["result"]["content"][0]["text"], "# Result")
        self.assertEqual(response["result"]["structuredContent"]["markdown"], "# Result")

    def test_tools_call_passes_render_arguments(self) -> None:
        with patch("weblens.mcp.fetch", return_value="# Result") as mocked_fetch:
            handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "fetch",
                        "arguments": {
                            "url": "https://example.com",
                            "render_js": True,
                            "render_wait": 1.25,
                            "render_timeout": 10.0,
                            "render_scroll": 3,
                            "render_scroll_to_bottom": True,
                            "browser_executable": "/tmp/chrome",
                        },
                    },
                }
            )

        mocked_fetch.assert_called_once_with(
            "https://example.com",
            cookies=None,
            headers=None,
            proxy=None,
            timeout=20.0,
            render_js=True,
            render_wait=1.25,
            render_timeout=10.0,
            render_scroll=3,
            render_scroll_to_bottom=True,
            browser_executable="/tmp/chrome",
        )

    def test_tools_call_surfaces_structured_error(self) -> None:
        with patch("weblens.mcp.fetch", side_effect=BlockedError("request blocked")):
            response = handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "fetch", "arguments": {"url": "https://example.com"}},
                }
            )

        self.assertEqual(response["error"]["code"], -32002)
        self.assertEqual(response["error"]["data"]["type"], "BlockedError")
        self.assertIn("request blocked", response["error"]["message"])
