"use client";
import { useState } from "react";
import { Alert, Card, Select, Spinner, money } from "@/components/ui";
import { useAsync } from "@/hooks/useAsync";
import { get } from "@/lib/api";

interface Overview { blogs: { total: number; generated: number; published: number; drafts: number; scheduled: number }; avg_generation_seconds: number | null; avg_sources_per_article: number | null;
  source_freshness: { measured_sources: number; median_age_days: number | null; unknown_date_sources: number }; publishing: { success_rate: number | null; jobs: Record<string, number> };
  agents: { executions: number; failure_rate: number | null }; avg_tokens_per_article: number | null; avg_estimated_cost_per_article_usd: number | null }
interface Usage { by_provider: { kind: string; provider: string; model: string | null; calls: number; input_tokens: number; output_tokens: number; units: number; estimated_cost_usd: number }[]; trend: { date: string; tokens: number; estimated_cost_usd: number }[] }
const na = (v: number | null | undefined, f: (n: number) => string = String) => (v === null || v === undefined ? "—" : f(v));
const Row = ({ k, v }: { k: string; v: string }) => <div className="flex justify-between border-b border-line py-1.5 text-sm last:border-0"><dt className="text-ink-soft">{k}</dt><dd className="font-medium">{v}</dd></div>;

export default function Analytics() {
  const [days, setDays] = useState(30);
  const ov = useAsync(() => get<Overview>("/analytics/overview"), []);
  const us = useAsync(() => get<Usage>(`/analytics/usage?start=${encodeURIComponent(new Date(Date.now() - days * 86400_000).toISOString())}`), [days]);
  const max = Math.max(1, ...(us.data?.trend.map((t) => t.tokens) ?? [1]));
  if (ov.loading) return <div className="py-16 text-center"><Spinner size={22} /></div>;
  const o = ov.data;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2"><h1 className="text-2xl font-semibold">Analytics</h1>
        <Select aria-label="Date range" className="w-40" value={days} onChange={(e) => setDays(Number(e.target.value))}><option value={7}>Last 7 days</option><option value={30}>Last 30 days</option><option value={90}>Last 90 days</option></Select></div>
      <Alert tone="neutral">Every figure comes from your stored runs. “—” means there is not enough data to compute it. Costs are estimates from token counts, not billing values.</Alert>
      {o && <div className="grid gap-4 md:grid-cols-2">
        <Card title="Content"><dl><Row k="Blogs generated" v={String(o.blogs.generated)} /><Row k="Published" v={String(o.blogs.published)} /><Row k="Drafts" v={String(o.blogs.drafts)} /><Row k="Scheduled" v={String(o.blogs.scheduled)} />
          <Row k="Avg generation time" v={na(o.avg_generation_seconds, (n) => `${Math.round(n / 60 * 10) / 10} min`)} /><Row k="Avg sources per article" v={na(o.avg_sources_per_article)} /></dl></Card>
        <Card title="Quality & reliability"><dl><Row k="Median source age" v={na(o.source_freshness.median_age_days, (n) => `${n} days`)} /><Row k="Sources with unknown date" v={String(o.source_freshness.unknown_date_sources)} />
          <Row k="Agent failure rate" v={na(o.agents.failure_rate, (n) => `${(n * 100).toFixed(1)}%`)} /><Row k="Publishing success rate" v={na(o.publishing.success_rate, (n) => `${(n * 100).toFixed(0)}%`)} />
          <Row k="Avg tokens per article" v={na(o.avg_tokens_per_article, (n) => n.toLocaleString())} /><Row k="Avg est. cost per article" v={na(o.avg_estimated_cost_per_article_usd, money)} /></dl></Card></div>}
      <Card title="Token usage trend">{us.data?.trend.length ? <div className="flex h-36 items-end gap-1" role="img" aria-label="Daily token usage">{us.data.trend.map((t) => <div key={t.date} title={`${t.date}: ${t.tokens.toLocaleString()} tokens, ${money(t.estimated_cost_usd)}`} className="flex-1 rounded-t bg-accent/70" style={{ height: `${Math.max(3, (t.tokens / max) * 100)}%` }} />)}</div> : <p className="text-sm text-ink-soft">No usage in this period.</p>}</Card>
      <Card title="Usage by provider"><div className="overflow-x-auto"><table className="w-full text-sm"><thead><tr className="text-left text-xs uppercase text-ink-faint"><th className="py-1 pr-3">Kind</th><th className="pr-3">Provider</th><th className="pr-3">Model</th><th className="pr-3 text-right">Calls</th><th className="pr-3 text-right">Tokens</th><th className="text-right">Est. cost</th></tr></thead>
        <tbody>{us.data?.by_provider.map((r, i) => <tr key={i} className="border-t border-line"><td className="py-1.5 pr-3">{r.kind}</td><td className="pr-3">{r.provider}</td><td className="pr-3">{r.model ?? "—"}</td><td className="pr-3 text-right">{r.calls}</td><td className="pr-3 text-right">{(r.input_tokens + r.output_tokens).toLocaleString()}</td><td className="text-right">{money(r.estimated_cost_usd)}</td></tr>)}</tbody></table>
        {!us.data?.by_provider.length && <p className="py-2 text-sm text-ink-soft">No usage recorded.</p>}</div></Card>
    </div>
  );
}
