"""Provider-independent LLM layer.

`LLMBackend` is the thin per-provider adapter (LangChain chat models underneath). `LLMClient` adds
retries, timeouts, fallback models, structured-output repair and usage/cost accounting. Provider
capability differences (e.g. native structured output / tool calling) are declared in `Capabilities`
and handled here rather than assumed.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from app.core.config import get_settings
from app.providers.pricing import estimate_cost

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    pass


class LLMFatalError(LLMError):
    """Not fixable by retrying the same model."""


class LLMAuthError(LLMFatalError):
    """Invalid/expired/missing credentials: never retried, never falls back."""


class LLMModelError(LLMFatalError):
    """The model does not exist or this key cannot use it: try fallback models, then fail clearly."""


class LLMParamError(LLMError):
    """The model rejected a request parameter (e.g. temperature)."""


_CODE = re.compile(r"['\"]code['\"]:\s*['\"]([a-zA-Z0-9_.-]+)['\"]")
_AUTH_CODES = {"invalid_api_key", "expired_secret_key", "account_deactivated", "invalid_organization", "insufficient_quota", "unauthorized"}


def classify_provider_error(e: Exception, model: str) -> LLMError:
    """Turn an SDK exception into a typed error that carries the provider's actual reason."""
    msg = str(e)
    status = getattr(e, "status_code", None)
    m = _CODE.search(msg)
    code = getattr(e, "code", None) if isinstance(getattr(e, "code", None), str) else (m.group(1) if m else None)
    reason = code or (f"HTTP {status}" if status else type(e).__name__)
    if code == "insufficient_quota":
        return LLMAuthError(f"The API key has no remaining quota or billing is not set up ({code})")
    if code in _AUTH_CODES or status in (401,) or re.search(r"\b401\b|invalid api key|incorrect api key|api key not valid|API_KEY_INVALID", msg, re.I):
        return LLMAuthError(f"The provider rejected the API key ({reason})")
    if code in ("model_not_found",) or status == 404 or re.search(r"model .{0,40}(does not exist|not found)|do(es)? not have access to (the )?model", msg, re.I):
        return LLMModelError(f"Model '{model}' is not available for this API key ({reason})")
    if status == 403 or re.search(r"\b403\b|permission", msg, re.I):
        return LLMAuthError(f"The provider refused access ({reason})")
    if re.search(r"(unsupported (value|parameter)|does not support).{0,80}temperature|temperature.{0,80}(unsupported|does not support|only the default)", msg, re.I):
        return LLMParamError("temperature not supported")
    return LLMError(f"{type(e).__name__}: {msg[:300]}")


class LLMBudgetExceeded(LLMError):
    pass


@dataclass(frozen=True)
class Capabilities:
    structured_output: bool = True
    tool_calling: bool = True


@dataclass
class RawResult:
    text: str
    parsed: BaseModel | None
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class Usage:
    provider: str
    model: str
    agent: str | None
    input_tokens: int
    output_tokens: int
    cost_usd: float
    cost_known: bool


UsageSink = Callable[[Usage], Awaitable[None]]


class LLMBackend(Protocol):
    name: str
    capabilities: Capabilities

    async def invoke(self, model: str, system: str, user: str, schema: type[BaseModel] | None,
                     timeout: float) -> RawResult: ...


class LangChainBackend:
    """Adapter over langchain chat models for openai / gemini / ollama."""

    TEMPERATURE = 0.4

    def __init__(self, name: str, api_key: str | None = None, base_url: str | None = None):
        self.name, self._key, self._base = name, api_key, base_url
        self.capabilities = Capabilities(structured_output=True, tool_calling=name != "ollama")
        self.no_temperature: set[str] = set()  # models that only accept their default temperature (learned at runtime)

    def _model(self, model: str, timeout: float):
        temp = None if model in self.no_temperature else self.TEMPERATURE
        if self.name == "openai":
            from langchain_openai import ChatOpenAI
            return ChatOpenAI(model=model, api_key=self._key, timeout=timeout, max_retries=0, temperature=temp)
        if self.name == "gemini":
            from langchain_google_genai import ChatGoogleGenerativeAI
            return ChatGoogleGenerativeAI(model=model, google_api_key=self._key, timeout=timeout,
                                          max_retries=0, temperature=temp)
        if self.name == "ollama":
            from langchain_ollama import ChatOllama
            return ChatOllama(model=model, base_url=self._base or get_settings().ollama_base_url, temperature=temp)
        raise LLMError(f"Unknown LLM provider: {self.name}")

    async def invoke(self, model, system, user, schema, timeout):
        try:
            return await self._invoke(model, system, user, schema, timeout)
        except LLMParamError:
            if model in self.no_temperature:
                raise LLMError(f"Model '{model}' rejected the request parameters") from None
            self.no_temperature.add(model)  # e.g. reasoning models: retry immediately with the default temperature
            log.info("llm_default_temperature", extra={"extra_fields": {"model": model}})
            return await self._invoke(model, system, user, schema, timeout)

    async def _invoke(self, model, system, user, schema, timeout):
        if self.name != "ollama" and not self._key:
            raise LLMAuthError(f"No API key configured for {self.name}")
        from langchain_core.messages import HumanMessage, SystemMessage
        chat = self._model(model, timeout)
        msgs = [SystemMessage(system), HumanMessage(user)]
        try:
            if schema is not None:
                runnable = chat.with_structured_output(schema, include_raw=True)
                out = await asyncio.wait_for(runnable.ainvoke(msgs), timeout)
                raw, parsed = out["raw"], out.get("parsed")
                if parsed is None:
                    raise LLMError(f"Structured output failed: {out.get('parsing_error')}")
                return self._result(raw, parsed)
            raw = await asyncio.wait_for(chat.ainvoke(msgs), timeout)
            return self._result(raw, None)
        except TimeoutError as e:
            raise LLMError("LLM call timed out") from e
        except LLMError:
            raise
        except Exception as e:  # provider SDK errors carry the real reason: keep it
            raise classify_provider_error(e, model) from e

    @staticmethod
    def _result(raw, parsed) -> RawResult:
        um = getattr(raw, "usage_metadata", None) or {}
        content = raw.content if isinstance(raw.content, str) else json.dumps(raw.content)
        return RawResult(content, parsed, um.get("input_tokens", 0), um.get("output_tokens", 0))


@dataclass
class LLMClient:
    backend: LLMBackend
    model: str
    fallback_models: list[str] = field(default_factory=list)
    agent_models: dict[str, str] = field(default_factory=dict)  # per-agent model overrides
    timeout: float = 90.0
    max_retries: int = 3
    sink: UsageSink | None = None
    token_budget: int | None = None
    _tokens_used: int = 0
    _sleep: Callable[[float], Awaitable[None]] = asyncio.sleep

    async def _call(self, system: str, user: str, schema: type[BaseModel] | None, agent: str | None) -> RawResult:
        if self.token_budget is not None and self._tokens_used >= self.token_budget:
            raise LLMBudgetExceeded(f"Token budget of {self.token_budget} reached")
        last: Exception | None = None
        model_errors: list[LLMModelError] = []
        for model in [self.agent_models.get(agent or "", self.model), *self.fallback_models]:
            for attempt in range(self.max_retries):
                try:
                    res = await self.backend.invoke(model, system, user, schema, self.timeout)
                except LLMAuthError:
                    raise
                except LLMModelError as e:  # unusable model: no point retrying it, try the next fallback
                    model_errors.append(e)
                    break
                except LLMError as e:
                    last = e
                    log.warning("llm_retry", extra={"extra_fields": {"model": model, "attempt": attempt + 1, "err": str(e)[:200]}})
                    await self._sleep(min(2 ** attempt, 8) * 0.5)
                    continue
                self._tokens_used += res.input_tokens + res.output_tokens
                cost, known = estimate_cost(self.backend.name, model, res.input_tokens, res.output_tokens)
                if self.sink:
                    await self.sink(Usage(self.backend.name, model, agent, res.input_tokens, res.output_tokens, cost, known))
                return res
            log.warning("llm_fallback", extra={"extra_fields": {"from": model}})
        if model_errors and last is None:
            raise model_errors[0]
        raise LLMError(f"All models failed: {last or model_errors[0]}")

    async def structured(self, schema: type[T], *, system: str, user: str, agent: str | None = None) -> T:
        """Return a validated Pydantic object. One repair attempt on validation failure."""
        res = await self._call(system, user, schema, agent)
        parsed = res.parsed
        if isinstance(parsed, schema):
            return parsed
        if isinstance(parsed, dict):
            try:
                return schema.model_validate(parsed)
            except ValidationError as e:
                err = str(e)[:500]
        else:
            err = "no parsed output"
        res = await self._call(system, user + f"\n\nYour previous output failed validation: {err}\nReturn valid output.",
                               schema, agent)
        if isinstance(res.parsed, schema):
            return res.parsed
        raise LLMError("Model could not produce valid structured output")

    async def text(self, *, system: str, user: str, agent: str | None = None) -> str:
        return (await self._call(system, user, None, agent)).text


def build_backend(provider: str, api_key: str | None = None) -> LLMBackend:
    s = get_settings()
    keys = {"openai": s.openai_api_key, "gemini": s.google_api_key, "ollama": None}
    if provider not in keys:
        raise LLMError(f"Unsupported LLM provider: {provider}")
    return LangChainBackend(provider, api_key or keys[provider], s.ollama_base_url)
