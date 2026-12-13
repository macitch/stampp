"""Recording a model's responses and playing them back.

A response is only replayed to the request that produced it, identified by a hash of
everything the model was sent. When the prompt, a tool or a case changes, replay
fails as stale instead of answering a question the model was never asked.
"""

import hashlib
import json
import time
from collections.abc import Callable

from stampp.agent.prompts import PROMPT_VERSION
from stampp.config import ModelSettings
from stampp.llm.base import ModelClient, ModelRequest, ModelResponse
from stampp.schemas import Model


class Turn(Model):
    request_hash: str
    duration_ms: int
    response: ModelResponse


class Recording(Model):
    model_id: str
    prompt_version: str
    turns: list[Turn]


class StaleRecording(Exception):
    pass


def request_hash(model: ModelSettings, request: ModelRequest) -> str:
    sent = {
        "model": model.id,
        "effort": model.effort,
        "max_output_tokens": model.max_output_tokens,
        "request": request.model_dump(mode="json"),
    }
    return hashlib.sha256(json.dumps(sent, sort_keys=True).encode()).hexdigest()


class Recorder:
    """Passes calls to a real client and keeps what came back."""

    def __init__(
        self,
        client: ModelClient,
        model: ModelSettings,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = client
        self._model = model
        self._monotonic = monotonic
        self._turns: list[Turn] = []

    def complete(self, request: ModelRequest, timeout: float) -> ModelResponse:
        started = self._monotonic()
        response = self._client.complete(request, timeout)
        self._turns.append(
            Turn(
                request_hash=request_hash(self._model, request),
                duration_ms=round((self._monotonic() - started) * 1000),
                response=response,
            )
        )
        return response

    @property
    def recording(self) -> Recording:
        return Recording(model_id=self._model.id, prompt_version=PROMPT_VERSION, turns=self._turns)


class Replayer:
    """A model client and a clock: time passes only as it did when recording."""

    def __init__(self, recording: Recording, model: ModelSettings) -> None:
        self._turns = iter(recording.turns)
        self._model = model
        self._time = 0.0

    def complete(self, request: ModelRequest, timeout: float) -> ModelResponse:
        turn = next(self._turns, None)
        if turn is None:
            raise StaleRecording("the run asked for more responses than were recorded")
        if turn.request_hash != request_hash(self._model, request):
            raise StaleRecording("the request differs from the one that was recorded")
        self._time += turn.duration_ms / 1000
        return turn.response

    def now(self) -> float:
        return self._time

    def sleep(self, seconds: float) -> None:
        self._time += seconds
