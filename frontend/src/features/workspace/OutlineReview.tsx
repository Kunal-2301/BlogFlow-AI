"use client";
import { useEffect, useState } from "react";
import { Alert, Badge, Button, Card, EmptyState, Input, Spinner, Textarea, useToast } from "@/components/ui";
import { ApiError, get, post, put } from "@/lib/api";
import type { Blog, Outline, OutlineSection } from "@/types/api";

export function moveSection(list: OutlineSection[], i: number, dir: -1 | 1): OutlineSection[] {
  const j = i + dir; if (j < 0 || j >= list.length) return list;
  const next = [...list]; [next[i], next[j]] = [next[j], next[i]]; return next;
}

export function OutlineReview({ blog, onChange }: { blog: Blog; onChange: () => void }) {
  const toast = useToast();
  const [o, setO] = useState<Outline | null>(null); const [missing, setMissing] = useState(false); const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false); const [feedback, setFeedback] = useState("");
  const waiting = blog.workflow_stage === "awaiting_outline_approval";
  const editable = ["awaiting_outline_approval", "outline_approved", "outlining"].includes(blog.workflow_stage);
  useEffect(() => { get<Outline>(`/blogs/${blog.id}/outline`).then((x) => { setO(x); setMissing(false); setDirty(false); }).catch((e) => { if (e instanceof ApiError && e.status === 404) setMissing(true); }); }, [blog.id, blog.workflow_stage]);
  if (missing) return <EmptyState title="No outline yet">The outline is generated after research and verification finish.</EmptyState>;
  if (!o) return <div className="py-10 text-center"><Spinner /></div>;
  const upd = (fn: (x: Outline) => Outline) => { setO(fn(o)); setDirty(true); };
  const setSec = (i: number, p: Partial<OutlineSection>) => upd((x) => ({ ...x, sections: x.sections.map((s, k) => (k === i ? { ...s, ...p } : s)) }));
  async function run(fn: () => Promise<unknown>, ok: string) { setBusy(true); try { await fn(); toast("ok", ok); onChange(); } catch (e) { toast("danger", e instanceof ApiError ? e.message : "Failed"); } finally { setBusy(false); } }
  const save = () => run(async () => { const saved = await put<Outline>(`/blogs/${blog.id}/outline`, { title: o.title, introduction_plan: o.introduction_plan, conclusion_plan: o.conclusion_plan,
    sections: o.sections.map(({ heading, level, key_points, source_ids, finding_ids, wants_table }) => ({ heading, level, key_points, source_ids, finding_ids, wants_table })) }); setO(saved); setDirty(false); }, "Outline saved");
  return (
    <div className="space-y-4">
      {o.approved_at ? <Alert tone="ok">Approved. The article is written from this outline.</Alert> : waiting ? <Alert tone="warn">Review and approve the outline to start writing. Nothing is written until you do.</Alert> : null}
      <Card title="Title & framing">
        <label className="text-sm font-medium" htmlFor="ol-title">Title</label>
        <Input id="ol-title" value={o.title} disabled={!editable} onChange={(e) => upd((x) => ({ ...x, title: e.target.value }))} />
        {o.alternative_titles.length > 0 && <div className="mt-2 flex flex-wrap gap-1.5 text-xs"><span className="text-ink-faint">Alternatives:</span>{o.alternative_titles.map((t) => <button key={t} disabled={!editable} onClick={() => upd((x) => ({ ...x, title: t }))} className="rounded-full border border-line px-2 py-0.5 hover:bg-canvas disabled:opacity-50">{t}</button>)}</div>}
        <p className="mt-3 text-sm text-ink-soft"><span className="font-medium text-ink">Search intent:</span> {o.search_intent} · <span className="font-medium text-ink">Angle:</span> {o.angle}</p>
        <label className="mt-3 block text-sm font-medium" htmlFor="ol-intro">Introduction plan</label>
        <Textarea id="ol-intro" rows={2} value={o.introduction_plan} disabled={!editable} onChange={(e) => upd((x) => ({ ...x, introduction_plan: e.target.value }))} />
      </Card>
      <ol className="space-y-2">
        {o.sections.map((s, i) => (
          <li key={s.id ?? i} className="rounded-lg border border-line bg-surface p-3 shadow-card" style={{ marginLeft: s.level === 3 ? 24 : 0 }}>
            <div className="flex flex-wrap items-center gap-2">
              <Badge>H{s.level}</Badge>
              <Input aria-label={`Heading ${i + 1}`} className="min-w-0 flex-1" value={s.heading} disabled={!editable} onChange={(e) => setSec(i, { heading: e.target.value })} />
              {editable && <div className="flex gap-1" role="group" aria-label={`Section ${i + 1} actions`}>
                <Button variant="ghost" aria-label="Move up" disabled={i === 0} onClick={() => upd((x) => ({ ...x, sections: moveSection(x.sections, i, -1) }))}>↑</Button>
                <Button variant="ghost" aria-label="Move down" disabled={i === o.sections.length - 1} onClick={() => upd((x) => ({ ...x, sections: moveSection(x.sections, i, 1) }))}>↓</Button>
                <Button variant="ghost" onClick={() => setSec(i, { level: s.level === 2 ? 3 : 2 })}>{s.level === 2 ? "Make H3" : "Make H2"}</Button>
                <Button variant="ghost" aria-label="Remove section" disabled={o.sections.length <= 1} onClick={() => upd((x) => ({ ...x, sections: x.sections.filter((_, k) => k !== i) }))}>Remove</Button></div>}
            </div>
            <ul className="mt-2 list-disc pl-6 text-sm text-ink-soft">{s.key_points.map((k) => <li key={k}>{k}</li>)}</ul>
            <p className="mt-1 text-xs text-ink-faint">{s.source_ids.length} research source{s.source_ids.length === 1 ? "" : "s"} · {s.finding_ids.length} verified finding{s.finding_ids.length === 1 ? "" : "s"}{s.wants_table ? " · comparison table" : ""}</p>
          </li>))}
      </ol>
      {editable && <Button onClick={() => upd((x) => ({ ...x, sections: [...x.sections, { level: 2, heading: "New section", key_points: [], source_ids: [], finding_ids: [], wants_table: false }] }))}>Add section</Button>}
      {!editable && !["outlining", "writing", "reviewing", "revising"].includes(blog.workflow_stage) && !["researching", "writing"].includes(blog.status) && (
        <Card title="Regenerate the outline">
          <p className="text-sm text-ink-soft">Builds a new outline from the verified research{blog.topic?.auto_approve_outline ? " and rewrites the article" : ", then pauses for your approval before rewriting the article"}. The current article stays in version history.</p>
          <div className="mt-3 flex flex-wrap gap-2"><Input aria-label="Outline feedback" className="min-w-48 flex-1" placeholder="What should change? (optional)" value={feedback} onChange={(e) => setFeedback(e.target.value)} />
            <Button loading={busy} onClick={() => run(() => post(`/blogs/${blog.id}/outline/regenerate`, { feedback }), "Regenerating the outline…")}>Regenerate outline</Button></div>
        </Card>)}
      {editable && (
        <div className="sticky bottom-3 flex flex-wrap items-center gap-2 rounded-lg border border-line bg-surface p-3 shadow-card">
          <Button loading={busy} disabled={!dirty} onClick={save}>Save changes</Button>
          {waiting && <Button variant="primary" loading={busy} disabled={dirty} title={dirty ? "Save your changes first" : undefined} onClick={() => run(() => post(`/blogs/${blog.id}/outline/approve`), "Outline approved. Writing…")}>Approve outline</Button>}
          {waiting && <><Input aria-label="Regeneration feedback" className="min-w-48 flex-1" placeholder="Feedback for a new outline (optional)" value={feedback} onChange={(e) => setFeedback(e.target.value)} />
            <Button loading={busy} onClick={() => run(() => post(`/blogs/${blog.id}/outline/regenerate`, { feedback }), "Regenerating the outline…")}>Regenerate</Button></>}
        </div>)}
    </div>
  );
}
