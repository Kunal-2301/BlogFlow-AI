from __future__ import annotations

from app.agents.common import BASE_RULES
from app.agents.schemas import ImagePromptOut
from app.providers.llm import LLMClient


async def plan_cover_image(llm: LLMClient, *, title: str, summary: str, feedback: str | None = None) -> ImagePromptOut:
    system = BASE_RULES + """
ROLE: Cover Image agent. Design ONE editorial cover concept that is specifically relevant to the article.
Constraints for the image prompt: no text/lettering in the image, no logos or brand marks, no screenshots of
products, apps, websites or news announcements, no real people's likenesses. Prefer an abstract/illustrative
or conceptual scene. Include style, composition, palette and mood. Also write concise, factual alt text."""
    user = f"Title: {title}\nSummary: {summary}" + (f"\nRegeneration feedback: {feedback}" if feedback else "")
    return await llm.structured(ImagePromptOut, system=system, user=user, agent="cover_image")
