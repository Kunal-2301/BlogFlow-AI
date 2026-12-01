"use client";
import Link from "next/link";
import { useState } from "react";
import { Alert, Badge, Button, Card, EmptyState, StatusBadge, Spinner, fmtDateTime, money } from "@/components/ui";
import { useAsync } from "@/hooks/useAsync";
import { get } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Blog, Page } from "@/types/api";

interface Overview { blogs: { total: number; by_status: Record<string, number>; generated: number; published: number; drafts: number; scheduled: number };
  avg_generation_seconds: number | null; avg_estimated_cost_per_article_usd: number | null; avg_tokens_per_article: number | null }
interface Usage { by_provider: { kind: string; provider: string; input_tokens: number; output_tokens: number; estimated_cost_usd: number }[] }

const FILTERS = [["", "All"], ["draft", "Draft"], ["researching", "Researching"], ["writing", "Writing"], ["review_required", "Review required"], ["published", "Published"], ["scheduled", "Scheduled"], ["failed", "Failed"]] as const;
const Stat = ({ label, value, hint }: { label: string; value: string | number; hint?: string }) => (
  <div className="rounded-lg border border-line bg-surface p-4 shadow-card"><p className="text-xs uppercase tracking-wide text-ink-faint">{label}</p><p className="mt-1 text-2xl font-semibold text-ink">{value}</p>{hint && <p className="mt-0.5 text-xs text-ink-faint">{hint}</p>}</div>
);

export default function Dashboard() {
  const { user } = useAuth(); const [status, setStatus] = useState("");
  const ov = useAsync(() => get<Overview>("/analytics/overview"), []);
  const usage = useAsync(() => get<Usage>("/analytics/usage"), []);
  const setup = useAsync(() => get<{ providers: { kind: string; api_key: string | null }[]; environment: { openai_key: boolean; gemini_key: boolean; tavily_key: boolean; brave_key: boolean; defaults: { llm_provider: string } } }>("/settings"), []);
  const s = setup.data;
  const llmReady = !s || s.providers.some((p) => p.kind === "llm" && p.api_key) || s.environment.openai_key || s.environment.gemini_key || s.environment.defaults.llm_provider === "ollama";
  const searchReady = !s || s.providers.some((p) => p.kind === "search" && p.api_key) || s.environment.tavily_key || s.environment.brave_key;
  const blogs = useAsync(() => get<Page<Blog>>(`/blogs?page_size=10${status ? `&status=${status}` : ""}`), [status]);
  const tokens = usage.data?.by_provider.filter((r) => r.kind === "llm").reduce((s, r) => s + r.input_tokens + r.output_tokens, 0) ?? 0;
  const cost = usage.data?.by_provider.reduce((s, r) => s + r.estimated_cost_usd, 0) ?? 0;
  const active = blogs.data?.items.filter((b) => ["researching", "writing"].includes(b.status)) ?? [];
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div><h1 className="text-2xl font-semibold text-ink">Welcome back{user?.display_name ? `, ${user.display_name.split(" ")[0]}` : ""}</h1><p className="text-sm text-ink-soft">Research smarter. Write better. Publish confidently.</p></div>
        <Link href="/blogs/new"><Button variant="primary">Create new blog</Button></Link>
      </div>
      {(!llmReady || !searchReady) && <Alert tone="warn" title="Finish setup to run research">Add {[!llmReady && "an LLM key (OpenAI or Gemini) or a local Ollama", !searchReady && "a search key (Tavily or Brave)"].filter(Boolean).join(" and ")} in <Link className="underline" href="/settings">Settings</Link>. BlogFlow never writes without real web research.</Alert>}
      {ov.error && <Alert tone="danger">{ov.error}</Alert>}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4 lg:grid-cols-6">
        <Stat label="Generated" value={ov.data?.blogs.generated ?? "—"} /><Stat label="Published" value={ov.data?.blogs.published ?? "—"} />
        <Stat label="Drafts" value={ov.data?.blogs.drafts ?? "—"} /><Stat label="Scheduled" value={ov.data?.blogs.scheduled ?? "—"} />
        <Stat label="Tokens used" value={tokens.toLocaleString()} hint="last 30 days" /><Stat label="Est. AI cost" value={money(cost)} hint="estimate, not billing" />
      </div>
      {active.length > 0 && (
        <Card title="Research in progress">
          <ul className="divide-y divide-line">{active.map((b) => (
            <li key={b.id} className="flex items-center justify-between py-2"><Link href={`/blogs/${b.id}`} className="flex items-center gap-2 text-sm font-medium text-ink hover:underline"><Spinner size={14} />{b.title}</Link><Badge tone="accent">{b.workflow_stage.replace(/_/g, " ")}</Badge></li>
          ))}</ul>
        </Card>
      )}
      <Card title="Recent articles" action={<Link href="/library" className="text-sm text-accent underline">View all</Link>}>
        <div className="mb-3 flex flex-wrap gap-1.5" role="group" aria-label="Filter by status">
          {FILTERS.map(([v, l]) => <button key={v} aria-pressed={status === v} onClick={() => setStatus(v)} className={`rounded-full border px-3 py-1 text-xs font-medium ${status === v ? "border-accent bg-accent-soft text-accent" : "border-line text-ink-soft hover:bg-canvas"}`}>{l}</button>)}
        </div>
        {blogs.loading ? <div className="py-6 text-center text-ink-soft"><Spinner /></div> : blogs.data && blogs.data.items.length ? (
          <ul className="divide-y divide-line">{blogs.data.items.map((b) => (
            <li key={b.id} className="flex flex-wrap items-center justify-between gap-2 py-3">
              <div><Link href={`/blogs/${b.id}`} className="font-medium text-ink hover:underline">{b.title || "Untitled"}</Link><p className="text-xs text-ink-faint">Updated {fmtDateTime(b.updated_at)}</p></div>
              <StatusBadge status={b.status} />
            </li>))}</ul>
        ) : <EmptyState title="No articles yet">Create your first blog and BlogFlow will research it from live sources.</EmptyState>}
      </Card>
    </div>
  );
}
