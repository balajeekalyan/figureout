"""Adapter over MCP servers, using only their public tool APIs.

Supported servers:
- ``mcp.server.fastmcp.FastMCP`` (official MCP SDK): ``list_tools()`` / ``call_tool()``
- ``fastmcp.FastMCP`` 3.x: ``list_tools()`` / ``call_tool()``
- ``fastmcp.FastMCP`` 2.x: ``get_tools()`` / ``Tool.run()``
"""

import inspect
import json
from typing import Any


async def _maybe_await(value):
    return await value if inspect.isawaitable(value) else value


def _block_to_text(block) -> str:
    text = getattr(block, "text", None)
    if text is not None:
        return text
    if hasattr(block, "model_dump"):
        return json.dumps(block.model_dump(mode="json"))
    return str(block)


def _content_to_text(content) -> str:
    """Flatten MCP content blocks into one string.

    mcp FastMCP returns a list as one block per item, so several JSON blocks
    are joined back into a JSON array.
    """
    texts = [_block_to_text(b) for b in content or []]
    if len(texts) > 1:
        try:
            return json.dumps([json.loads(t) for t in texts])
        except (json.JSONDecodeError, TypeError):
            pass
    return "\n".join(texts)


def _is_wrapped_schema(schema) -> bool:
    """Whether a tool's output schema wraps a non-object return value as {"result": ...}."""
    if not isinstance(schema, dict):
        return False
    if schema.get("x-fastmcp-wrap-result"):
        return True
    # mcp FastMCP: {"title": "<tool>Output", "properties": {"result": ...}}
    props = schema.get("properties")
    return isinstance(props, dict) and set(props) == {"result"} and str(schema.get("title", "")).endswith("Output")


def _structured_to_text(structured, wrapped: bool) -> str:
    if wrapped and isinstance(structured, dict) and "result" in structured:
        structured = structured["result"]
    if isinstance(structured, str):
        return structured
    return json.dumps(structured, default=str)


def _result_to_text(result, wrapped: bool) -> str:
    """Normalize the different call_tool return shapes into a string, preferring structured output."""
    # mcp FastMCP with structured output: (content_blocks, structured_dict)
    if isinstance(result, tuple) and len(result) == 2:
        content, structured = result
        if structured is not None:
            return _structured_to_text(structured, wrapped)
        return _content_to_text(content)
    # fastmcp ToolResult / mcp CallToolResult
    if hasattr(result, "content"):
        if getattr(result, "is_error", None) or getattr(result, "isError", None):
            raise RuntimeError(_content_to_text(result.content) or "tool returned an error")
        structured = getattr(result, "structured_content", None)
        if structured is None:
            structured = getattr(result, "structuredContent", None)
        if structured is not None:
            meta = getattr(result, "meta", None) or {}
            wrap_meta = isinstance(meta, dict) and (meta.get("fastmcp") or {}).get("wrap_result")
            return _structured_to_text(structured, wrapped or bool(wrap_meta))
        return _content_to_text(result.content)
    if isinstance(result, str):
        return result
    if isinstance(result, list):
        return _content_to_text(result)
    return json.dumps(result, default=str)


class MCPToolAdapter:
    def __init__(self, server):
        self._server = server
        if hasattr(server, "list_tools") and hasattr(server, "call_tool"):
            self._style = "list_call"
        elif hasattr(server, "get_tools"):
            self._style = "get_tools"
        else:
            raise TypeError(
                f"Unsupported mcp_server of type {type(server).__name__}: expected a FastMCP server "
                "(from mcp.server.fastmcp or fastmcp) with list_tools()/call_tool() or get_tools()."
            )
        self._wrapped: set[str] = set()

    async def list_tools(self) -> list[dict[str, Any]]:
        """Return tools as [{"name", "description", "inputSchema"}]."""
        if self._style == "list_call":
            tools = await _maybe_await(self._server.list_tools())
        else:
            tools = (await _maybe_await(self._server.get_tools())).values()
        self._wrapped = {
            t.name for t in tools
            if _is_wrapped_schema(getattr(t, "outputSchema", None) or getattr(t, "output_schema", None))
        }
        return [
            {
                "name": t.name,
                "description": t.description or "",
                "inputSchema": getattr(t, "inputSchema", None) or getattr(t, "parameters", None) or {"type": "object", "properties": {}},
            }
            for t in tools
        ]

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> str:
        """Call a tool and return its output as a string."""
        if self._style == "list_call":
            result = await _maybe_await(self._server.call_tool(name, arguments))
        else:
            tools = await _maybe_await(self._server.get_tools())
            if name not in tools:
                raise KeyError(f"Unknown tool: {name}")
            result = await _maybe_await(tools[name].run(arguments))
        return _result_to_text(result, name in self._wrapped)
