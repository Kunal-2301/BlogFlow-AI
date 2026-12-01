"use client";
import { useState } from "react";
import { Alert, Badge, Button, Card, Field, Input, Select, Spinner, cx, fmtDateTime, useToast } from "@/components/ui";
import { useAsync } from "@/hooks/useAsync";
import { ApiError, del, get, post } from "@/lib/api";
import { PLATFORM_NAMES } from "@/features/settings/ConnectPlatform";
import type { Blog, PublishedPost, PublishingAccount, PublishingJob, Validation } from "@/types/api";

async function download(blogId: string, format: "md" | "html" | "pdf") {
  const { tokens } = await import("@/lib/api");
  const r = await fetch(`/api/v1/blogs/${blogId}/export?format=${format}`, { headers: { Authorization: `Bearer ${tokens.access}` } });
  if (!r.ok) throw new ApiError(r.status, "export", (await r.json()).error?.message ?? "Export failed");
  const url = URL.createObjectURL(await r.blob()); const a = document.createElement("a"); a.href = url; a.download = `blog.${format}`; a.click(); URL.revokeObjectURL(url);
}

export function PublishPanel({ blog, onChange }: { blog: Blog; onChange: () => void }) {
  const toast = useToast();
  const ready = useAsync(() => get<Validation>(`/blogs/${blog.id}/publish/readiness`).catch(() => null), [blog.id, blog.updated_at, blog.status]);
  const accounts = useAsync(() => get<{ items: PublishingAccount[] }>("/publishing/accounts"), []);
  const pubs = useAsync(() => get<{ items: PublishedPost[] }>(`/blogs/${blog.id}/publications`), [blog.id, blog.status]);
  const jobs = useAsync(() => get<{ items: PublishingJob[] }>("/publishing/jobs?limit=20"), [blog.id, blog.status]);
  const [account, setAccount] = useState(""); const [when, setWhen] = useState(""); const [confirmed, setConfirmed] = useState(false); const [busy, setBusy] = useState(false);
  const acct = account || null;
  const platform = accounts.data?.items.find((a) => a.id === acct)?.platform ?? "native";
  const draftsOnly = platform === "kthedev"; // published from the site's own admin, never from here
  const where = platform === "webhook" ? "your website" : platform === "kthedev" ? "kthedev.com" : PLATFORM_NAMES[platform] ?? platform;
  async function run(fn: () => Promise<unknown>, ok: string) {
    setBusy(true);
    try { await fn(); toast("ok", ok); setConfirmed(false); onChange(); await Promise.all([pubs.reload(), jobs.reload(), ready.reload()]); }
    catch (e) { toast("danger", e instanceof ApiError ? e.message : "Action failed"); } finally { setBusy(false); }
  }
  const r = ready.data; const published = pubs.data?.items.find((p) => p.state === "published" && p.platform === platform);
  const sentDraft = draftsOnly ? pubs.data?.items.find((p) => p.platform === platform && p.state === "draft") : undefined;
  const mine = jobs.data?.items.filter((j) => j.blog_id === blog.id) ?? [];
  const pending = mine.find((j) => j.status === "pending");
  if (!r) return <div className="py-10 text-center">{ready.loading ? <Spinner /> : <Alert tone="neutral">Generate an article first.</Alert>}</div>;
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_340px]">
      <div className="space-y-4">
        <Card title="Publishing readiness">
          <Alert tone={r.ready ? "ok" : "danger"} title={r.ready ? "Ready to publish" : "Not ready: fix the critical items below"} />
          <ul className="mt-3 space-y-2 text-sm">{r.checks.map((c) => (
            <li key={c.id} className="flex gap-2"><span aria-hidden className={cx(c.passed ? "text-ok" : c.severity === "critical" ? "text-danger" : "text-warn")}>{c.passed ? "✓" : c.severity === "critical" ? "✕" : "!"}</span>
              <span><span className="sr-only">{c.passed ? "Passed" : c.severity === "critical" ? "Failed (critical)" : "Warning"}: </span>{c.label}{!c.passed && c.detail && <span className="block text-xs text-ink-faint">{c.detail}</span>}</span></li>))}</ul>
        </Card>
        <Card title="Publish">
          <Field label="Destination">{(id) => <Select id={id} value={account} onChange={(e) => setAccount(e.target.value)}><option value="">BlogFlow (native)</option>{accounts.data?.items.map((a) => <option key={a.id} value={a.id}>{a.label} · {PLATFORM_NAMES[a.platform] ?? a.platform}</option>)}</Select>}</Field>
          <p className="mt-1 text-xs text-ink-faint">Want it on your own site? <a className="text-accent underline" href="/settings">Connect your website</a> once, then pick it here.</p>
          <label className="mt-3 flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} /><span>I have reviewed this article and approve it for publication. <span className="text-ink-faint">AI-generated content is never published without this.</span></span></label>
          <div className="mt-3 flex flex-wrap gap-2">
            {!draftsOnly && <Button variant="primary" loading={busy} disabled={!confirmed || !r.ready} onClick={() => run(() => post(`/blogs/${blog.id}/publish`, { confirm: true, account_id: acct, republish: !!published }), published ? "Republished" : "Published")}>{published ? "Republish" : "Publish now"}</Button>}
            {acct && <Button variant={draftsOnly ? "primary" : undefined} loading={busy} disabled={!confirmed} onClick={() => run(() => post(`/blogs/${blog.id}/publish`, { confirm: true, account_id: acct, draft: true }), `Sent to ${where} as a draft`)}>{draftsOnly ? (sentDraft ? "Update draft on kthedev.com" : "Send as draft to kthedev.com") : "Publish as draft"}</Button>}
            {published && <Button variant="danger" loading={busy} onClick={() => { if (platform !== "hashnode" || window.confirm("Hashnode cannot unpublish posts: this DELETES the post on Hashnode (BlogFlow keeps your article). Continue?")) void run(() => post(`/blogs/${blog.id}/unpublish`, { account_id: acct }), platform === "hashnode" ? "Removed from Hashnode" : "Unpublished"); }}>{platform === "hashnode" ? "Remove from Hashnode" : "Unpublish"}</Button>}
          </div>
          {draftsOnly && <p className="mt-3 text-sm text-ink-soft">kthedev.com only receives drafts. Publish or schedule it from the site admin. Once it is live there, BlogFlow will not overwrite it.</p>}
          {sentDraft?.url && <p className="mt-2 text-sm">Draft is in <a className="text-accent underline" href={sentDraft.url} target="_blank" rel="noopener noreferrer">the site admin → Blog</a></p>}
          {published?.url && <p className="mt-3 text-sm">Live at <a className="text-accent underline" href={published.url} target="_blank" rel="noopener noreferrer">{published.url}</a></p>}
        </Card>
        {!draftsOnly && <Card title="Schedule">
          <Field label="Publish at (your local time)">{(id) => <Input id={id} type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} />}</Field>
          <div className="mt-3 flex gap-2">
            <Button loading={busy} disabled={!confirmed || !when || !r.ready} onClick={() => run(() => post(`/blogs/${blog.id}/schedule`, { confirm: true, account_id: acct, publish_at: new Date(when).toISOString() }), pending ? "Schedule updated" : "Scheduled")}>{pending ? "Change schedule" : "Schedule"}</Button>
            {pending && <Button loading={busy} onClick={() => run(() => del(`/blogs/${blog.id}/schedule`), "Schedule cancelled")}>Cancel schedule</Button>}
          </div>
          {pending && <p className="mt-2 text-sm text-ink-soft">Scheduled for {fmtDateTime(pending.scheduled_for)}. The server publishes it even if you close this tab; it re-checks readiness at that moment.</p>}
        </Card>}
      </div>
      <aside className="space-y-4">
        <Card title="Export"><div className="flex flex-wrap gap-2">{(["md", "html", "pdf"] as const).map((f) => <Button key={f} onClick={() => download(blog.id, f).catch((e) => toast("danger", e.message))}>{f === "md" ? "Markdown" : f.toUpperCase()}</Button>)}</div></Card>
        <Card title="Publishing activity">{mine.length ? <ul className="space-y-2 text-sm">{mine.map((j) => <li key={j.id}><Badge tone={j.status === "succeeded" ? "ok" : j.status === "failed" ? "danger" : "accent"}>{j.status}</Badge> {j.platform} · {j.scheduled_for ? fmtDateTime(j.scheduled_for) : j.mode}{j.error && <span className="block text-xs text-danger">{j.error}</span>}</li>)}</ul> : <p className="text-sm text-ink-soft">No publishing activity yet.</p>}</Card>
      </aside>
    </div>
  );
}
