"""The adapter, run through the real SDK with the network replaced."""

import json
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import anthropic
import httpx2
import pytest

from stampp.config import ModelSettings
from stampp.llm.anthropic import AnthropicClient
from stampp.llm.base import (
    Message,
    ModelError,
    ModelRequest,
    ToolDefinition,
    ToolResult,
)

MODEL = ModelSettings(
    id="claude-haiku-5-5",
    max_output_tokens=8000,
    effort="medium",
    input_usd_per_mtok=Decimal("0.1"),
    output_usd_per_mtok=Decimal("0.5"),
    cache_read_usd_per_mtok=Decimal("0.01"),
    cache_write_usd_per_mtok=Decimal("0.125"),
)
THINKING = {"type": "thinking", "thinking": "", "signature": "sig=="}
TOOL_USE = {"type": "tool_use", "id": "toolu_1", "name": "get_vendor", "input": {"name": "x"}}
TOOL = ToolDefinition(name="get_vendor", description="Find.", input_schema={"type": "object"})


def body(stop_reason: str = "tool_use", content: list[Any] | None = None) -> dict[str, Any]:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": MODEL.id,
        "content": content if content is not None else [THINKING, TOOL_USE],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 11, "output_tokens": 7, "cache_read_input_tokens": 3},
    }


def client(
    handler: Callable[[httpx2.Request], httpx2.Response],
) -> AnthropicClient:
    http = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler))
    return AnthropicClient(MODEL, anthropic.Anthropic(api_key="test-key", http_client=http))


def request(*messages: Message) -> ModelRequest:
    return ModelRequest(
        system="sys",
        messages=list(messages) or [Message(role="user", text="hi")],
        tools=[TOOL],
    )


def capture(sent: list[dict[str, Any]]) -> Callable[[httpx2.Request], httpx2.Response]:
    def handler(http_request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(http_request.content))
        return httpx2.Response(200, json=body())

    return handler


def test_the_request_has_the_configured_model_and_no_sampling_or_forced_tool() -> None:
    sent: list[dict[str, Any]] = []
    client(capture(sent)).complete(request(), timeout=12)
    [payload] = sent
    assert payload["model"] == "claude-haiku-5-5"
    assert payload["max_tokens"] == 8000
    assert payload["output_config"] == {"effort": "medium"}
    assert payload["system"] == "sys"
    assert payload["tools"] == [
        {"name": "get_vendor", "description": "Find.", "input_schema": {"type": "object"}}
    ]
    assert not {"temperature", "top_p", "top_k", "tool_choice"} & payload.keys()


def test_history_is_sent_back_with_the_providers_blocks_unchanged() -> None:
    sent: list[dict[str, Any]] = []
    adapter = client(capture(sent))
    first = adapter.complete(request(), timeout=5)
    adapter.complete(
        request(
            Message(role="user", text="hi"),
            first.message,
            Message(
                role="user",
                tool_results=[ToolResult(call_id="toolu_1", content="{}", is_error=True)],
            ),
        ),
        timeout=5,
    )
    assert sent[1]["messages"] == [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": [THINKING, TOOL_USE]},
        {
            "role": "user",
            "content": [
                {"type": "tool_result", "tool_use_id": "toolu_1", "content": "{}", "is_error": True}
            ],
        },
    ]


def test_the_response_is_translated() -> None:
    response = client(lambda _: httpx2.Response(200, json=body())).complete(request(), 5)
    assert response.stop_reason == "tool_use"
    [call] = response.message.tool_calls
    assert (call.id, call.name, call.arguments) == ("toolu_1", "get_vendor", {"name": "x"})
    assert response.message.raw == [THINKING, TOOL_USE]
    usage = response.usage
    assert (usage.input_tokens, usage.output_tokens) == (11, 7)
    assert (usage.cache_read_tokens, usage.cache_write_tokens) == (3, 0)


@pytest.mark.parametrize(
    ("theirs", "ours"),
    [
        ("end_turn", "end_turn"),
        ("refusal", "refusal"),
        ("max_tokens", "max_tokens"),
        ("model_context_window_exceeded", "max_tokens"),
        ("pause_turn", "other"),
    ],
)
def test_stop_reasons(theirs: str, ours: str) -> None:
    reply = body(theirs, [{"type": "text", "text": "hello"}])
    response = client(lambda _: httpx2.Response(200, json=reply)).complete(request(), 5)
    assert response.stop_reason == ours and response.message.text == "hello"


def test_an_api_error_keeps_what_the_retry_policy_needs_and_is_tried_once() -> None:
    calls: list[int] = []

    def handler(_: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        return httpx2.Response(
            429,
            headers={"retry-after": "7", "x-should-retry": "false"},
            json={
                "type": "error",
                "error": {
                    "type": "rate_limit_error",
                    "message": "slow down",
                    "details": {"error_code": "enforced_spend_limit_reached"},
                },
            },
        )

    with pytest.raises(ModelError) as caught:
        client(handler).complete(request(), 5)
    error = caught.value
    assert (error.status, error.retry_after, error.should_retry) == (429, 7.0, False)
    assert error.code == "enforced_spend_limit_reached"
    assert len(calls) == 1, "the SDK must not retry on its own"


@pytest.mark.parametrize("failure", [httpx2.ConnectError, httpx2.ReadTimeout])
def test_a_network_failure_has_no_status(failure: type[httpx2.TransportError]) -> None:
    def handler(http_request: httpx2.Request) -> httpx2.Response:
        raise failure("boom", request=http_request)

    with pytest.raises(ModelError) as caught:
        client(handler).complete(request(), 5)
    assert caught.value.status is None


def test_missing_credentials_are_an_error_the_loop_understands(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for name in ("API_KEY", "AUTH_TOKEN", "PROFILE", "CONFIG_DIR"):
        monkeypatch.delenv(f"ANTHROPIC_{name}", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))  # no sign-in profile to find
    http = anthropic.DefaultHttpxClient(
        transport=httpx2.MockTransport(lambda _: httpx2.Response(500))
    )
    adapter = AnthropicClient(MODEL, anthropic.Anthropic(http_client=http))
    with pytest.raises(ModelError, match="ant auth login") as caught:
        adapter.complete(request(), 5)
    assert caught.value.status == 401 and caught.value.should_retry is False
