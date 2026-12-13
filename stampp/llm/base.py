"""The provider-neutral interface to a model. Adapters translate to and from an SDK."""

from typing import Literal, Protocol

from pydantic import Field, JsonValue

from stampp.schemas import Model


class ToolDefinition(Model):
    name: str
    description: str
    input_schema: dict[str, JsonValue]


class ToolCall(Model):
    id: str
    name: str
    arguments: dict[str, JsonValue]


class ToolResult(Model):
    call_id: str
    content: str
    is_error: bool = False


class Message(Model):
    role: Literal["user", "assistant"]
    text: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_results: list[ToolResult] = Field(default_factory=list)
    # The provider's own content blocks. An adapter must send these back unchanged.
    raw: JsonValue = None


class Usage(Model):
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


class ModelRequest(Model):
    system: str
    messages: list[Message]
    tools: list[ToolDefinition]


class ModelResponse(Model):
    stop_reason: Literal["tool_use", "end_turn", "max_tokens", "refusal", "other"]
    message: Message
    usage: Usage


class ModelError(Exception):
    """A failed API call. status is None when no response arrived (network or timeout)."""

    def __init__(
        self,
        description: str,
        *,
        status: int | None = None,
        code: str | None = None,
        retry_after: float | None = None,
        should_retry: bool | None = None,
    ) -> None:
        super().__init__(description)
        self.status = status
        self.code = code
        self.retry_after = retry_after
        self.should_retry = should_retry


class ModelClient(Protocol):
    def complete(self, request: ModelRequest, timeout: float) -> ModelResponse:
        """Make exactly one attempt. Retrying is the caller's job."""
        ...
