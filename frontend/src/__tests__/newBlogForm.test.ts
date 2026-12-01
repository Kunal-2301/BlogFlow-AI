import { describe, expect, it } from "vitest";
import { INITIAL, parseDomains, toPayload, validate } from "@/features/newBlogForm";

describe("new blog form", () => {
  it("requires a meaningful topic", () => {
    expect(validate({ ...INITIAL, topic: "ab" }).topic).toBeTruthy();
    expect(validate({ ...INITIAL, topic: "How agentic AI is changing software" })).toEqual({});
  });
  it("validates custom word count bounds and custom audience/language", () => {
    const base = { ...INITIAL, topic: "A valid topic here" };
    expect(validate({ ...base, length: "custom", customWords: "100" }).customWords).toBeTruthy();
    expect(validate({ ...base, length: "custom", customWords: "7000" }).customWords).toBeTruthy();
    expect(validate({ ...base, length: "custom", customWords: "1800" }).customWords).toBeUndefined();
    expect(validate({ ...base, audience: "custom", customAudience: "" }).customAudience).toBeTruthy();
    expect(validate({ ...base, language: "other", customLanguage: "not a code!" }).customLanguage).toBeTruthy();
    expect(validate({ ...base, language: "other", customLanguage: "pt-BR" }).customLanguage).toBeUndefined();
  });
  it("normalises and validates domains, and rejects preferred∩blocked", () => {
    expect(parseDomains("https://www.OpenAI.com/blog, arxiv.org;  example.org")).toEqual(["openai.com", "arxiv.org", "example.org"]);
    expect(validate({ ...INITIAL, topic: "A valid topic", preferred: "not a domain" }).preferred).toBeTruthy();
    expect(validate({ ...INITIAL, topic: "A valid topic", preferred: "a.com", blocked: "a.com" }).blocked).toMatch(/both/);
  });
  it("maps every setting into the backend payload", () => {
    const p = toPayload({ ...INITIAL, topic: "  Topic here  ", audience: "custom", customAudience: "SREs", style: "technical", depth: "deep", freshness: "7d", length: "custom", customWords: "2200",
      language: "other", customLanguage: "es", instructions: "focus on risk", preferred: "openai.com", blocked: "spam.io", autoPlan: true, autoOutline: false });
    expect(p).toEqual({ topic: "Topic here", audience: "SREs", style: "technical", depth: "deep", freshness: "7d", length: "custom", word_count: 2200, language: "es",
      instructions: "focus on risk", preferred_domains: ["openai.com"], blocked_domains: ["spam.io"], auto_approve_plan: true, auto_approve_outline: false });
    expect(toPayload({ ...INITIAL, topic: "Topic here" })).not.toHaveProperty("word_count"); // only sent for custom length
  });
});
