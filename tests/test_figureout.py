import asyncio
import json
import os
import sys
import types
from unittest.mock import patch, MagicMock, AsyncMock

import pytest

import figureout
from figureout import RoleDefinition
from figureout.exceptions import LLMError
from figureout.llm import LLM, build_tool_result_messages
from figureout.engine import FigureOut, classify_role


# Minimal role set used across tests
ROLES = {
    "discovery": RoleDefinition(
        prompt="You are a discovery agent.",
        schema='{"results": [{"id": int, "name": str}], "summary": str}',
        guideline="finding things, searching, discovering",
    ),
    "off_topic": RoleDefinition(
        prompt="Politely decline off-topic queries.",
        schema='{"message": str}',
        guideline="anything unrelated",
    ),
}


def _make_mcp_server():
    """A real mcp FastMCP server with one sync tool; returns (server, recorded calls)."""
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("test")
    calls = []

    @server.tool()
    def get_results(query: str) -> list[dict]:
        """Search for results"""
        calls.append({"query": query})
        return [{"id": 1, "name": "Thing"}]

    return server, calls


def _tool_call_then_final():
    tool_call = {
        "text": "",
        "input_tokens": 10,
        "output_tokens": 5,
        "tool_calls": [{"id": "call_1", "name": "get_results", "arguments": {"query": "test"}}],
        "assistant_message": {"role": "assistant", "content": None},
    }
    final = {
        "text": json.dumps({"results": [{"id": 1, "name": "Thing"}], "summary": "Found it"}),
        "input_tokens": 20,
        "output_tokens": 15,
        "tool_calls": [],
        "assistant_message": {"role": "assistant", "content": "{}"},
    }
    return [tool_call, final]


def _tool_message_content(mock_chat) -> str:
    """The tool output that was sent back to the LLM on the second call."""
    messages = mock_chat.call_args_list[1].args[0]
    return json.dumps(messages, default=str)


def test_version():
    assert figureout.__version__ == "0.2.0"


@patch("figureout.engine.get_llm_client")
def test_booking_concierge_init_defaults(mock_get_llm):
    mock_get_llm.return_value = MagicMock()
    pkg = FigureOut(roles=ROLES)
    assert pkg.llm == LLM.OPENAI
    assert pkg.verbose is False
    assert pkg.llm_version is None
    assert pkg.max_retries == 2


@patch("figureout.engine.get_llm_client")
def test_booking_concierge_init_with_llm(mock_get_llm):
    mock_get_llm.return_value = MagicMock()
    pkg = FigureOut(llm=LLM.CLAUDE, roles=ROLES)
    assert pkg.llm == LLM.CLAUDE
    assert mock_get_llm.call_count == 2


@patch("figureout.engine.get_llm_client")
def test_booking_concierge_init_with_llm_string(mock_get_llm):
    mock_get_llm.return_value = MagicMock()
    pkg = FigureOut(llm="gemini", roles=ROLES)
    assert pkg.llm == LLM.GEMINI


@patch("figureout.engine.get_llm_client")
def test_booking_concierge_init_verbose(mock_get_llm):
    mock_get_llm.return_value = MagicMock()
    pkg = FigureOut(verbose=True, roles=ROLES)
    assert pkg.verbose is True


@patch("figureout.engine.get_llm_client")
def test_booking_concierge_env_llm(mock_get_llm):
    mock_get_llm.return_value = MagicMock()
    with patch.dict(os.environ, {"FIGUREOUT_LLM": "claude"}):
        pkg = FigureOut(roles=ROLES)
    assert pkg.llm == LLM.CLAUDE


@patch("figureout.engine.get_llm_client")
def test_booking_concierge_env_verbose(mock_get_llm):
    mock_get_llm.return_value = MagicMock()
    with patch.dict(os.environ, {"FIGUREOUT_VERBOSE": "true"}):
        pkg = FigureOut(roles=ROLES)
    assert pkg.verbose is True


@patch("figureout.engine.get_llm_client")
def test_booking_concierge_constructor_overrides_env(mock_get_llm):
    mock_get_llm.return_value = MagicMock()
    with patch.dict(os.environ, {"FIGUREOUT_LLM": "claude"}):
        pkg = FigureOut(llm=LLM.GEMINI, roles=ROLES)
    assert pkg.llm == LLM.GEMINI


@patch("figureout.engine.get_llm_client")
def test_booking_concierge_env_llm_version(mock_get_llm):
    mock_get_llm.return_value = MagicMock()
    with patch.dict(os.environ, {"FIGUREOUT_LLM_VERSION": "gpt-4o"}):
        pkg = FigureOut(roles=ROLES)
    assert pkg.llm_version == "gpt-4o"


@patch("figureout.engine.get_llm_client")
def test_booking_concierge_no_roles_raises(mock_get_llm):
    mock_get_llm.return_value = MagicMock()
    env = {k: v for k, v in os.environ.items() if k != "FIGUREOUT_ROLES"}
    with patch.dict(os.environ, env, clear=True):
        try:
            FigureOut()
            assert False, "Expected ValueError"
        except ValueError as e:
            assert "roles" in str(e).lower()


def test_classify_role():
    mock_chat = AsyncMock(return_value={
        "text": json.dumps({"roles": ["discovery"]}),
        "input_tokens": 10,
        "output_tokens": 5,
        "tools_used": [],
    })
    prompt = "You are a classifier."
    valid = {"discovery", "off_topic"}
    result = asyncio.run(classify_role(mock_chat, "find something", prompt, valid))
    assert result == ["discovery"]


def test_classify_role_filters_unknown():
    mock_chat = AsyncMock(return_value={
        "text": json.dumps({"roles": ["discovery", "nonexistent_role"]}),
        "input_tokens": 10,
        "output_tokens": 5,
        "tools_used": [],
    })
    prompt = "You are a classifier."
    valid = {"discovery", "off_topic"}
    result = asyncio.run(classify_role(mock_chat, "find something", prompt, valid))
    assert result == ["discovery"]


@patch("figureout.engine.get_llm_client")
def test_booking_concierge_init_max_retries(mock_get_llm):
    mock_get_llm.return_value = MagicMock()
    pkg = FigureOut(max_retries=5, roles=ROLES)
    assert pkg.max_retries == 5
    assert mock_get_llm.call_count == 2


@patch("figureout.engine.get_llm_client")
def test_booking_concierge_env_max_retries(mock_get_llm):
    mock_get_llm.return_value = MagicMock()
    with patch.dict(os.environ, {"FIGUREOUT_MAX_RETRIES": "3"}):
        pkg = FigureOut(roles=ROLES)
    assert pkg.max_retries == 3


@patch("figureout.engine.get_llm_client")
def test_run_all_roles_fail_returns_error_dict(mock_get_llm):
    mock_chat = AsyncMock(side_effect=Exception("LLM unavailable"))
    mock_get_llm.return_value = mock_chat
    pkg = FigureOut(roles=ROLES)

    result = asyncio.run(pkg.run("find something", role="discovery"))
    assert "error" in result
    assert result["error"] == "All role executions failed."
    assert "roles_attempted" in result
    assert "discovery" in result["roles_attempted"]


@patch("figureout.engine.get_llm_client")
def test_booking_concierge_init_lite_override(mock_get_llm):
    mock_get_llm.return_value = MagicMock()
    pkg = FigureOut(lite_llm_version="my-custom-model", roles=ROLES)
    assert pkg.lite_llm_version == "my-custom-model"
    mock_get_llm.assert_any_call(LLM.OPENAI, api_key=None, llm_version="my-custom-model", max_output_tokens=16384, max_retries=2, timeout=120.0, reasoning_effort=None)


@patch("figureout.engine.get_llm_client")
def test_booking_concierge_env_lite_llm_version(mock_get_llm):
    mock_get_llm.return_value = MagicMock()
    with patch.dict(os.environ, {"FIGUREOUT_LITE_LLM_VERSION": "gpt-4.1-nano"}):
        pkg = FigureOut(roles=ROLES)
    assert pkg.lite_llm_version == "gpt-4.1-nano"


@patch("figureout.engine.get_llm_client")
def test_response_cache_hit(mock_get_llm):
    mock_classify_chat = AsyncMock(return_value={
        "text": json.dumps({"roles": ["discovery"]}),
        "input_tokens": 10,
        "output_tokens": 5,
        "tools_used": [],
    })
    mock_main_chat = AsyncMock(return_value={
        "text": json.dumps({"results": [], "summary": "No results"}),
        "input_tokens": 20,
        "output_tokens": 10,
        "tools_used": [],
        "tool_calls": [],
        "assistant_message": {"role": "assistant", "content": "{}"},
    })
    mock_get_llm.side_effect = [mock_main_chat, mock_classify_chat]
    pkg = FigureOut(roles=ROLES)
    pkg.chat_lite = mock_classify_chat
    pkg.chat = mock_main_chat
    pkg._response_cache.clear()

    asyncio.run(pkg.run("find something"))
    assert mock_classify_chat.call_count == 1
    assert mock_main_chat.call_count == 1
    asyncio.run(pkg.run("find something"))
    assert mock_classify_chat.call_count == 1  # classification skipped
    assert mock_main_chat.call_count == 1      # LLM call skipped
    pkg._response_cache.clear()


@patch("figureout.engine.get_llm_client")
def test_response_cache_miss(mock_get_llm):
    mock_classify_chat = AsyncMock(return_value={
        "text": json.dumps({"roles": ["discovery"]}),
        "input_tokens": 10,
        "output_tokens": 5,
        "tools_used": [],
    })
    mock_main_chat = AsyncMock(return_value={
        "text": json.dumps({"results": [], "summary": "No results"}),
        "input_tokens": 20,
        "output_tokens": 10,
        "tools_used": [],
        "tool_calls": [],
        "assistant_message": {"role": "assistant", "content": "{}"},
    })
    mock_get_llm.side_effect = [mock_main_chat, mock_classify_chat]
    pkg = FigureOut(roles=ROLES)
    pkg.chat_lite = mock_classify_chat
    pkg.chat = mock_main_chat
    pkg._response_cache.clear()

    asyncio.run(pkg.run("find something"))
    assert mock_classify_chat.call_count == 1
    asyncio.run(pkg.run("find something else"))
    assert mock_classify_chat.call_count == 2  # cache miss
    pkg._response_cache.clear()


@patch("figureout.engine.get_llm_client")
def test_native_tool_calling_loop(mock_get_llm):
    """Test that native tool calling executes tools and loops back to LLM."""
    tool_call_response = {
        "text": "",
        "input_tokens": 10,
        "output_tokens": 5,
        "tools_used": ["get_results"],
        "tool_calls": [
            {"id": "call_1", "name": "get_results", "arguments": {"query": "test"}},
        ],
        "assistant_message": {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {"id": "call_1", "type": "function", "function": {"name": "get_results", "arguments": '{"query": "test"}'}}
            ],
        },
    }
    final_response = {
        "text": json.dumps({"results": [{"id": 1, "name": "Thing"}], "summary": "Found it"}),
        "input_tokens": 20,
        "output_tokens": 15,
        "tools_used": [],
        "tool_calls": [],
        "assistant_message": {"role": "assistant", "content": "{}"},
    }
    mock_chat = AsyncMock(side_effect=[tool_call_response, final_response])
    mock_get_llm.return_value = mock_chat

    mock_server, tool_calls = _make_mcp_server()

    pkg = FigureOut(mcp_server=mock_server, roles=ROLES)

    result = asyncio.run(pkg.run("find something", role="discovery"))
    assert "results" in result
    assert mock_chat.call_count == 2
    assert tool_calls == [{"query": "test"}]


@patch("figureout.engine.get_llm_client")
def test_no_tools_no_loop(mock_get_llm):
    """Test that without tools, no tool execution happens."""
    final_response = {
        "text": json.dumps({"results": [], "summary": "No results"}),
        "input_tokens": 20,
        "output_tokens": 10,
        "tools_used": [],
        "tool_calls": [],
        "assistant_message": {"role": "assistant", "content": "{}"},
    }
    mock_chat = AsyncMock(return_value=final_response)
    mock_get_llm.return_value = mock_chat

    pkg = FigureOut(roles=ROLES)
    result = asyncio.run(pkg.run("find something", role="discovery"))
    assert "results" in result
    assert mock_chat.call_count == 1


@patch("figureout.engine.get_llm_client")
def test_json_mode_passed_to_chat(mock_get_llm):
    """Test that json_mode=True is passed to the chat callable."""
    final_response = {
        "text": json.dumps({"results": [], "summary": "No results"}),
        "input_tokens": 20,
        "output_tokens": 10,
        "tools_used": [],
        "tool_calls": [],
        "assistant_message": {"role": "assistant", "content": "{}"},
    }
    mock_chat = AsyncMock(return_value=final_response)
    mock_get_llm.return_value = mock_chat

    pkg = FigureOut(roles=ROLES)
    asyncio.run(pkg.run("find something", role="discovery"))

    assert mock_chat.call_count == 1
    _, kwargs = mock_chat.call_args
    assert kwargs.get("json_mode") is True


@patch("figureout.engine.get_llm_client")
def test_interpret_tool_response_default_none(mock_get_llm):
    mock_get_llm.return_value = MagicMock()
    pkg = FigureOut(roles=ROLES)
    assert pkg.interpret_tool_response is None


@patch("figureout.engine.get_llm_client")
def test_interpret_tool_response_constructor_true(mock_get_llm):
    mock_get_llm.return_value = MagicMock()
    pkg = FigureOut(interpret_tool_response=True, roles=ROLES)
    assert pkg.interpret_tool_response is True


@patch("figureout.engine.get_llm_client")
def test_interpret_tool_response_constructor_false(mock_get_llm):
    mock_get_llm.return_value = MagicMock()
    pkg = FigureOut(interpret_tool_response=False, roles=ROLES)
    assert pkg.interpret_tool_response is False


@patch("figureout.engine.get_llm_client")
def test_interpret_tool_response_env(mock_get_llm):
    mock_get_llm.return_value = MagicMock()
    with patch.dict(os.environ, {"FIGUREOUT_INTERPRET_TOOL_RESPONSE": "false"}):
        pkg = FigureOut(roles=ROLES)
    assert pkg.interpret_tool_response is False


@patch("figureout.engine.get_llm_client")
def test_interpret_tool_response_false_returns_raw_output(mock_get_llm):
    """Test that interpret_tool_response=False returns raw tool output with only 1 LLM call."""
    tool_call_response = {
        "text": "",
        "input_tokens": 10,
        "output_tokens": 5,
        "tools_used": ["get_results"],
        "tool_calls": [
            {"id": "call_1", "name": "get_results", "arguments": {"query": "test"}},
        ],
        "assistant_message": {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {"id": "call_1", "type": "function", "function": {"name": "get_results", "arguments": '{"query": "test"}'}}
            ],
        },
    }
    mock_chat = AsyncMock(return_value=tool_call_response)
    mock_get_llm.return_value = mock_chat

    mock_server, tool_calls = _make_mcp_server()

    pkg = FigureOut(mcp_server=mock_server, interpret_tool_response=False, roles=ROLES)

    result = asyncio.run(pkg.run("find something", role="discovery"))
    assert mock_chat.call_count == 1
    assert tool_calls == [{"query": "test"}]
    assert isinstance(result, list)
    assert result[0]["id"] == 1


@patch("figureout.engine.get_llm_client")
def test_verbose_tokens_include_classifier(mock_get_llm):
    mock_classify_chat = AsyncMock(return_value={
        "text": json.dumps({"roles": ["discovery"]}),
        "input_tokens": 10,
        "output_tokens": 5,
        "tools_used": [],
    })
    mock_main_chat = AsyncMock(return_value={
        "text": json.dumps({"results": [], "summary": "No results"}),
        "input_tokens": 20,
        "output_tokens": 10,
        "tools_used": [],
        "tool_calls": [],
        "assistant_message": {"role": "assistant", "content": "{}"},
    })
    mock_get_llm.side_effect = [mock_main_chat, mock_classify_chat]
    pkg = FigureOut(roles=ROLES, verbose=True, cache_enabled=False)

    debug = asyncio.run(pkg.run("find something"))["debug"]
    assert debug["classifier_input_tokens"] == 10
    assert debug["classifier_output_tokens"] == 5
    assert debug["input_tokens"] == 30
    assert debug["output_tokens"] == 15


@patch("figureout.engine.get_llm_client")
def test_verbose_off_topic_reports_classifier_tokens(mock_get_llm):
    mock_classify_chat = AsyncMock(return_value={
        "text": json.dumps({"roles": []}),
        "input_tokens": 10,
        "output_tokens": 5,
        "tools_used": [],
    })
    mock_main_chat = AsyncMock()
    mock_get_llm.side_effect = [mock_main_chat, mock_classify_chat]
    pkg = FigureOut(roles={"discovery": ROLES["discovery"]}, verbose=True, cache_enabled=False)

    debug = asyncio.run(pkg.run("what's the weather"))["debug"]
    assert mock_main_chat.call_count == 0
    assert debug["input_tokens"] == 10
    assert debug["output_tokens"] == 5
    assert debug["classifier_input_tokens"] == 10


@patch("figureout.engine.get_llm_client")
def test_verbose_explicit_role_has_no_classifier_tokens(mock_get_llm):
    mock_main_chat = AsyncMock(return_value={
        "text": json.dumps({"results": [], "summary": "No results"}),
        "input_tokens": 20,
        "output_tokens": 10,
        "tools_used": [],
        "tool_calls": [],
        "assistant_message": {"role": "assistant", "content": "{}"},
    })
    mock_get_llm.return_value = mock_main_chat
    pkg = FigureOut(roles=ROLES, verbose=True)

    debug = asyncio.run(pkg.run("find something", role="discovery"))["debug"]
    assert debug["classifier_input_tokens"] == 0
    assert debug["input_tokens"] == 20


@patch("figureout.engine.get_llm_client")
def test_reasoning_effort_passed_to_clients(mock_get_llm):
    mock_get_llm.return_value = MagicMock()
    pkg = FigureOut(reasoning_effort="none", roles=ROLES)
    assert pkg.reasoning_effort == "none"
    assert mock_get_llm.call_count == 2
    for call in mock_get_llm.call_args_list:
        assert call.kwargs["reasoning_effort"] == "none"


@patch("figureout.engine.get_llm_client")
def test_reasoning_effort_env(mock_get_llm):
    mock_get_llm.return_value = MagicMock()
    with patch.dict(os.environ, {"FIGUREOUT_REASONING_EFFORT": "low"}):
        pkg = FigureOut(roles=ROLES)
    assert pkg.reasoning_effort == "low"


def _openai_create_kwargs(reasoning_effort):
    from figureout.llm import get_llm_client
    message = MagicMock(content="ok", tool_calls=None)
    response = MagicMock(choices=[MagicMock(finish_reason="stop", message=message)])
    create = AsyncMock(return_value=response)
    # stub module so the test runs without the optional openai package (CI installs only .[dev])
    fake_openai = types.ModuleType("openai")
    fake_openai.AsyncOpenAI = MagicMock()
    fake_openai.AsyncOpenAI.return_value.chat.completions.create = create
    fake_openai.BadRequestError = type("BadRequestError", (Exception,), {})
    with patch.dict(sys.modules, {"openai": fake_openai}), \
         patch("figureout.llm._parse_openai_response", return_value={}):
        chat = get_llm_client(LLM.OPENAI, api_key="test", llm_version="gpt-test", reasoning_effort=reasoning_effort)
        tools = [{"name": "search", "description": "", "inputSchema": {"type": "object"}}]
        asyncio.run(chat([{"role": "user", "content": "hi"}], tools=tools, require_tool_use=True))
    return create.call_args.kwargs


def test_openai_sends_reasoning_effort_when_set():
    assert _openai_create_kwargs("none")["reasoning_effort"] == "none"


def test_openai_omits_reasoning_effort_by_default():
    assert "reasoning_effort" not in _openai_create_kwargs(None)


def _gemini_response(parts):
    content = types.SimpleNamespace(parts=parts)
    return types.SimpleNamespace(candidates=[types.SimpleNamespace(content=content)])


def test_gemini_assistant_message_keeps_thought_signatures():
    from figureout.llm import _build_gemini_assistant_message
    call = types.SimpleNamespace(function_call=types.SimpleNamespace(name="search", args={"city": "Dallas"}),
                                 text=None, thought_signature=b"sig-1")
    text = types.SimpleNamespace(function_call=None, text="ok", thought_signature=None)
    msg = _build_gemini_assistant_message(_gemini_response([call, text]))
    assert msg["parts"] == [
        {"function_call": {"name": "search", "args": {"city": "Dallas"}}, "thought_signature": b"sig-1"},
        {"text": "ok"},
    ]


@patch("figureout.engine.get_llm_client")
def test_sync_and_async_tools_with_mcp_fastmcp(mock_get_llm):
    """Plain def and async def tools both run, through the server's public API."""
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("test")

    @server.tool()
    def add(a: int, b: int) -> int:
        return a + b

    @server.tool()
    async def info(q: str) -> dict:
        return {"q": q}

    responses = _tool_call_then_final()
    responses[0]["tool_calls"] = [
        {"id": "c1", "name": "add", "arguments": {"a": 2, "b": 3}},
        {"id": "c2", "name": "info", "arguments": {"q": "hello"}},
    ]
    mock_chat = AsyncMock(side_effect=responses)
    mock_get_llm.return_value = mock_chat
    pkg = FigureOut(mcp_server=server, roles=ROLES, verbose=True)

    result = asyncio.run(pkg.run("find", role="discovery"))
    assert {t["name"] for t in pkg.tools} == {"add", "info"}
    assert result["debug"]["tools_used"] == ["add", "info"]
    sent = _tool_message_content(mock_chat)
    assert "Tool 'add' failed" not in sent and "Tool 'info' failed" not in sent
    assert "hello" in sent


@pytest.mark.parametrize("major", ["2", "3"])
@patch("figureout.engine.get_llm_client")
def test_standalone_fastmcp_server(mock_get_llm, major):
    """The README example: a standalone fastmcp server (2.x uses get_tools, 3.x list_tools)."""
    fastmcp = pytest.importorskip("fastmcp")
    if not fastmcp.__version__.startswith(major + "."):
        pytest.skip(f"fastmcp {fastmcp.__version__} installed")

    server = fastmcp.FastMCP("test")
    calls = []

    @server.tool()
    def get_results(query: str) -> list:
        calls.append(query)
        return [{"id": 7, "name": "Standalone"}]

    mock_chat = AsyncMock(side_effect=_tool_call_then_final())
    mock_get_llm.return_value = mock_chat
    pkg = FigureOut(mcp_server=server, roles=ROLES)

    asyncio.run(pkg.run("find", role="discovery"))
    assert calls == ["test"]
    assert "Standalone" in _tool_message_content(mock_chat)


def test_unsupported_mcp_server_rejected():
    with patch("figureout.engine.get_llm_client"), pytest.raises(TypeError, match="Unsupported mcp_server"):
        FigureOut(mcp_server=object(), roles=ROLES)


@patch("figureout.engine.get_llm_client")
def test_off_topic_role_runs_when_nothing_matches(mock_get_llm):
    """A user-defined off_topic role is run (without tools) instead of the hardcoded message."""
    mock_classify_chat = AsyncMock(return_value={
        "text": json.dumps({"roles": []}), "input_tokens": 1, "output_tokens": 1,
    })
    mock_main_chat = AsyncMock(return_value={
        "text": json.dumps({"message": "I only help with discovery."}),
        "input_tokens": 5, "output_tokens": 5, "tool_calls": [],
        "assistant_message": {"role": "assistant", "content": "{}"},
    })
    mock_get_llm.side_effect = [mock_main_chat, mock_classify_chat]
    server, _ = _make_mcp_server()
    pkg = FigureOut(roles=ROLES, mcp_server=server, cache_enabled=False)

    result = asyncio.run(pkg.run("what's the weather"))
    assert result == {"message": "I only help with discovery."}
    assert mock_main_chat.call_count == 1
    kwargs = mock_main_chat.call_args.kwargs
    assert kwargs["tools"] is None and kwargs["require_tool_use"] is False
    assert "Politely decline off-topic queries." in mock_main_chat.call_args.args[0][0]["content"]


@patch("figureout.engine.get_llm_client")
def test_hardcoded_fallback_without_off_topic_role(mock_get_llm):
    mock_classify_chat = AsyncMock(return_value={
        "text": json.dumps({"roles": []}), "input_tokens": 1, "output_tokens": 1,
    })
    mock_main_chat = AsyncMock()
    mock_get_llm.side_effect = [mock_main_chat, mock_classify_chat]
    roles = {"discovery": ROLES["discovery"]}
    pkg = FigureOut(roles=roles, cache_enabled=False)

    result = asyncio.run(pkg.run("what's the weather"))
    assert result == {"message": "I'm sorry, I'm not able to help with that query."}
    assert mock_main_chat.call_count == 0


def _shape_server(FastMCP):
    server = FastMCP("shapes")

    @server.tool()
    def one_item(q: str) -> list:
        return [{"id": 1}]

    @server.tool()
    def many(q: str) -> list[dict]:
        return [{"id": 1}, {"id": 2}]

    @server.tool()
    def obj(q: str) -> dict:
        return {"a": 1}

    @server.tool()
    def text(q: str) -> str:
        return "hi"

    @server.tool()
    def number(q: str) -> int:
        return 3

    @server.tool()
    def boom(q: str) -> str:
        raise ValueError("kaboom")

    return server


def _check_shapes(server, exact_single_item_list: bool):
    from figureout.tools import MCPToolAdapter

    async def go():
        adapter = MCPToolAdapter(server)
        await adapter.list_tools()
        out = {n: await adapter.call_tool(n, {"q": "x"}) for n in ("one_item", "many", "obj", "text", "number")}
        with pytest.raises(Exception, match="kaboom"):
            await adapter.call_tool("boom", {"q": "x"})
        return out

    out = asyncio.run(go())
    assert json.loads(out["many"]) == [{"id": 1}, {"id": 2}]
    assert json.loads(out["obj"]) == {"a": 1}
    assert out["text"] == "hi"
    assert json.loads(out["number"]) == 3
    if exact_single_item_list:
        assert json.loads(out["one_item"]) == [{"id": 1}]
    else:
        # mcp FastMCP gives an untyped `-> list` one content block per item and no structured output
        assert json.loads(out["one_item"]) in ([{"id": 1}], {"id": 1})


def test_tool_result_shapes_mcp_fastmcp():
    from mcp.server.fastmcp import FastMCP
    _check_shapes(_shape_server(FastMCP), exact_single_item_list=False)


def test_tool_result_shapes_standalone_fastmcp():
    fastmcp = pytest.importorskip("fastmcp")
    _check_shapes(_shape_server(fastmcp.FastMCP), exact_single_item_list=True)


def test_openai_sends_max_completion_tokens():
    assert _openai_create_kwargs(None)["max_completion_tokens"] == 16384


def test_claude_joins_all_text_blocks():
    from figureout.llm import get_llm_client
    blocks = [
        types.SimpleNamespace(type="text", text='{"a": '),
        types.SimpleNamespace(type="text", text="1}"),
    ]
    response = types.SimpleNamespace(
        content=blocks, stop_reason="end_turn",
        usage=types.SimpleNamespace(input_tokens=3, output_tokens=4),
    )
    fake_anthropic = types.ModuleType("anthropic")
    fake_anthropic.AsyncAnthropic = MagicMock()
    fake_anthropic.AsyncAnthropic.return_value.messages.create = AsyncMock(return_value=response)
    fake_anthropic.BadRequestError = type("BadRequestError", (Exception,), {})
    with patch.dict(sys.modules, {"anthropic": fake_anthropic}):
        chat = get_llm_client(LLM.CLAUDE, api_key="test", llm_version="claude-test")
        result = asyncio.run(chat([{"role": "user", "content": "hi"}]))
    assert result["text"] == '{"a": 1}'


def _cached_pkg(mock_get_llm, main_responses, **kwargs):
    mock_classify_chat = AsyncMock(return_value={
        "text": json.dumps({"roles": ["discovery"]}), "input_tokens": 1, "output_tokens": 1,
    })
    mock_main_chat = AsyncMock(side_effect=main_responses)
    mock_get_llm.side_effect = [mock_main_chat, mock_classify_chat]
    return FigureOut(roles=ROLES, **kwargs), mock_main_chat


def _final(payload):
    return {
        "text": json.dumps(payload), "input_tokens": 1, "output_tokens": 1, "tool_calls": [],
        "assistant_message": {"role": "assistant", "content": "{}"},
    }


@patch("figureout.engine.get_llm_client")
def test_cache_key_includes_output_schema(mock_get_llm):
    pkg, main = _cached_pkg(mock_get_llm, [_final({"results": [], "summary": "s"}), _final({"count": 0})])
    first = asyncio.run(pkg.run("find something"))
    second = asyncio.run(pkg.run("find something", output_schema='{"count": int}'))
    assert first == {"results": [], "summary": "s"}
    assert second == {"count": 0}
    assert main.call_count == 2


@patch("figureout.engine.get_llm_client")
def test_cache_returns_copies(mock_get_llm):
    pkg, main = _cached_pkg(mock_get_llm, [_final({"results": [], "summary": "s"})])
    first = asyncio.run(pkg.run("find something"))
    first["results"].append("mutated")
    second = asyncio.run(pkg.run("find something"))
    assert second == {"results": [], "summary": "s"}
    second["summary"] = "changed"
    assert asyncio.run(pkg.run("find something"))["summary"] == "s"
    assert main.call_count == 1


@patch("figureout.engine.get_llm_client")
def test_cache_verbose_hit_marks_cached_without_touching_store(mock_get_llm):
    pkg, main = _cached_pkg(mock_get_llm, [_final({"results": [], "summary": "s"})], verbose=True)
    assert asyncio.run(pkg.run("find something"))["debug"]["cached"] is False
    assert asyncio.run(pkg.run("find something"))["debug"]["cached"] is True
    assert next(iter(pkg._response_cache.values()))["debug"]["cached"] is False


@patch("figureout.engine.get_llm_client")
def test_tool_backed_responses_are_not_cached(mock_get_llm):
    """Tool output is live data (seats, prices), so it must be fetched again every time."""
    server, tool_calls = _make_mcp_server()
    pkg, main = _cached_pkg(mock_get_llm, _tool_call_then_final() + _tool_call_then_final(), mcp_server=server)
    asyncio.run(pkg.run("find something"))
    asyncio.run(pkg.run("find something"))
    assert len(tool_calls) == 2
    assert not pkg._response_cache
