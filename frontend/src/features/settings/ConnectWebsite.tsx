"use client";
import { useState } from "react";
import { Alert, Button, Card, Field, Input, useToast } from "@/components/ui";
import { ApiError, del, post } from "@/lib/api";
import type { PublishingAccount, SiteDetection } from "@/types/api";
import { PLATFORM_NAMES } from "./ConnectPlatform";

const RECEIVER = `// Example receiver: Next.js route handler at app/api/blogflow/route.ts
import crypto from "node:crypto";
const SECRET = process.env.BLOGFLOW_SECRET!;

export async function POST(req: Request) {
  const raw = await req.text();
  const ts = req.headers.get("x-blogflow-timestamp") ?? "";
  const sig = req.headers.get("x-blogflow-signature") ?? "";
  const mac = "sha256=" + crypto.createHmac("sha256", SECRET).update(\`\${ts}.\${raw}\`).digest("hex");
  const ok = sig.length === mac.length && crypto.timingSafeEqual(Buffer.from(sig), Buffer.from(mac));
  if (!ok || Math.abs(Date.now() / 1000 - Number(ts)) > 300) return new Response("bad signature", { status: 401 });

  const { event, external_id, post } = JSON.parse(raw);
  if (event === "ping") return Response.json({ ok: true });
  // event: "post.publish" | "post.draft" | "post.unpublish"
  // post: { title, slug, html, markdown, excerpt, tags, category, seo_title, meta_description, cover_image }
  const id = await savePostInYourDatabase(event, external_id, post); // your code
  return Response.json({ id, url: \`https://yoursite.com/blog/\${post?.slug}\` });
}`;

/** One-click "publish to my own website": paste the site URL, BlogFlow detects WordPress or connects a signed webhook. */
export function ConnectWebsite({ accounts, onAdded, onRemoved, onDetected }: {
  accounts: PublishingAccount[]; onAdded: (a: PublishingAccount) => void; onRemoved: (id: string) => void; onDetected: (platform: "wordpress" | "ghost" | "devto" | "hashnode", siteUrl: string) => void;
}) {
  const toast = useToast();
  const [url, setUrl] = useState(""); const [endpoint, setEndpoint] = useState(""); const [busy, setBusy] = useState(false);
  const [fresh, setFresh] = useState<PublishingAccount | null>(null); const [testing, setTesting] = useState<string | null>(null);
  const sites = accounts.filter((a) => a.platform === "webhook");
  const err = (e: unknown, fallback: string) => toast("danger", e instanceof ApiError ? e.message : fallback);

  async function connect() {
    setBusy(true);
    try {
      const d = await post<SiteDetection>("/publishing/detect", { url });
      if (d.platform !== "webhook" && !endpoint) { onDetected(d.platform, d.site_url); toast("ok", `${PLATFORM_NAMES[d.platform]} detected: finish connecting it in the ${d.platform === "wordpress" ? "WordPress" : "Blogging platforms"} card`); return; }
      const host = new URL(d.site_url).hostname;
      const a = await post<PublishingAccount>("/publishing/accounts", { platform: "webhook", label: host, base_url: endpoint.trim() || d.suggested_endpoint });
      onAdded(a); setFresh(a); setUrl(""); setEndpoint("");
      toast("ok", `${host} connected. Copy the signing secret now`);
    } catch (e) { err(e, "Could not connect the website"); } finally { setBusy(false); }
  }
  async function test(id: string) {
    setTesting(id);
    try { await post(`/publishing/accounts/${id}/test`, {}); toast("ok", "Your website answered. Ready to publish"); }
    catch (e) { err(e, "Connection test failed"); } finally { setTesting(null); }
  }

  return (
    <Card title="Your website">
      <p className="mb-3 text-sm text-ink-soft">Publish straight to your own site. Paste its address: WordPress, Ghost, Hashnode and DEV are detected automatically; any other site (Next.js, Express, Django, PHP, Zapier/Make/n8n…) gets a secure, signed webhook. Connected sites appear under <strong>Destination</strong> in the Publish tab.</p>
      <ul className="mb-3 space-y-1 text-sm">
        {sites.map((a) => <li key={a.id} className="flex flex-wrap items-center justify-between gap-2"><span>{a.label} <span className="break-all text-ink-faint">· {a.base_url}</span></span>
          <span className="flex gap-1"><Button variant="ghost" loading={testing === a.id} onClick={() => test(a.id)}>Test connection</Button>
            <Button variant="ghost" onClick={async () => { try { await del(`/publishing/accounts/${a.id}`); onRemoved(a.id); if (fresh?.id === a.id) setFresh(null); } catch (e) { err(e, "Failed"); } }}>Remove</Button></span></li>)}
        {!sites.length && <li className="text-ink-faint">No website connected.</li>}
      </ul>
      <div className="grid gap-3 md:grid-cols-[1fr_auto] md:items-end">
        <Field label="Website URL">{(id) => <Input id={id} placeholder="https://yourblog.com" value={url} onChange={(e) => setUrl(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && url) void connect(); }} />}</Field>
        <Button variant="primary" loading={busy} disabled={!url.trim()} onClick={connect}>Connect website</Button>
      </div>
      <details className="mt-2 text-sm"><summary className="cursor-pointer text-ink-soft">Advanced: custom endpoint</summary>
        <div className="mt-2"><Field label="Receiving endpoint (https)" hint="Defaults to <your site>/api/blogflow. Also accepts a Zapier/Make/n8n webhook URL.">{(id, d) => <Input id={id} aria-describedby={d} placeholder="https://yourblog.com/api/blogflow" value={endpoint} onChange={(e) => setEndpoint(e.target.value)} />}</Field></div>
      </details>
      {fresh?.signing_secret && (
        <div className="mt-4 space-y-2">
          <Alert tone="warn" title="Signing secret: shown only once">
            <code className="block break-all font-mono text-xs">{fresh.signing_secret}</code>
            <span className="mt-1 block">Set it as <code>BLOGFLOW_SECRET</code> on your site so it can verify that posts really come from BlogFlow. Then click <em>Test connection</em>.</span>
          </Alert>
          <div className="flex gap-2"><Button onClick={() => navigator.clipboard.writeText(fresh.signing_secret!).then(() => toast("ok", "Secret copied"))}>Copy secret</Button>
            <Button onClick={() => navigator.clipboard.writeText(RECEIVER).then(() => toast("ok", "Receiver code copied"))}>Copy receiver code</Button></div>
          <pre className="max-h-72 overflow-auto rounded-md bg-line/40 p-3 text-xs">{RECEIVER}</pre>
        </div>
      )}
    </Card>
  );
}
