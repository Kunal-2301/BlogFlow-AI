"use client";
import { useState } from "react";
import { Button, Card, Field, Input, Select, useToast } from "@/components/ui";
import { ApiError, del, post } from "@/lib/api";
import type { PublishingAccount } from "@/types/api";

export type BlogPlatform = "ghost" | "devto" | "hashnode";

export const PLATFORM_NAMES: Record<string, string> = { ghost: "Ghost", devto: "DEV (dev.to)", hashnode: "Hashnode", webhook: "Your website", wordpress: "WordPress", kthedev: "kthedev.com (drafts)" };

const SPEC: Record<BlogPlatform, { url: string; urlPlaceholder: string; urlFixed?: string; key: string; keyPlaceholder: string; help: string; note: string }> = {
  ghost: { url: "Ghost site URL", urlPlaceholder: "https://yourblog.ghost.io", key: "Admin API key", keyPlaceholder: "64f1…:9a3c…",
    help: "Ghost Admin → Settings → Integrations → Add custom integration → copy the Admin API key.",
    note: "Full support: cover image, tags, SEO fields, drafts. Unpublish moves the post back to draft." },
  devto: { url: "Forem URL", urlPlaceholder: "https://dev.to", urlFixed: "https://dev.to", key: "API key", keyPlaceholder: "Paste your DEV API key",
    help: "dev.to → Settings → Extensions → DEV Community API Keys → Generate API key.",
    note: "Posts Markdown with citations. DEV allows 4 tags and its API cannot upload images, so no cover is sent. Unpublish turns it back into a draft." },
  hashnode: { url: "Hashnode blog URL", urlPlaceholder: "https://yourname.hashnode.dev", key: "Personal access token", keyPlaceholder: "Paste your Hashnode token",
    help: "hashnode.com → Account settings → Developer → Generate new token.",
    note: "Posts Markdown with citations, up to 5 tags, no cover image. Hashnode's API cannot unpublish: Unpublish DELETES the post there, and drafts can't be updated once sent." },
};

export function ConnectPlatform({ accounts, onAdded, onRemoved, preset }: {
  accounts: PublishingAccount[]; onAdded: (a: PublishingAccount) => void; onRemoved: (id: string) => void; preset?: { platform: BlogPlatform; url: string; n: number } | null;
}) {
  const toast = useToast();
  const [platform, setPlatform] = useState<BlogPlatform>("ghost");
  const [url, setUrl] = useState(""); const [key, setKey] = useState(""); const [busy, setBusy] = useState(false); const [testing, setTesting] = useState<string | null>(null);
  const [seen, setSeen] = useState<number | null>(null);
  if (preset && preset.n !== seen) { setSeen(preset.n); setPlatform(preset.platform); setUrl(SPEC[preset.platform].urlFixed ?? preset.url); } // detected in "Your website"
  const s = SPEC[platform]; const mine = accounts.filter((a) => a.platform in SPEC);
  const err = (e: unknown, fallback: string) => toast("danger", e instanceof ApiError ? e.message : fallback);
  const siteUrl = url.trim() || s.urlFixed || "";

  async function connect() {
    setBusy(true);
    try {
      const full = siteUrl.includes("://") ? siteUrl : `https://${siteUrl}`;
      const a = await post<PublishingAccount>("/publishing/accounts", { platform, label: `${PLATFORM_NAMES[platform]} · ${new URL(full).hostname}`, base_url: full, app_password: key.trim() });
      onAdded(a); setKey(""); setUrl(""); toast("ok", `${PLATFORM_NAMES[platform]} connected`);
      void test(a.id);
    } catch (e) { err(e, "Could not connect"); } finally { setBusy(false); }
  }
  async function test(id: string) {
    setTesting(id);
    try { await post(`/publishing/accounts/${id}/test`, {}); toast("ok", "Connection works. Ready to publish"); }
    catch (e) { err(e, "Connection test failed"); } finally { setTesting(null); }
  }

  return (
    <Card title="Blogging platforms">
      <p className="mb-3 text-sm text-ink-soft">Ready-made connections for Ghost, DEV and Hashnode: paste an API key once, then publish from the Publish tab.</p>
      <ul className="mb-3 space-y-1 text-sm">
        {mine.map((a) => <li key={a.id} className="flex flex-wrap items-center justify-between gap-2"><span>{a.label} <span className="break-all text-ink-faint">· {a.base_url}</span></span>
          <span className="flex gap-1"><Button variant="ghost" loading={testing === a.id} onClick={() => test(a.id)}>Test connection</Button>
            <Button variant="ghost" onClick={async () => { try { await del(`/publishing/accounts/${a.id}`); onRemoved(a.id); } catch (e) { err(e, "Failed"); } }}>Remove</Button></span></li>)}
        {!mine.length && <li className="text-ink-faint">No platform connected.</li>}
      </ul>
      <div className="grid gap-3 md:grid-cols-3">
        <Field label="Platform">{(id) => <Select id={id} value={platform} onChange={(e) => { setPlatform(e.target.value as BlogPlatform); setUrl(""); }}>{(Object.keys(SPEC) as BlogPlatform[]).map((p) => <option key={p} value={p}>{PLATFORM_NAMES[p]}</option>)}</Select>}</Field>
        <Field label={s.url}>{(id) => <Input id={id} placeholder={s.urlPlaceholder} value={url || s.urlFixed || ""} onChange={(e) => setUrl(e.target.value)} />}</Field>
        <Field label={s.key} hint={s.help}>{(id, d) => <Input id={id} aria-describedby={d} type="password" autoComplete="off" placeholder={s.keyPlaceholder} value={key} onChange={(e) => setKey(e.target.value)} />}</Field>
      </div>
      <p className="mt-2 text-xs text-ink-faint">{s.note}</p>
      <Button className="mt-3" variant="primary" loading={busy} disabled={!siteUrl || key.trim().length < 8} onClick={connect}>Connect {PLATFORM_NAMES[platform]}</Button>
    </Card>
  );
}
