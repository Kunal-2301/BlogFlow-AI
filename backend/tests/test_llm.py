import pytest
from pydantic import BaseModel

from app.providers.llm import LLMAuthError, LLMBudgetExceeded, LLMClient, LLMError, Usage
from tests.fakes import ScriptedBackend


class Out(BaseModel):
    x: int


async def nosleep(_): ...


def client(b, **kw):
    return LLMClient(b, "m1", _sleep=nosleep, **kw)


async def test_structured_and_usage_cost():
    b = ScriptedBackend({"Out": lambda s, u: Out(x=1)})
    seen: list[Usage] = []

    async def sink(u): seen.append(u)
    c = LLMClient(b, "gpt-4o-mini", sink=sink, _sleep=nosleep)
    assert (await c.structured(Out, system="s", user="u", agent="planner")).x == 1
    assert seen[0].agent == "planner" and seen[0].input_tokens == 100 and seen[0].cost_known and seen[0].cost_usd > 0


async def test_retry_then_fallback_model():
    b = ScriptedBackend({"Out": lambda s, u: Out(x=2)})
    b.fail_models["m1"] = LLMError("boom")
    c = client(b, fallback_models=["m2"], max_retries=2)
    assert (await c.structured(Out, system="s", user="u")).x == 2
    assert [m for m, _ in b.calls] == ["m1", "m1", "m2"]


async def test_auth_error_not_retried():
    b = ScriptedBackend()
    b.fail_models["m1"] = LLMAuthError("bad key")
    with pytest.raises(LLMAuthError):
        await client(b, fallback_models=["m2"]).structured(Out, system="s", user="u")
    assert len(b.calls) == 1


async def test_all_models_fail():
    b = ScriptedBackend()
    b.fail_models["m1"] = LLMError("down")
    with pytest.raises(LLMError, match="All models failed"):
        await client(b, max_retries=2).text(system="s", user="u")


async def test_token_budget():
    b = ScriptedBackend({"Out": lambda s, u: Out(x=1)})
    c = client(b, token_budget=200)
    await c.structured(Out, system="s", user="u")
    await c.structured(Out, system="s", user="u")
    with pytest.raises(LLMBudgetExceeded):
        await c.structured(Out, system="s", user="u")


async def test_unknown_model_cost_flagged():
    b = ScriptedBackend({"Out": lambda s, u: Out(x=1)})
    seen = []

    async def sink(u): seen.append(u)
    c = LLMClient(b, "totally-new-model", sink=sink, _sleep=nosleep)
    await c.structured(Out, system="s", user="u")
    assert seen[0].cost_known is False and seen[0].cost_usd == 0.0
