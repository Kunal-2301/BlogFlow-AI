"use client";
import { useEffect, useState } from "react";
import { Alert, Badge, Button, Card, EmptyState, Field, Input, Spinner, Textarea, cx, useToast } from "@/components/ui";
import { ApiError, get, post, put } from "@/lib/api";
import type { Blog, Seo } from "@/types/api";

const list = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);

export function SeoPanel({ blog, onChange }: { blog: Blog; onChange: () => void }) {
  const toast = useToast();
  const [s, setS] = useState<Seo | null>(null); const [missing, setMissing] = useState(false); const [busy, setBusy] = useState(false);
  useEffect(() => { get<Seo>(`/blogs/${blog.id}/seo`).then((x) => { setS(x); setMissing(false); }).catch((e) => e instanceof ApiError && e.status === 404 && setMissing(true)); }, [blog.id, blog.workflow_stage]);
  if (missing) return <EmptyState title="No SEO metadata yet">It is generated after the article is written.</EmptyState>;
  if (!s) return <div className="py-10 text-center"><Spinner /></div>;
  const set = (p: Partial<Seo>) => setS({ ...s, ...p });
  async function save() {
    setBusy(true);
    try { setS(await put<Seo>(`/blogs/${blog.id}/seo`, { seo_title: s!.seo_title, meta_description: s!.meta_description, slug: s!.slug, primary_keyword: s!.primary_keyword, secondary_keywords: s!.secondary_keywords,
      related_keywords: s!.related_keywords, tags: s!.tags, category: s!.category, og_title: s!.og_title, og_description: s!.og_description, image_alt: s!.image_alt })); toast("ok", "SEO saved"); onChange(); }
    catch (e) { toast("danger", e instanceof ApiError ? e.message : "Save failed"); } finally { setBusy(false); }
  }
  const passed = s.checklist.filter((c) => c.passed).length;
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
      <div className="space-y-4">
        <Card title="Search listing">
          <div className="rounded-md border border-line bg-canvas p-3"><p className="truncate text-lg text-[#1a0dab]">{s.seo_title || "SEO title"}</p><p className="text-xs text-ok">yourblog.com/{s.slug || "slug"}</p><p className="text-sm text-ink-soft">{s.meta_description || "Meta description"}</p></div>
          <div className="mt-4 grid gap-4">
            <Field label="SEO title" hint={`${s.seo_title.length}/60 characters`}>{(id) => <Input id={id} value={s.seo_title} onChange={(e) => set({ seo_title: e.target.value })} />}</Field>
            <Field label="Meta description" hint={`${s.meta_description.length}/160 characters`}>{(id) => <Textarea id={id} rows={2} value={s.meta_description} onChange={(e) => set({ meta_description: e.target.value })} />}</Field>
            <Field label="URL slug" hint="lowercase-with-hyphens">{(id) => <Input id={id} value={s.slug} onChange={(e) => set({ slug: e.target.value.toLowerCase().replace(/[^a-z0-9-]+/g, "-") })} />}</Field>
          </div>
        </Card>
        <Card title="Keywords & taxonomy">
          <div className="grid gap-4 md:grid-cols-2">
            <Field label="Primary keyword">{(id) => <Input id={id} value={s.primary_keyword} onChange={(e) => set({ primary_keyword: e.target.value })} />}</Field>
            <Field label="Category">{(id) => <Input id={id} value={s.category} onChange={(e) => set({ category: e.target.value })} />}</Field>
            <Field label="Secondary keywords" hint="comma-separated">{(id) => <Input id={id} value={s.secondary_keywords.join(", ")} onChange={(e) => set({ secondary_keywords: list(e.target.value) })} />}</Field>
            <Field label="Related keywords">{(id) => <Input id={id} value={s.related_keywords.join(", ")} onChange={(e) => set({ related_keywords: list(e.target.value) })} />}</Field>
            <Field label="Tags">{(id) => <Input id={id} value={s.tags.join(", ")} onChange={(e) => set({ tags: list(e.target.value) })} />}</Field>
            <Field label="Image alt text">{(id) => <Input id={id} value={s.image_alt} onChange={(e) => set({ image_alt: e.target.value })} />}</Field>
            <Field label="Open Graph title">{(id) => <Input id={id} value={s.og_title} onChange={(e) => set({ og_title: e.target.value })} />}</Field>
            <Field label="Open Graph description">{(id) => <Input id={id} value={s.og_description} onChange={(e) => set({ og_description: e.target.value })} />}</Field>
          </div>
        </Card>
        <Card title="Link suggestions">
          <p className="text-sm font-medium">Internal (topics to link to)</p><ul className="list-disc pl-5 text-sm text-ink-soft">{s.internal_link_suggestions.map((x) => <li key={x}>{x}</li>)}{!s.internal_link_suggestions.length && <li className="list-none text-ink-faint">None</li>}</ul>
          <p className="mt-3 text-sm font-medium">External (from your research sources)</p><ul className="list-disc pl-5 text-sm">{s.external_link_suggestions.map((x) => <li key={x.source_key}>{x.url ? <a className="text-accent underline" href={x.url} target="_blank" rel="noopener noreferrer">{x.title || x.url}</a> : x.source_key}</li>)}{!s.external_link_suggestions.length && <li className="list-none text-ink-faint">None</li>}</ul>
        </Card>
        <div className="flex gap-2"><Button variant="primary" loading={busy} onClick={save}>Save SEO</Button>
          <Button loading={busy} onClick={async () => { setBusy(true); try { setS(await post<Seo>(`/blogs/${blog.id}/seo/generate`)); toast("ok", "SEO regenerated"); } catch (e) { toast("danger", e instanceof ApiError ? e.message : "Failed"); } finally { setBusy(false); } }}>Regenerate with AI</Button></div>
      </div>
      <aside className="space-y-3">
        <Card title={`Checklist · ${passed}/${s.checklist.length}`}>
          <ul className="space-y-2 text-sm">{s.checklist.map((c) => <li key={c.id} className="flex gap-2"><span aria-hidden className={cx("mt-0.5", c.passed ? "text-ok" : "text-warn")}>{c.passed ? "✓" : "!"}</span><span><span className="sr-only">{c.passed ? "Passed: " : "Needs attention: "}</span>{c.label}{c.detail && <span className="block text-xs text-ink-faint">{c.detail}</span>}</span></li>)}</ul>
        </Card>
        <Alert tone="neutral">{s.note}</Alert><Badge>Rule-based checks, not ranking predictions</Badge>
      </aside>
    </div>
  );
}
