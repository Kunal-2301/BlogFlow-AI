import type { BlogCreate } from "@/types/api";

export interface FormState {
  topic: string; audience: string; customAudience: string; style: string; depth: string; freshness: string; length: string; customWords: string;
  language: string; customLanguage: string; instructions: string; preferred: string; blocked: string; autoPlan: boolean; autoOutline: boolean;
}
export const INITIAL: FormState = { topic: "", audience: "Developers", customAudience: "", style: "professional", depth: "standard", freshness: "30d", length: "standard", customWords: "1500",
  language: "en", customLanguage: "", instructions: "", preferred: "", blocked: "", autoPlan: false, autoOutline: false };

export const AUDIENCES = ["Beginners", "Developers", "Technical professionals", "Business professionals", "Researchers", "General readers"];
export const STYLES = [["professional", "Professional"], ["conversational", "Conversational"], ["technical", "Technical"], ["educational", "Educational"], ["analytical", "Analytical"], ["news", "News-style"], ["beginner", "Beginner-friendly"], ["thought_leadership", "Thought leadership"]] as const;
export const DEPTHS = [["quick", "Quick"], ["standard", "Standard"], ["deep", "Deep"]] as const;
export const FRESHNESS = [["24h", "Last 24 hours"], ["7d", "Last 7 days"], ["30d", "Last 30 days"], ["3m", "Last 3 months"], ["12m", "Last 12 months"], ["all", "Evergreen / historical"]] as const;
export const LENGTHS = [["short", "500–800 words"], ["standard", "1,000–1,500 words"], ["detailed", "1,500–2,500 words"], ["comprehensive", "2,500–4,000 words"], ["custom", "Custom"]] as const;
export const LANGUAGES = [["en", "English"], ["es", "Spanish"], ["fr", "French"], ["de", "German"], ["pt", "Portuguese"], ["it", "Italian"], ["hi", "Hindi"], ["ja", "Japanese"], ["other", "Other…"]] as const;

const DOMAIN = /^[a-z0-9.-]+\.[a-z]{2,}$/;
export const parseDomains = (s: string) => s.split(/[\s,;]+/).map((d) => d.trim().toLowerCase().replace(/^https?:\/\//, "").replace(/\/.*$/, "").replace(/^www\./, "")).filter(Boolean);

export function validate(f: FormState): Partial<Record<keyof FormState, string>> {
  const e: Partial<Record<keyof FormState, string>> = {};
  if (f.topic.trim().length < 5) e.topic = "Describe the topic in at least 5 characters.";
  if (f.topic.length > 1000) e.topic = "Keep the topic under 1,000 characters.";
  if (f.audience === "custom" && f.customAudience.trim().length < 2) e.customAudience = "Describe your audience.";
  if (f.length === "custom") { const n = Number(f.customWords); if (!Number.isInteger(n) || n < 300 || n > 6000) e.customWords = "Enter a whole number between 300 and 6,000."; }
  if (f.language === "other" && !/^[a-zA-Z]{2,3}(-[a-zA-Z0-9]+)?$/.test(f.customLanguage.trim())) e.customLanguage = "Use a language code such as pt-BR or nl.";
  for (const k of ["preferred", "blocked"] as const) { const bad = parseDomains(f[k]).find((d) => !DOMAIN.test(d)); if (bad) e[k] = `"${bad}" is not a valid domain.`; }
  const overlap = parseDomains(f.preferred).find((d) => parseDomains(f.blocked).includes(d));
  if (overlap) e.blocked = `${overlap} is both preferred and blocked.`;
  return e;
}

export function toPayload(f: FormState): BlogCreate {
  return {
    topic: f.topic.trim(), audience: f.audience === "custom" ? f.customAudience.trim() : f.audience, style: f.style, depth: f.depth, freshness: f.freshness,
    length: f.length, ...(f.length === "custom" ? { word_count: Number(f.customWords) } : {}), language: f.language === "other" ? f.customLanguage.trim() : f.language,
    instructions: f.instructions.trim(), preferred_domains: parseDomains(f.preferred), blocked_domains: parseDomains(f.blocked),
    auto_approve_plan: f.autoPlan, auto_approve_outline: f.autoOutline,
  };
}
