"""The Claude adapter. This is the only module that imports the provider's SDK."""

from typing import Any, Literal, cast

import anthropic
from anthropic.types import Message as ApiMessage

from stampp.config import ModelSettings
from stampp.llm.base import (
    Message,
    ModelError,
    ModelRequest,
    ModelResponse,
    ToolCall,
    Usage,
)

_STOP_REASONS: dict[str, Literal["tool_use", "end_turn", "max_tokens", "refusal"]] = {
    "tool_use": "tool_use",
    "end_turn": "end_turn",
    "max_tokens": "max_tokens",
    "model_context_window_exceeded": "max_tokens",
    "refusal": "refusal",
}


def _to_api(message: Message) -> dict[str, Any]:
    if message.role == "assistant":
        # Sent back exactly as received: thinking blocks must not be altered.
        return {"role": "assistant", "content": message.raw}
    if message.tool_results:
        return {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": result.call_id,
                    "content": result.content,
                    "is_error": result.is_error,
                }
                for result in message.tool_results
            ],
        }
    return {"role": "user", "content": message.text}


def _from_api(response: ApiMessage) -> ModelResponse:
    text = "".join(block.text for block in response.content if block.type == "text")
    calls = [
        ToolCall(id=block.id, name=block.name, arguments=cast(dict[str, Any], block.input))
        for block in response.content
        if block.type == "tool_use"
    ]
    usage = response.usage
    return ModelResponse(
        stop_reason=_STOP_REASONS.get(response.stop_reason or "", "other"),
        message=Message(
            role="assistant",
            text=text or None,
            tool_calls=calls,
            raw=[block.to_dict(mode="json") for block in response.content],
        ),
        usage=Usage(
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_input_tokens or 0,
            cache_write_tokens=usage.cache_creation_input_tokens or 0,
        ),
    )


def _error(error: anthropic.APIError) -> ModelError:
    if not isinstance(error, anthropic.APIStatusError):
        return ModelError(str(error))  # no response arrived: network failure or timeout
    headers = error.response.headers
    body = error.body if isinstance(error.body, dict) else {}
    details = (body.get("error") or {}).get("details") or {}
    after = headers.get("retry-after", "")
    hint = headers.get("x-should-retry")
    return ModelError(
        str(error),
        status=error.status_code,
        code=details.get("error_code"),
        retry_after=float(after) if after.replace(".", "", 1).isdigit() else None,
        should_retry={"true": True, "false": False}.get(hint or ""),
    )


def _no_credentials(detail: str) -> ModelError:
    return ModelError(
        f"API credentials: {detail}. Run `ant auth login` or set ANTHROPIC_API_KEY",
        status=401,
        should_retry=False,
    )


class AnthropicClient:
    def __init__(self, model: ModelSettings, sdk: anthropic.Anthropic | None = None) -> None:
        self._model = model
        # Retries are turned off here so that agent/retry.py is the only retry policy.
        self._sdk = (sdk or anthropic.Anthropic()).with_options(max_retries=0)

    def complete(self, request: ModelRequest, timeout: float) -> ModelResponse:
        try:
            response = self._sdk.messages.create(
                model=self._model.id,
                max_tokens=self._model.max_output_tokens,
                output_config={"effort": self._model.effort},
                system=request.system,
                messages=cast(Any, [_to_api(message) for message in request.messages]),
                tools=cast(Any, [tool.model_dump(mode="json") for tool in request.tools]),
                timeout=timeout,
            )
        except anthropic.APIError as error:
            raise _error(error) from error
        except anthropic.CredentialsError as error:  # a sign-in that no longer works
            raise _no_credentials(str(error)) from error
        except TypeError as error:
            # How the SDK reports that it found no key and no sign-in.
            if "authentication method" not in str(error):
                raise
            raise _no_credentials("none found") from error
        return _from_api(response)
