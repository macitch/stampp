"""A scripted model client: no network, no cost, and the same answers every time."""

from collections.abc import Callable
from typing import Literal

from stampp.llm.base import Message, ModelError, ModelRequest, ModelResponse, ToolCall, Usage

ScriptItem = ModelResponse | ModelError | Callable[[], ModelResponse]


def reply(
    *tool_calls: ToolCall,
    text: str | None = None,
    stop_reason: Literal["tool_use", "end_turn", "max_tokens", "refusal", "other"] | None = None,
    usage: Usage | None = None,
) -> ModelResponse:
    """Build a model response. The stop reason follows from whether there are tool calls."""
    return ModelResponse(
        stop_reason=stop_reason or ("tool_use" if tool_calls else "end_turn"),
        message=Message(role="assistant", text=text, tool_calls=list(tool_calls)),
        usage=usage or Usage(input_tokens=100, output_tokens=20),
    )


class FakeModelClient:
    def __init__(self, script: list[ScriptItem]) -> None:
        self._script = list(script)
        self.requests: list[ModelRequest] = []
        self.timeouts: list[float] = []

    def complete(self, request: ModelRequest, timeout: float) -> ModelResponse:
        self.requests.append(request)
        self.timeouts.append(timeout)
        if not self._script:
            raise AssertionError("the loop asked for more replies than the script has")
        item = self._script.pop(0)
        if isinstance(item, ModelError):
            raise item
        return item if isinstance(item, ModelResponse) else item()
