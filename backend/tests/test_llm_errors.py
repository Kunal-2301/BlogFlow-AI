"""Provider error classification + adaptive behaviour, using exceptions shaped like the OpenAI SDK's (offline)."""
import pytest
from pydantic import BaseModel

from app.providers.llm import (
    LangChainBackend,
    LLMAuthError,
    LLMClient,
    LLMError,
    LLMModelError,
    LLMParamError,
    RawResult,
    classify_provider_error,
)
from tests.fakes import ScriptedBackend


class SdkError(Exception):  # mimics openai.APIStatusError (status_code + message with the error body)
    def __init__(self, status, code, message):
        super().__init__(f"Error code: {status} - {{'error': {{'message': '{message}', 'type': 'x', 'code': '{code}'}}}}")
        self.status_code = status


class Out(BaseModel):
    x: int


async def nosleep(_): ...


@pytest.mark.parametrize("err,typ,needle", [
    (SdkError(401, "expired_secret_key", "Your key expired"), LLMAuthError, "expired_secret_key"),
    (SdkError(401, "invalid_api_key", "Incorrect API key"), LLMAuthError, "invalid_api_key"),
    (SdkError(429, "insufficient_quota", "You exceeded your quota"), LLMAuthError, "quota"),
    (SdkError(404, "model_not_found", "The model gpt-x does not exist"), LLMModelError, "gpt-x"),
    (SdkError(400, "unsupported_value", "Unsupported value: 'temperature' does not support 0.4 with this model. Only the default (1) value is supported."), LLMParamError, "temperature"),
    (SdkError(500, "server_error", "boom"), LLMError, "SdkError"),
])
def test_classification_keeps_the_real_reason(err, typ, needle):
    e = classify_provider_error(err, "gpt-x")
    assert type(e) is typ and needle in str(e)


class FlakyTempBackend(LangChainBackend):
    """Real retry logic of LangChainBackend.invoke, with the SDK call replaced."""
    def __init__(self):
        super().__init__("openai", "sk-test")
        self.temps = []

    async def _invoke(self, model, system, user, schema, timeout):
        temp = None if model in self.no_temperature else self.TEMPERATURE
        self.temps.append(temp)
        if temp is not None:
            raise classify_provider_error(SdkError(400, "unsupported_value", "Unsupported value: 'temperature' does not support 0.4 with this model."), model)
        return RawResult("", Out(x=1), 10, 5)


async def test_model_without_temperature_support_is_retried_with_default_and_remembered():
    b = FlakyTempBackend()
    c = LLMClient(b, "reasoning-model", _sleep=nosleep)
    assert (await c.structured(Out, system="s", user="u")).x == 1
    assert b.temps == [0.4, None]
    await c.structured(Out, system="s", user="u")
    assert b.temps == [0.4, None, None]  # learned: no wasted failing call the second time


async def test_unavailable_model_falls_back_without_retrying_it():
    b = ScriptedBackend({"Out": lambda s, u: Out(x=2)})
    b.fail_models["gpt-missing"] = LLMModelError("Model 'gpt-missing' is not available")
    c = LLMClient(b, "gpt-missing", fallback_models=["gpt-4o-mini"], _sleep=nosleep)
    assert (await c.structured(Out, system="s", user="u")).x == 2
    assert [m for m, _ in b.calls] == ["gpt-missing", "gpt-4o-mini"]  # one attempt on the bad model, not three


async def test_unavailable_model_without_fallback_fails_clearly():
    b = ScriptedBackend()
    b.fail_models["gpt-missing"] = LLMModelError("Model 'gpt-missing' is not available")
    with pytest.raises(LLMModelError, match="gpt-missing"):
        await LLMClient(b, "gpt-missing", _sleep=nosleep).text(system="s", user="u")
