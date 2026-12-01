"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Badge, Button, Card, EmptyState, Spinner, fmtDateTime, useToast } from "@/components/ui";
import { BlogEditor, type EditorApi } from "@/editor/BlogEditor";
import { SuggestionBar } from "@/editor/SuggestionBar";
import { countWords, readingMinutes } from "@/editor/markdown";
import { ApiError, get, post, put } from "@/lib/api";
import type { Article, Blog, Image, RewriteResult, Version } from "@/types/api";

type Save = "saved" | "dirty" | "saving" | "conflict" | "error";

export function EditorPanel({ blog, onChange }: { blog: Blog; onChange: () => void }) {
  const toast = useToast();
  const [a, setA] = useState<Article | null>(null); const [missing, setMissing] = useState(false);
  const [save, setSave] = useState<Save>("saved"); const [words, setWords] = useState(0); const [shownVersion, setShownVersion] = useState(1);
  const [fix, setFix] = useState<(RewriteResult & { base_version: number }) | null>(null); const [fixing, setFixing] = useState<number | null>(null);
  const [versions, setVersions] = useState<Version[] | null>(null); const [images, setImages] = useState<Image[]>([]);
  const md = useRef(""); const origin = useRef<"user_edit" | "ai_edit_accepted">("user_edit"); const ver = useRef(0); const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const api = useRef<EditorApi | null>(null); const [editorKey, setEditorKey] = useState(0); const [title, setTitle] = useState("");
  const live = ["researching", "writing"].includes(blog.status) && !blog.workflow_stage.startsWith("awaiting");

  const load = useCallback(async () => {
    try { const x = await get<Article>(`/blogs/${blog.id}/content`); setA(x); setTitle(x.title); md.current = x.body_markdown; ver.current = x.version; setShownVersion(x.version); setWords(countWords(x.body_markdown)); setSave("saved"); setEditorKey((k) => k + 1); }
    catch (e) { if (e instanceof ApiError && e.status === 404) setMissing(true); }
    setImages((await get<{ items: Image[] }>(`/blogs/${blog.id}/images`).catch(() => ({ items: [] }))).items);
  }, [blog.id]);
  const finished = blog.workflow_stage === "ready_for_review";
  // eslint-disable-next-line react-hooks/set-state-in-effect -- load-on-mount; reload once when the workflow finishes writing
  useEffect(() => { void load(); }, [load, finished]);

  const persist = useCallback(async (autosave: boolean) => {
    setSave("saving");
    try {
      const r = await put<{ version: number; word_count: number }>(`/blogs/${blog.id}/content`, { title, body_markdown: md.current, base_version: ver.current, origin: origin.current, autosave });
      ver.current = r.version; setShownVersion(r.version); origin.current = "user_edit"; setSave("saved"); if (!autosave) { toast("ok", `Saved as version ${r.version}`); onChange(); }
    } catch (e) { if (e instanceof ApiError && e.code === "version_conflict") setSave("conflict"); else { setSave("error"); toast("danger", e instanceof ApiError ? e.message : "Save failed"); } }
  }, [blog.id, title, onChange, toast]);

  const onEdit = useCallback((m: string, o: "user_edit" | "ai_edit_accepted") => {
    md.current = m; if (o === "ai_edit_accepted") origin.current = o; setWords(countWords(m)); setSave("dirty");
    clearTimeout(timer.current); timer.current = setTimeout(() => { timer.current = undefined; void persist(true); }, 2500);
  }, [persist]);
  // Leaving the tab (or the page) must never drop edits: flush a pending autosave instead of cancelling it.
  const flush = useRef<() => void>(() => {});
  useEffect(() => { flush.current = () => { if (timer.current) { clearTimeout(timer.current); timer.current = undefined; void persist(true); } }; });
  useEffect(() => () => flush.current(), []);
  useEffect(() => { const h = (e: BeforeUnloadEvent) => { if (save === "dirty" || save === "saving") e.preventDefault(); }; window.addEventListener("beforeunload", h); return () => window.removeEventListener("beforeunload", h); }, [save]);

  async function fixIssue(i: number) {
    setFixing(i);
    // Save pending edits first so the suggestion is based on the latest version (otherwise accepting it would be refused).
    if (timer.current) { clearTimeout(timer.current); timer.current = undefined; await persist(true); }
    try { setFix(await post<RewriteResult & { base_version: number }>(`/blogs/${blog.id}/content/fix-issue`, { index: i })); }
    catch (e) { toast("danger", e instanceof ApiError ? e.message : "The AI fix failed"); } finally { setFixing(null); }
  }
  async function acceptFix() {
    if (!fix) return;
    if (fix.base_version !== ver.current || save === "dirty") { toast("danger", "The article changed since this suggestion was made. Save your edits and try again."); setFix(null); return; }
    api.current?.setMarkdown(fix.suggestion); md.current = fix.suggestion; origin.current = "ai_edit_accepted"; setWords(countWords(fix.suggestion)); setFix(null);
    clearTimeout(timer.current); timer.current = undefined; await persist(false);
  }

  if (missing) return <EmptyState title="No article yet">The article is written after you approve the outline.</EmptyState>;
  if (!a) return <div className="py-10 text-center"><Spinner /></div>;
  const rewrite = (selection: string, action: string) => post<RewriteResult>(`/blogs/${blog.id}/content/rewrite`, { selection, action });
  const cover = images.find((i) => i.is_selected);
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_300px]">
      <div className="space-y-3">
        {live && <Alert tone="warn">The workflow is still running; editing is disabled until it finishes.</Alert>}
        {save === "conflict" && <Alert tone="danger" title="This article changed elsewhere">Your latest edits were NOT saved, to avoid overwriting newer text. Copy anything you need, then reload the latest version.<div className="mt-2"><Button onClick={() => void load()}>Reload latest</Button></div></Alert>}
        <label className="sr-only" htmlFor="title">Article title</label>
        <input id="title" value={title} onChange={(e) => { setTitle(e.target.value); setSave("dirty"); clearTimeout(timer.current); timer.current = setTimeout(() => void persist(true), 2500); }} className="w-full rounded-md border border-transparent bg-transparent px-1 py-1 text-3xl font-bold text-ink hover:border-line focus:border-accent" />
        {fix && <SuggestionBar original={fix.original} suggestion={fix.suggestion} warnings={fix.warnings} onAccept={() => void acceptFix()} onReject={() => setFix(null)} />}
        <BlogEditor key={editorKey} initialMarkdown={a.body_markdown} onChange={onEdit} rewrite={rewrite} apiRef={api} disabled={live} />
      </div>
      <aside className="space-y-3">
        <Card title="Document">
          <p className="text-sm"><span className="font-medium">{words.toLocaleString()}</span> words{blog.topic ? <span className="text-ink-soft"> / ~{blog.topic.word_count_target.toLocaleString()} target</span> : null} · {readingMinutes(words)} min read</p>
          {blog.topic && words < blog.topic.word_count_target * 0.75 && <p className="mt-1 text-xs text-warn">Shorter than requested: unsupported claims are left out rather than padded. Adding sources or widening freshness gives the writer more to work with.</p>}
          <p className="mt-1 text-xs text-ink-faint" role="status">{{ saved: `Saved · v${shownVersion}`, dirty: "Unsaved changes…", saving: "Saving…", conflict: "Not saved (conflict)", error: "Save failed" }[save]}</p>
          <div className="mt-3 flex gap-2"><Button variant="primary" onClick={() => { clearTimeout(timer.current); void persist(false); }} loading={save === "saving"} disabled={save === "conflict" || live}>Save</Button>
            <Button onClick={async () => setVersions((await get<{ items: Version[] }>(`/blogs/${blog.id}/content/versions`)).items)}>History</Button></div>
        </Card>
        {versions && (
          <Card title="Version history" action={<button className="text-xs text-ink-soft underline" onClick={() => setVersions(null)}>Close</button>}>
            <ul className="max-h-60 space-y-2 overflow-auto text-sm">{versions.map((v) => (
              <li key={v.version} className="flex items-center justify-between gap-2"><span>v{v.version} <Badge>{v.origin.replace(/_/g, " ")}</Badge><br /><span className="text-xs text-ink-faint">{fmtDateTime(v.created_at)} · {v.words} words</span></span>
                {v.version !== a.version && <Button variant="ghost" onClick={async () => { if (confirm(`Restore v${v.version}? This creates a new version; nothing is lost.`)) { await post(`/blogs/${blog.id}/content/versions/${v.version}/restore`); await load(); setVersions(null); toast("ok", "Restored as a new version"); } }}>Restore</Button>}</li>))}</ul>
          </Card>)}
        <CoverImage blogId={blog.id} images={images} cover={cover} reload={load} />
        {a.editorial_review && (
          <Card title="Editorial review"><p className="text-sm">{a.editorial_review.assessment}</p>
            {a.editorial_review.issues.length > 0 && <ul className="mt-2 space-y-2 text-xs">{a.editorial_review.issues.map((i, k) => (
              <li key={k}><Badge tone={i.severity === "minor" ? "neutral" : "warn"}>{i.severity}</Badge> {i.description}
                {i.suggestion && <span className="block text-ink-faint">→ {i.suggestion}</span>}
                <button className="mt-0.5 text-accent underline disabled:opacity-50" disabled={live || fixing !== null} onClick={() => void fixIssue(k)}>{fixing === k ? "Working…" : "Fix with AI"}</button></li>))}</ul>}
            {a.editorial_review.integrity_notes?.map((n) => <p key={n} className="mt-1 text-xs text-warn">{n}</p>)}
            <p className="mt-2 text-xs text-ink-faint">Model judgement plus deterministic checks. No numeric quality score is shown.</p></Card>)}
      </aside>
    </div>
  );
}

function CoverImage({ blogId, images, cover, reload }: { blogId: string; images: Image[]; cover?: Image; reload: () => Promise<void> }) {
  const toast = useToast(); const [busy, setBusy] = useState(false);
  async function run(fn: () => Promise<unknown>, ok: string) { setBusy(true); try { await fn(); toast("ok", ok); await reload(); } catch (e) { toast("danger", e instanceof ApiError ? e.message : "Failed"); } finally { setBusy(false); } }
  async function upload(f: File) {
    const fd = new FormData(); fd.append("file", f);
    await run(async () => { const { tokens } = await import("@/lib/api"); const r = await fetch(`/api/v1/blogs/${blogId}/images/upload?alt_text=${encodeURIComponent(f.name)}`, { method: "POST", body: fd, headers: { Authorization: `Bearer ${tokens.access}` } }); if (!r.ok) throw new ApiError(r.status, "upload", (await r.json()).error?.message ?? "Upload failed"); }, "Image uploaded");
  }
  return (
    <Card title="Cover image">
      {cover ? <img src={cover.url} alt={cover.alt_text} className="w-full rounded-md" /> : <p className="text-sm text-ink-soft">No cover image selected.</p>}
      <div className="mt-3 flex flex-wrap gap-2">
        <Button loading={busy} onClick={() => run(() => post(`/blogs/${blogId}/images/generate`, {}), "New image generated")}>{cover ? "Regenerate" : "Generate"}</Button>
        <label className="inline-flex cursor-pointer items-center rounded-md border border-line bg-surface px-3.5 py-2 text-sm font-medium hover:bg-canvas">Upload<input type="file" accept="image/png,image/jpeg,image/webp" className="sr-only" onChange={(e) => e.target.files?.[0] && void upload(e.target.files[0])} /></label>
      </div>
      {images.length > 1 && <div className="mt-3 grid grid-cols-3 gap-1.5">{images.map((i) => <button key={i.id} aria-label="Use this image" aria-pressed={i.is_selected} onClick={() => run(() => post(`/blogs/${blogId}/images/select`, { image_id: i.id }), "Cover changed")} className={`overflow-hidden rounded border-2 ${i.is_selected ? "border-accent" : "border-transparent"}`}><img src={i.url} alt={i.alt_text} className="aspect-video w-full object-cover" /></button>)}</div>}
    </Card>
  );
}
