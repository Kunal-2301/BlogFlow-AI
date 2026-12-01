"use client";
import { Image } from "@tiptap/extension-image";
import { Table, TableCell, TableHeader, TableRow } from "@tiptap/extension-table";
import { EditorContent, useEditor } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import { useEffect, useRef, useState } from "react";
import { Button, Select, cx, useToast } from "@/components/ui";
import { ApiError } from "@/lib/api";
import type { RewriteResult } from "@/types/api";
import { Citation } from "./citation";
import { htmlToMarkdown, markdownToHtml } from "./markdown";
import { SuggestionBar } from "./SuggestionBar";

export const AI_ACTIONS = [["clarity", "Improve clarity"], ["rewrite", "Rewrite selection"], ["simplify", "Simplify explanation"], ["professional", "Make more professional"],
  ["conversational", "Make more conversational"], ["expand", "Expand section"], ["shorten", "Shorten section"], ["grammar", "Fix grammar"], ["examples", "Generate examples"],
  ["context", "Add relevant context"], ["regenerate_section", "Regenerate section"]] as const;

export interface EditorApi { setMarkdown(md: string): void; getMarkdown(): string }
interface Props {
  initialMarkdown: string; onChange: (md: string, origin: "user_edit" | "ai_edit_accepted") => void;
  rewrite: (selection: string, action: string) => Promise<RewriteResult>; apiRef?: React.MutableRefObject<EditorApi | null>; disabled?: boolean;
}

function ToolbarButton({ label, on, active, disabled, children }: { label: string; on: () => void; active?: boolean; disabled?: boolean; children: React.ReactNode }) {
  return <button type="button" aria-label={label} title={label} aria-pressed={active} disabled={disabled} onClick={on} className={cx("rounded px-2 py-1 text-sm hover:bg-line/60 disabled:opacity-40", active && "bg-accent-soft text-accent")}>{children}</button>;
}

export function BlogEditor({ initialMarkdown, onChange, rewrite, apiRef, disabled }: Props) {
  const toast = useToast();
  const [action, setAction] = useState<string>("clarity"); const [busy, setBusy] = useState(false);
  const [sugg, setSugg] = useState<{ range: { from: number; to: number }; res: RewriteResult } | null>(null);
  const origin = useRef<"user_edit" | "ai_edit_accepted">("user_edit");
  const editor = useEditor({
    immediatelyRender: false, editable: !disabled,
    extensions: [StarterKit.configure({ heading: { levels: [1, 2, 3] }, link: { openOnClick: false, autolink: true } }), Image, Table.configure({ resizable: false }), TableRow, TableHeader, TableCell, Citation],
    content: markdownToHtml(initialMarkdown),
    editorProps: { attributes: { class: "prose-blog ProseMirror px-1", "aria-label": "Article body", role: "textbox", "aria-multiline": "true" } },
    onUpdate: ({ editor: e }) => { onChange(htmlToMarkdown(e.getHTML()), origin.current); origin.current = "user_edit"; },
  });
  useEffect(() => { if (apiRef) apiRef.current = { setMarkdown: (md) => editor?.commands.setContent(markdownToHtml(md), { emitUpdate: false }), getMarkdown: () => (editor ? htmlToMarkdown(editor.getHTML()) : "") }; });

  if (!editor) return <div className="h-64 animate-pulse rounded-lg bg-line/40" />;
  const c = () => editor.chain().focus();

  function selectionText() {
    const { from, to, empty } = editor!.state.selection;
    const range = empty ? (() => { const $p = editor!.state.selection.$from; return { from: $p.start(), to: $p.end() }; })() : { from, to }; // no selection => current block
    const text = editor!.state.doc.textBetween(range.from, range.to, "\n", (n) => (n.attrs.key ? `[${n.attrs.key}]` : ""));
    return { range, text };
  }
  async function runAi() {
    const { range, text } = selectionText();
    if (text.trim().length < 3) { toast("neutral", "Select some text (or place the cursor in a paragraph) first."); return; }
    setBusy(true);
    try { setSugg({ range, res: await rewrite(text, action) }); }
    catch (e) { toast("danger", e instanceof ApiError ? e.message : "The AI edit failed"); } finally { setBusy(false); }
  }
  function accept() {
    if (!sugg) return;
    origin.current = "ai_edit_accepted";
    editor!.chain().focus().insertContentAt(sugg.range, markdownToHtml(sugg.res.suggestion).replace(/^<p>([\s\S]*)<\/p>\s*$/, "$1")).run();
    setSugg(null); toast("ok", "Change applied. Undo (Ctrl/Cmd+Z) restores the original.");
  }

  return (
    <div className="space-y-3">
      <div role="toolbar" aria-label="Formatting" className="sticky top-0 z-10 flex flex-wrap items-center gap-0.5 rounded-lg border border-line bg-surface p-1.5 shadow-card">
        <ToolbarButton disabled={disabled} label="Heading 2" on={() => c().toggleHeading({ level: 2 }).run()} active={editor.isActive("heading", { level: 2 })}>H2</ToolbarButton>
        <ToolbarButton disabled={disabled} label="Heading 3" on={() => c().toggleHeading({ level: 3 }).run()} active={editor.isActive("heading", { level: 3 })}>H3</ToolbarButton>
        <ToolbarButton disabled={disabled} label="Paragraph" on={() => c().setParagraph().run()}>¶</ToolbarButton>
        <ToolbarButton disabled={disabled} label="Bold" on={() => c().toggleBold().run()} active={editor.isActive("bold")}><b>B</b></ToolbarButton>
        <ToolbarButton disabled={disabled} label="Italic" on={() => c().toggleItalic().run()} active={editor.isActive("italic")}><i>I</i></ToolbarButton>
        <ToolbarButton disabled={disabled} label="Bulleted list" on={() => c().toggleBulletList().run()} active={editor.isActive("bulletList")}>• List</ToolbarButton>
        <ToolbarButton disabled={disabled} label="Numbered list" on={() => c().toggleOrderedList().run()} active={editor.isActive("orderedList")}>1. List</ToolbarButton>
        <ToolbarButton disabled={disabled} label="Blockquote" on={() => c().toggleBlockquote().run()} active={editor.isActive("blockquote")}>“ ”</ToolbarButton>
        <ToolbarButton disabled={disabled} label="Code block" on={() => c().toggleCodeBlock().run()} active={editor.isActive("codeBlock")}>{"</>"}</ToolbarButton>
        <ToolbarButton disabled={disabled} label="Insert table" on={() => c().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()}>Table</ToolbarButton>
        <ToolbarButton disabled={disabled} label="Link" on={() => { const url = window.prompt("Link URL (https://…)"); if (url && /^https?:\/\//i.test(url)) c().setLink({ href: url }).run(); else if (url) toast("danger", "Only http(s) links are allowed."); }} active={editor.isActive("link")}>Link</ToolbarButton>
        <ToolbarButton disabled={disabled} label="Image" on={() => { const url = window.prompt("Image URL (https://… or an uploaded /api/v1/media/ path)"); if (url && /^(https?:\/\/|\/api\/v1\/media\/)/i.test(url)) c().setImage({ src: url, alt: window.prompt("Alt text / caption") ?? "" }).run(); }}>Image</ToolbarButton>
        <span className="mx-1 h-5 w-px bg-line" aria-hidden />
        <ToolbarButton disabled={disabled} label="Undo" on={() => c().undo().run()}>↶</ToolbarButton><ToolbarButton disabled={disabled} label="Redo" on={() => c().redo().run()}>↷</ToolbarButton>
        <span className="mx-1 h-5 w-px bg-line" aria-hidden />
        <Select aria-label="AI action" className="h-8 w-48 py-0 text-xs" value={action} onChange={(e) => setAction(e.target.value)} disabled={disabled}>{AI_ACTIONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>
        <Button variant="secondary" className="h-8 px-2.5 py-0 text-xs" loading={busy} onClick={runAi} disabled={disabled}>Suggest edit</Button>
      </div>
      {sugg && <SuggestionBar original={sugg.res.original} suggestion={sugg.res.suggestion} warnings={sugg.res.warnings} onAccept={accept} onReject={() => setSugg(null)} />}
      <div className="rounded-lg border border-line bg-surface p-6 shadow-card"><EditorContent editor={editor} /></div>
    </div>
  );
}
