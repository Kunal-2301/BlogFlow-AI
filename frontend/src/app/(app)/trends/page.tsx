"use client";
import { useState } from "react";
import { Alert, Badge, Button, Card, EmptyState, Input, Spinner, fmtDateTime, useToast } from "@/components/ui";
import { useAsync } from "@/hooks/useAsync";
import { ApiError, del, get, post } from "@/lib/api";
import { useRouter } from "next/navigation";

interface Item { title: string; url: string; domain: string; published_at: string | null; date_status: string }
interface TopicResult { topic: string; retrieved_at: string; window: string; items: Item[]; coverage: { items: number; distinct_publishers: number; clusters: number }; clusters: { headline: string; size: number; publishers: string[] }[]; note: string }
interface Discovery { topics: TopicResult[]; suggested_angles: { topic: string; angle: string; why_relevant: string; based_on_urls: string[] }[]; errors: { topic: string; error: string }[] }

export default function Trends() {
  const toast = useToast(); const router = useRouter();
  const topics = useAsync(() => get<{ items: { id: string; topic: string }[] }>("/trends/topics"), []);
  const [name, setName] = useState(""); const [busy, setBusy] = useState(false); const [d, setD] = useState<Discovery | null>(null); const [err, setErr] = useState<string | null>(null);
  async function follow() { if (!name.trim()) return; try { await post("/trends/topics", { topic: name }); setName(""); await topics.reload(); } catch (e) { toast("danger", e instanceof ApiError ? e.message : "Failed"); } }
  async function discover() { setBusy(true); setErr(null); try { setD(await post<Discovery>("/trends/discover", {})); } catch (e) { setErr(e instanceof ApiError ? e.message : "Discovery failed"); } finally { setBusy(false); } }
  async function write(topic: string, instructions: string) {
    try { const b = await post<{ id: string }>("/blogs", { topic, instructions, audience: "General readers", style: "professional", depth: "standard", freshness: "7d", length: "standard", language: "en", preferred_domains: [], blocked_domains: [], auto_approve_plan: false, auto_approve_outline: false }); router.push(`/blogs/${b.id}`); }
    catch (e) { toast("danger", e instanceof ApiError ? e.message : "Failed"); }
  }
  return (
    <div className="space-y-4">
      <div><h1 className="text-2xl font-semibold">Trend discovery</h1><p className="text-sm text-ink-soft">Live news searches for the topics you follow. Coverage counts show how much recent reporting exists; they are not a popularity ranking. Nothing is published automatically.</p></div>
      <Card title="Followed topics">
        <div className="flex flex-wrap gap-2">{topics.data?.items.map((t) => <span key={t.id} className="inline-flex items-center gap-1 rounded-full border border-line px-3 py-1 text-sm">{t.topic}<button aria-label={`Unfollow ${t.topic}`} className="text-ink-faint hover:text-danger" onClick={async () => { await del(`/trends/topics/${t.id}`); await topics.reload(); }}>×</button></span>)}{!topics.data?.items.length && <span className="text-sm text-ink-faint">e.g. Agentic AI, Large Language Models, AI security</span>}</div>
        <div className="mt-3 flex gap-2"><Input aria-label="Topic to follow" className="max-w-xs" placeholder="Follow a topic" value={name} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === "Enter" && void follow()} /><Button onClick={follow}>Follow</Button><Button variant="primary" loading={busy} disabled={!topics.data?.items.length} onClick={discover}>Discover now</Button></div>
      </Card>
      {err && <Alert tone="danger">{err}</Alert>}
      {busy && <div className="py-6 text-center"><Spinner /></div>}
      {d?.errors.map((e) => <Alert key={e.topic} tone="warn">{e.topic}: {e.error}</Alert>)}
      {d?.suggested_angles.length ? <Card title="Suggested angles"><p className="mb-2 text-xs text-ink-faint">AI suggestions grounded in the retrieved headlines below. Review before writing.</p>
        <ul className="space-y-3">{d.suggested_angles.map((a) => <li key={a.angle} className="text-sm"><p className="font-medium">{a.angle}</p><p className="text-ink-soft">{a.why_relevant}</p><Button className="mt-1" onClick={() => write(a.angle, `Based on recent coverage of ${a.topic}.`)}>Start this blog</Button></li>)}</ul></Card> : null}
      {d?.topics.map((t) => (
        <Card key={t.topic} title={t.topic} action={<span className="text-xs text-ink-faint">retrieved {fmtDateTime(t.retrieved_at)} · window {t.window}</span>}>
          <div className="mb-2 flex gap-1.5"><Badge tone="accent">{t.coverage.items} articles</Badge><Badge>{t.coverage.distinct_publishers} publishers</Badge><Badge>{t.coverage.clusters} stories</Badge></div>
          <ul className="space-y-1.5 text-sm">{t.items.map((i) => <li key={i.url}><a className="text-accent underline" href={i.url} target="_blank" rel="noopener noreferrer">{i.title}</a> <span className="text-xs text-ink-faint">{i.domain} · {i.published_at ? fmtDateTime(i.published_at) : "date unknown"}</span></li>)}</ul>
        </Card>))}
      {!d && !busy && <EmptyState title="No discovery run yet">Follow a topic and press “Discover now”.</EmptyState>}
    </div>
  );
}
