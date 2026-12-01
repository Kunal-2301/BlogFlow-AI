"use client";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Alert, Button, Card, Field, Input, Select, Textarea } from "@/components/ui";
import { AUDIENCES, DEPTHS, FRESHNESS, INITIAL, LANGUAGES, LENGTHS, STYLES, toPayload, validate, type FormState } from "@/features/newBlogForm";
import { ApiError, post } from "@/lib/api";
import type { Blog } from "@/types/api";

export default function NewBlogPage() {
  const router = useRouter();
  const [f, setF] = useState<FormState>(INITIAL);
  const [errors, setErrors] = useState<ReturnType<typeof validate>>({});
  const [busy, setBusy] = useState(false); const [serverErr, setServerErr] = useState<string | null>(null);
  const [costGate, setCostGate] = useState<{ blogId: string; message: string } | null>(null);
  const set = <K extends keyof FormState>(k: K, v: FormState[K]) => setF((x) => ({ ...x, [k]: v }));

  async function start(blogId: string, confirm: boolean) {
    try { await post(`/blogs/${blogId}/research/start`, { confirm_cost: confirm }); router.push(`/blogs/${blogId}`); }
    catch (e) {
      if (e instanceof ApiError && e.code === "cost_confirmation_required") { setCostGate({ blogId, message: e.message }); return; }
      if (e instanceof ApiError && e.code === "budget_exceeded") { setServerErr(e.message); return; }
      throw e;
    }
  }
  async function submit(e: FormEvent) {
    e.preventDefault(); setServerErr(null);
    const v = validate(f); setErrors(v); if (Object.keys(v).length) return;
    setBusy(true);
    try { const blog = await post<Blog>("/blogs", toPayload(f)); await start(blog.id, false); }
    catch (x) { setServerErr(x instanceof ApiError ? x.message : "Could not create the blog"); } finally { setBusy(false); }
  }
  return (
    <form onSubmit={submit} noValidate className="mx-auto max-w-3xl space-y-6">
      <div><h1 className="text-2xl font-semibold">Create a new blog</h1><p className="text-sm text-ink-soft">BlogFlow researches live sources, verifies claims, and drafts from what it can support. Every setting below changes what the agents do.</p></div>
      {serverErr && <Alert tone="danger">{serverErr}</Alert>}
      {costGate && <Alert tone="warn" title="Confirm estimated cost"><p>{costGate.message}</p><div className="mt-2 flex gap-2"><Button variant="primary" onClick={() => start(costGate.blogId, true)}>Proceed anyway</Button><Button onClick={() => router.push(`/blogs/${costGate.blogId}`)}>Review first</Button></div></Alert>}
      <Card title="Topic">
        <Field label="What should the blog be about?" error={errors.topic} hint="Natural language is fine, e.g. “How agentic AI is transforming software development in 2026”.">
          {(id, d) => <Textarea id={id} aria-describedby={d} aria-invalid={!!errors.topic} value={f.topic} onChange={(e) => set("topic", e.target.value)} rows={3} maxLength={1000} />}
        </Field>
        <div className="mt-4"><Field label="Additional instructions" hint="Angle, must-cover points, things to avoid.">{(id) => <Textarea id={id} value={f.instructions} onChange={(e) => set("instructions", e.target.value)} rows={3} maxLength={4000} />}</Field></div>
      </Card>
      <Card title="Audience & style">
        <div className="grid gap-4 md:grid-cols-2">
          <Field label="Target audience" error={errors.customAudience}>{(id, d) => (<>
            <Select id={id} value={f.audience} onChange={(e) => set("audience", e.target.value)}>{AUDIENCES.map((a) => <option key={a}>{a}</option>)}<option value="custom">Custom audience…</option></Select>
            {f.audience === "custom" && <Input aria-label="Custom audience" aria-describedby={d} className="mt-2" placeholder="e.g. DevOps leads at mid-size SaaS companies" value={f.customAudience} onChange={(e) => set("customAudience", e.target.value)} />}</>)}
          </Field>
          <Field label="Writing style">{(id) => <Select id={id} value={f.style} onChange={(e) => set("style", e.target.value)}>{STYLES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>}</Field>
          <Field label="Article length" error={errors.customWords}>{(id, d) => (<>
            <Select id={id} value={f.length} onChange={(e) => set("length", e.target.value)}>{LENGTHS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>
            {f.length === "custom" && <Input aria-label="Custom word count" aria-describedby={d} className="mt-2" inputMode="numeric" value={f.customWords} onChange={(e) => set("customWords", e.target.value)} />}</>)}
          </Field>
          <Field label="Language" error={errors.customLanguage}>{(id, d) => (<>
            <Select id={id} value={f.language} onChange={(e) => set("language", e.target.value)}>{LANGUAGES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>
            {f.language === "other" && <Input aria-label="Language code" aria-describedby={d} className="mt-2" placeholder="pt-BR" value={f.customLanguage} onChange={(e) => set("customLanguage", e.target.value)} />}</>)}
          </Field>
        </div>
      </Card>
      <Card title="Research">
        <div className="grid gap-4 md:grid-cols-2">
          <Field label="Research depth" hint="Deep reads more sources and costs more.">{(id) => <Select id={id} value={f.depth} onChange={(e) => set("depth", e.target.value)}>{DEPTHS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>}</Field>
          <Field label="Freshness" hint="Sources with a verified date outside this window are not used.">{(id) => <Select id={id} value={f.freshness} onChange={(e) => set("freshness", e.target.value)}>{FRESHNESS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>}</Field>
          <Field label="Preferred domains" error={errors.preferred} hint="Optional, comma-separated. Boosted in ranking.">{(id, d) => <Input id={id} aria-describedby={d} placeholder="openai.com, arxiv.org" value={f.preferred} onChange={(e) => set("preferred", e.target.value)} />}</Field>
          <Field label="Blocked domains" error={errors.blocked} hint="Optional. Never searched or used.">{(id, d) => <Input id={id} aria-describedby={d} value={f.blocked} onChange={(e) => set("blocked", e.target.value)} />}</Field>
        </div>
        <fieldset className="mt-4 space-y-2"><legend className="text-sm font-medium">Human review</legend>
          <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={!f.autoPlan} onChange={(e) => set("autoPlan", !e.target.checked)} /><span>Pause for my approval of the research plan <span className="text-ink-faint">(recommended)</span></span></label>
          <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={!f.autoOutline} onChange={(e) => set("autoOutline", !e.target.checked)} /><span>Pause for my approval of the outline before writing <span className="text-ink-faint">(recommended)</span></span></label>
          <p className="text-xs text-ink-faint">Publishing always requires your explicit action, regardless of these settings.</p>
        </fieldset>
      </Card>
      <div className="flex justify-end"><Button type="submit" variant="primary" loading={busy}>Generate blog</Button></div>
    </form>
  );
}
