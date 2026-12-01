"""Image generation provider abstraction. Real: OpenAI Images. Failure is never fatal to the workflow."""
from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.core.config import get_settings


class ImageError(Exception):
    pass


@dataclass
class GeneratedImageBytes:
    data: bytes
    mime: str
    provider: str


class ImageProvider(Protocol):
    name: str

    async def generate(self, prompt: str) -> GeneratedImageBytes: ...


class OpenAIImages:
    """gpt-image-1 by default. If OpenAI refuses it (e.g. the organization is not verified, or the model is not
    enabled for the key), falls back to dall-e-3 and reports the reason instead of a generic credentials error."""
    name = "openai"
    FALLBACK = "dall-e-3"

    def __init__(self, api_key: str | None, model: str = "gpt-image-1", client: httpx.AsyncClient | None = None):
        self._key, self._model, self._client = api_key, model or "gpt-image-1", client
        self.used_model: str | None = None

    @staticmethod
    def _reason(r: httpx.Response) -> str:
        try:
            err = r.json().get("error", {})
            return (err.get("code") or "") + (": " if err.get("code") else "") + (err.get("message") or "")[:200]
        except ValueError:
            return f"HTTP {r.status_code}"

    async def _call(self, c: httpx.AsyncClient, model: str, prompt: str) -> httpx.Response:
        body: dict = {"model": model, "prompt": prompt[:3800], "n": 1}
        if model.startswith("dall-e"):
            body.update(size="1792x1024", response_format="b64_json")
        else:
            body.update(size="1536x1024")
        try:
            return await c.post("https://api.openai.com/v1/images/generations", headers={"Authorization": f"Bearer {self._key}"}, json=body)
        except httpx.HTTPError as e:
            raise ImageError(f"Network error: {type(e).__name__}") from e

    async def generate(self, prompt: str) -> GeneratedImageBytes:
        if not self._key:
            raise ImageError("No OpenAI API key configured for image generation")
        c = self._client or httpx.AsyncClient(timeout=120)
        try:
            model = self._model
            r = await self._call(c, model, prompt)
            first_reason = None
            if r.status_code in (403, 404) and model != self.FALLBACK:
                first_reason = self._reason(r)
                model = self.FALLBACK
                r = await self._call(c, model, prompt)
        finally:
            if not self._client:
                await c.aclose()
        if r.status_code == 401:
            raise ImageError(f"OpenAI rejected the API key for images ({self._reason(r)})")
        if r.status_code >= 400:
            why = self._reason(r)
            if first_reason:
                why = f"{self._model}: {first_reason} | {self.FALLBACK}: {why}"
            if "verif" in why.lower():
                why += " — verify your organization at platform.openai.com/settings/organization/general, or upload an image"
            raise ImageError(f"Image generation failed ({why})")
        item = (r.json().get("data") or [{}])[0]
        if not item.get("b64_json"):
            raise ImageError("Image provider returned no image data")
        self.used_model = model
        return GeneratedImageBytes(base64.b64decode(item["b64_json"]), "image/png", f"{self.name}:{model}")


def build_image_provider(name: str | None = None, api_key: str | None = None, model: str | None = None) -> ImageProvider:
    s = get_settings()
    name = name or s.image_provider
    if name == "openai":
        return OpenAIImages(api_key or s.openai_api_key, model or "gpt-image-1")
    raise ImageError(f"Unsupported image provider: {name}")
