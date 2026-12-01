export type BlogStatus = "researching" | "writing" | "review_required" | "draft" | "approved" | "scheduled" | "published" | "archived" | "failed";

export interface User { id: string; email: string; display_name: string; role: "user" | "admin"; created_at: string }
export interface TokenPair { access_token: string; refresh_token: string; user: User }

export interface Topic {
  topic: string; audience: string; style: string; depth: string; freshness: string; length_target: string; word_count_target: number;
  language: string; instructions: string; preferred_domains: string[]; blocked_domains: string[]; auto_approve_plan: boolean; auto_approve_outline: boolean;
}
export interface Blog { id: string; title: string; status: BlogStatus; workflow_stage: string; category: string | null; created_at: string; updated_at: string; topic: Topic | null }
export interface Page<T> { items: T[]; total: number; page: number; page_size: number }

export interface BlogCreate {
  topic: string; audience: string; style: string; depth: string; freshness: string; length: string; word_count?: number; language: string;
  instructions: string; preferred_domains: string[]; blocked_domains: string[]; auto_approve_plan: boolean; auto_approve_outline: boolean;
}

export interface Source {
  id: string; key: string; title: string; url: string; domain: string; publisher: string | null; published_at: string | null; date_status: "verified" | "reported" | "unknown";
  retrieved_at: string | null; snippet: string; excluded: boolean; duplicate_of: string | null; extraction_status: string; extraction_detail: string | null;
  prompt_injection_flags: number; confidence: "high" | "medium" | "low" | "unusable" | null; relevance: string | null; source_type: string | null; rationale: string | null;
  usable: boolean; verification: Record<string, number>; cited_as: number | null; used_in_sections: string[]; key_statistics: string[];
}
export interface Finding { id: string; kind: string; statement: string; theme: string; sources: string[]; verification: { status: string; resolution: string; notes: string; evidence_quote: string | null } | null }

export interface ResearchStatus {
  status: string; stage: string; job: { id: string; status: string; attempts: number; error: string | null; started_at: string | null; finished_at: string | null } | null;
  plan: { version: number; category: string; objective: string; subtopics: string[]; research_questions: string[]; freshness_notes: string; expected_structure: string[]; approved_at: string | null } | null;
  queries: { query: string; kind: string; round: number; status: string; results: number; error: string | null }[];
  usage: { input_tokens: number; output_tokens: number; estimated_cost_usd: number; cost_is_estimate: boolean };
}
export interface WorkflowEvent { id: number; type: string; agent: string | null; message: string; data: Record<string, unknown>; at: string }

export interface OutlineSection { id?: string; position?: number; level: number; heading: string; key_points: string[]; source_ids: string[]; finding_ids: string[]; wants_table: boolean }
export interface Outline { id: string; version: number; title: string; alternative_titles: string[]; search_intent: string; angle: string; introduction_plan: string; conclusion_plan: string; approved_at: string | null; sections: OutlineSection[] }

export interface Reference { number: number; title: string; publisher: string | null; url: string; published: string | null; date_status: string }
export interface Check { id: string; label: string; passed: boolean; detail: string; severity: "critical" | "warning" }
export interface Validation { ready: boolean; checks: Check[] }
export interface Article {
  id: string; title: string; body_markdown: string; summary: string; faq: { question: string; answer: string }[]; social_description: string; word_count: number;
  version: number; reading_minutes?: number; references?: Reference[]; editorial_review: EditorialReview | null; validation_report: Validation | null;
}
export interface EditorialReview { verdict: string; assessment: string; issues: { severity: string; category: string; description: string; suggestion: string; location: string }[]; integrity_notes?: string[] }
export interface Seo {
  seo_title: string; meta_description: string; slug: string; primary_keyword: string; secondary_keywords: string[]; related_keywords: string[]; tags: string[]; category: string;
  internal_link_suggestions: string[]; external_link_suggestions: { source_key: string; url: string | null; title?: string | null }[]; og_title: string; og_description: string;
  image_alt: string; checklist: { id: string; label: string; passed: boolean; detail: string }[]; note: string;
}
export interface Image { id: string; origin: string; prompt: string | null; provider: string | null; alt_text: string; is_selected: boolean; url: string }
export interface Version { version: number; origin: string; note: string | null; title: string; created_at: string; words: number }
export interface RewriteResult { original: string; suggestion: string; warnings: string[]; applied: false }
export interface PublishedPost { id: string; platform: string; state: string; url: string | null; external_id: string | null; published_at: string | null }
export interface PublishingJob { id: string; blog_id: string; title: string; platform: string; mode: string; status: string; scheduled_for: string | null; attempts: number; error: string | null }
export interface PublishingAccount { id: string; platform: string; label: string; base_url: string; username: string | null; has_secret: boolean; signing_secret?: string }
export interface SiteDetection { platform: "wordpress" | "webhook" | "ghost" | "devto" | "hashnode"; reachable: boolean; site_url: string; suggested_endpoint?: string }
export interface ApiErrorBody { error: { code: string; message: string; details?: unknown } }
