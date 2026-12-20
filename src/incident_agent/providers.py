"""Model provider interface, deterministic mock, replay, and hosted transport."""

from dataclasses import dataclass
import json
import os
from pathlib import Path
from typing import Any, Callable, Protocol
from urllib.parse import urlsplit
from urllib.request import Request

from pydantic import Field

from .evidence import digest
from .models import Model
from .net import fetch
from .safety import canonical, data_block, sanitize


class ProviderReply(Model):
    data: dict[str, Any]
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cached_tokens: int = Field(default=0, ge=0)
    returned_model: str | None = None
    estimated_tokens: bool = False


@dataclass(frozen=True)
class ModelRequest:
    stage: str
    system: str
    payload: dict[str, Any]
    max_output_tokens: int

    @property
    def user(self) -> str:
        return data_block(self.payload)

    @property
    def input_bound(self) -> int:
        """Conservative text envelope estimate for budget accounting."""
        return len(self.system.encode()) + len(self.user.encode()) + 64

    def key(self) -> str:
        """Stable replay cache key without run timestamps or transport details."""
        return digest(canonical([self.stage, self.system, self.user, self.max_output_tokens]).encode())


class Provider(Protocol):
    """The investigator receives structured data and usage from every model call."""

    name: str
    model: str
    service: str | None

    def complete(self, request: ModelRequest, deadline: float) -> ProviderReply:
        """Return one bounded, sanitized completion."""


@dataclass(frozen=True)
class MockProvider:
    """Call a deterministic responder over the same sanitized payload as a hosted model."""

    respond: Callable[[str, dict[str, Any]], dict[str, Any]]
    name: str = "mock"
    model: str = "evidence-heuristic-v1"
    service: str | None = None

    def complete(self, request: ModelRequest, deadline: float) -> ProviderReply:
        payload, _ = sanitize(request.payload)
        result, _ = sanitize(self.respond(request.stage, payload))
        return ProviderReply(data=result, input_tokens=(request.input_bound + 3) // 4,
                             output_tokens=(len(canonical(result).encode()) + 3) // 4,
                             estimated_tokens=True, returned_model=self.model)


class ReplayProvider:
    """Serve a trusted, sanitized JSON replay cache with no network access."""

    name = "replay"
    service = None

    def __init__(self, path: Path, model: str):
        self.model = model
        self.entries = json.loads(path.read_text(encoding="utf-8"))

    def complete(self, request: ModelRequest, deadline: float) -> ProviderReply:
        if request.key() not in self.entries:
            raise LookupError("Replay cache does not contain this request")
        clean, _ = sanitize(self.entries[request.key()])
        return ProviderReply.model_validate(clean)


class OpenAICompatible:
    """Use a configured Chat Completions endpoint with no tool execution capability."""

    name = "openai-compatible"

    def __init__(
        self, endpoint: str, model: str, temperature: float | None, seed: int | None, *,
        json_mode: bool = True, max_output_field: str = "max_completion_tokens",
        reasoning_effort: str | None = None,
    ):
        parsed = urlsplit(endpoint)
        local = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        if (not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment
            or (parsed.scheme != "https" and not (local and parsed.scheme == "http"))):
            raise ValueError("Model endpoint must be HTTPS or loopback HTTP")
        self.endpoint = endpoint.rstrip("/") + "/chat/completions"
        self.service = parsed.hostname
        self.model = model
        self.temperature = temperature
        self.seed = seed
        self.json_mode = json_mode
        self.max_output_field = max_output_field
        self.reasoning_effort = reasoning_effort

    def complete(self, request: ModelRequest, deadline: float) -> ProviderReply:
        body: dict[str, Any] = {
            "model": self.model, self.max_output_field: request.max_output_tokens,
            "messages": [{"role": "system", "content": request.system},
                         {"role": "user", "content": request.user}],
        }
        if self.json_mode:
            body["response_format"] = {"type": "json_object"}
        if self.reasoning_effort is not None:
            body["reasoning_effort"] = self.reasoning_effort
        if self.service == "api.openai.com":
            body["store"] = False
        if self.seed is not None:
            body["seed"] = self.seed
        if self.temperature is not None:
            body["temperature"] = self.temperature
        headers = {"Content-Type": "application/json"}
        api_key = os.getenv("AGENT_API_KEY") or os.getenv("OPENAI_API_KEY")
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        status, raw = fetch(Request(self.endpoint, data=canonical(body).encode(),
                                    method="POST", headers=headers), deadline)
        if status != 200:
            raise ValueError(f"Model endpoint returned HTTP {status}")
        reply = json.loads(raw)
        content = reply["choices"][0]["message"]["content"]
        cleaned, _ = sanitize(json.loads(content))
        model, _ = sanitize(reply.get("model"))
        usage = reply.get("usage") or {}
        details = usage.get("prompt_tokens_details") or {}
        return ProviderReply(
            data=cleaned, input_tokens=usage.get("prompt_tokens", request.input_bound),
            output_tokens=usage.get("completion_tokens", request.max_output_tokens),
            cached_tokens=details.get("cached_tokens") or 0,
            estimated_tokens=not {"prompt_tokens", "completion_tokens"} <= usage.keys(),
            returned_model=model,
        )
