"""Test doubles. These live under tests/ only and are unreachable from production configuration."""
from __future__ import annotations

from collections.abc import Callable

from pydantic import BaseModel

from app.providers.llm import Capabilities, LLMError, RawResult


class ScriptedBackend:
    """Deterministic LLM backend: responders keyed by output-schema class name (or 'text')."""
    name = "openai"
    capabilities = Capabilities()

    def __init__(self, responders: dict[str, Callable[[str, str], BaseModel | str]] | None = None):
        self.responders = responders or {}
        self.calls: list[tuple[str, str]] = []  # (model, schema name)
        self.fail_models: dict[str, Exception] = {}
        self.prompts: list[tuple[str, str]] = []

    async def invoke(self, model, system, user, schema, timeout):
        key = schema.__name__ if schema else "text"
        self.calls.append((model, key))
        self.prompts.append((system, user))
        if model in self.fail_models:
            raise self.fail_models[model]
        out = self.responders[key](system, user) if key in self.responders else ("ok" if not schema else None)
        if schema is not None:
            if out is None:
                raise LLMError(f"no responder for {key}")
            return RawResult("", out, 100, 50)
        return RawResult(str(out), None, 100, 50)
