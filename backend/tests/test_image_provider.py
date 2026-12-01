import base64

import httpx
import pytest
import respx

from app.providers.image import ImageError, OpenAIImages

URL = "https://api.openai.com/v1/images/generations"
PNG = base64.b64encode(b"\x89PNG\r\n\x1a\nimg").decode()
UNVERIFIED = {"error": {"code": "", "message": "Your organization must be verified to use the model `gpt-image-1`."}}


@respx.mock
async def test_falls_back_to_dalle3_when_org_not_verified():
    route = respx.post(URL).mock(side_effect=[httpx.Response(403, json=UNVERIFIED), httpx.Response(200, json={"data": [{"b64_json": PNG}]})])
    p = OpenAIImages("sk-x")
    img = await p.generate("abstract")
    import json
    bodies = [json.loads(c.request.content) for c in route.calls]
    assert [b["model"] for b in bodies] == ["gpt-image-1", "dall-e-3"] and bodies[1]["response_format"] == "b64_json"
    assert img.data.startswith(b"\x89PNG") and img.provider == "openai:dall-e-3"


@respx.mock
async def test_reports_the_real_reason_when_both_fail():
    respx.post(URL).mock(return_value=httpx.Response(403, json=UNVERIFIED))
    with pytest.raises(ImageError) as e:
        await OpenAIImages("sk-x").generate("abstract")
    assert "must be verified" in str(e.value) and "upload an image" in str(e.value)


@respx.mock
async def test_bad_key_is_not_retried_with_another_model():
    route = respx.post(URL).mock(return_value=httpx.Response(401, json={"error": {"code": "invalid_api_key", "message": "bad"}}))
    with pytest.raises(ImageError, match="invalid_api_key"):
        await OpenAIImages("sk-x").generate("abstract")
    assert route.call_count == 1
