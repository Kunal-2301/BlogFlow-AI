"use client";
import { useState } from "react";
import { Alert, Badge, Button, Card, EmptyState, Spinner, fmtDate, fmtDateTime, useToast, type Tone } from "@/components/ui";
import { useAsync } from "@/hooks/useAsync";
import { ApiError, get, patch, post } from "@/lib/api";
import type { Finding, Source } from "@/types/api";

const CONF: Record<string, Tone> = { high: "ok", medium: "accent", low: "warn", unusable: "danger" };
const DATE: Record<string, { tone: Tone; label: string }> = { verified: { tone: "ok", label: "verified date" }, reported: { tone: "warn", label: "date reported by search" }, unknown: { tone: "neutral", label: "date unknown" } };

export function SourcesPanel({ blogId, canRerun = false, onChange }: { blogId: string; canRerun?: boolean; onChange?: () => void }) {
  const toast = useToast();
  const src = useAsync(() => get<{ items: Source[] }>(`/blogs/${blogId}/sources`), [blogId]);
  const fnd = useAsync(() => get<{ items: Finding[] }>(`/blogs/${blogId}/findings`), [blogId]);
  const [changed, setChanged] = useState(false); const [rerunning, setRerunning] = useState(false);
  const [open, setOpen] = useState<string | null>(null); const [view, setView] = useState<"sources" | "findings">("sources");
  async function toggle(s: Source) {
    try { await patch(`/blogs/${blogId}/sources/${s.id}`, { excluded: !s.excluded }); toast("neutral", s.excluded ? "Source re-included" : "Source excluded (kept in history)"); setChanged(true); await src.reload(); }
    catch (e) { toast("danger", e instanceof ApiError ? e.message : "Failed"); }
  }
  if (src.loading) return <div className="py-10 text-center"><Spinner /></div>;
  if (!src.data?.items.length) return <EmptyState title="No sources yet">Sources appear here as the research agents find them.</EmptyState>;
  return (
    <div className="space-y-3">
      <div className="flex gap-2" role="group" aria-label="View"><Button variant={view === "sources" ? "primary" : "secondary"} onClick={() => setView("sources")}>Sources ({src.data.items.length})</Button><Button variant={view === "findings" ? "primary" : "secondary"} onClick={() => setView("findings")}>Findings ({fnd.data?.items.length ?? 0})</Button></div>
      {changed && canRerun ? (
        <Alert tone="warn" title="Your source selection changed">
          Re-run the analysis to rebuild findings, verification, outline and article from the current sources. Search and extraction are not repeated; the current article stays in version history.
          <div className="mt-2"><Button variant="primary" loading={rerunning} onClick={async () => {
            setRerunning(true);
            try { await post(`/blogs/${blogId}/research/reanalyze`); toast("ok", "Re-running analysis…"); setChanged(false); onChange?.(); }
            catch (e) { toast("danger", e instanceof ApiError ? e.message : "Failed"); } finally { setRerunning(false); }
          }}>Re-run analysis</Button></div>
        </Alert>
      ) : <Alert tone="neutral">Excluded sources stay in your research history but are ignored by later stages.{canRerun ? " After changing the selection you can re-run the analysis." : ""}</Alert>}
      {view === "sources" ? (
        <ul className="space-y-2">{src.data.items.map((s) => (
          <li key={s.id} className={`rounded-lg border border-line bg-surface p-3 shadow-card ${s.excluded ? "opacity-60" : ""}`}>
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="text-xs text-ink-faint">{s.key} · {s.publisher ?? s.domain}</p>
                <a href={s.url} target="_blank" rel="noopener noreferrer" className="font-medium text-ink hover:underline">{s.title || s.url}</a>
                <p className="mt-0.5 text-xs text-ink-faint">Published {fmtDate(s.published_at)} · retrieved {fmtDateTime(s.retrieved_at)}</p>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <Badge tone={DATE[s.date_status].tone}>{DATE[s.date_status].label}</Badge>
                {s.confidence && <Badge tone={CONF[s.confidence]}>{s.confidence}</Badge>}
                <Badge tone={s.extraction_status === "ok" ? "ok" : "warn"} title={s.extraction_detail ?? undefined}>{s.extraction_status === "ok" ? "content extracted" : s.extraction_status.replace(/_/g, " ")}</Badge>
                {s.prompt_injection_flags > 0 && <Badge tone="danger" title="Instruction-like text was found on this page and removed before use">injection filtered</Badge>}
                {s.cited_as && <Badge tone="accent">cited [{s.cited_as}]</Badge>}
              </div>
            </div>
            <div className="mt-2 flex gap-2 text-sm">
              <Button variant="ghost" onClick={() => setOpen(open === s.id ? null : s.id)} aria-expanded={open === s.id}>{open === s.id ? "Hide details" : "Details"}</Button>
              <Button variant="ghost" onClick={() => toggle(s)}>{s.excluded ? "Include" : "Exclude"}</Button>
            </div>
            {open === s.id && (
              <div className="mt-2 space-y-2 border-t border-line pt-2 text-sm">
                {s.rationale && <p><span className="font-medium">Assessment:</span> {s.rationale} <span className="text-ink-faint">({s.source_type ?? "unknown"} source, relevance {s.relevance ?? "?"})</span></p>}
                {Object.keys(s.verification).length > 0 && <p><span className="font-medium">Claim verification:</span> {Object.entries(s.verification).map(([k, v]) => `${v} ${k.replace(/_/g, " ")}`).join(", ")}</p>}
                {s.used_in_sections.length > 0 ? <p><span className="font-medium">Used in sections:</span> {s.used_in_sections.join(" · ")}</p> : <p className="text-ink-faint">Not used by any outline section.</p>}
                {s.key_statistics.length > 0 && <div><p className="font-medium">Statistics found on the page</p><ul className="list-disc pl-5 text-xs text-ink-soft">{s.key_statistics.map((x) => <li key={x}>{x}</li>)}</ul></div>}
              </div>)}
          </li>))}</ul>
      ) : (
        <ul className="space-y-2">{fnd.data?.items.map((f) => (
          <li key={f.id} className="rounded-lg border border-line bg-surface p-3 text-sm shadow-card">
            <div className="mb-1 flex flex-wrap gap-1.5"><Badge>{f.kind.replace(/_/g, " ")}</Badge>{f.verification && <Badge tone={f.verification.status === "verified" ? "ok" : f.verification.status === "partially_supported" ? "warn" : "danger"}>{f.verification.status.replace(/_/g, " ")}</Badge>}{f.sources.map((k) => <Badge key={k} tone="accent">{k}</Badge>)}</div>
            <p>{f.statement}</p>
            {f.verification?.evidence_quote && <blockquote className="mt-1 border-l-2 border-line pl-2 text-xs text-ink-soft">“{f.verification.evidence_quote}”</blockquote>}
            {f.verification?.notes && <p className="mt-1 text-xs text-ink-faint">{f.verification.notes}</p>}
          </li>))}</ul>)}
    </div>
  );
}
