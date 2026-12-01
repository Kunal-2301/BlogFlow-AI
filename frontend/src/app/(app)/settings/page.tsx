"use client";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Alert, Badge, Button, Card, Field, Input, Select, Spinner, useToast } from "@/components/ui";
import { ApiError, del, get, post, put } from "@/lib/api";
import { type BlogPlatform, ConnectPlatform } from "@/features/settings/ConnectPlatform";
import { ConnectWebsite } from "@/features/settings/ConnectWebsite";
import type { PublishingAccount } from "@/types/api";

interface Provider { kind: string; name: string; model: string | null; is_default: boolean; api_key: string | null }
interface View { providers: Provider[]; environment: { openai_key: boolean; gemini_key: boolean; tavily_key: boolean; brave_key: boolean; defaults: { llm_provider: string; llm_model: string; search_provider: string } };
  preferences: { default_style: string; default_depth: string; default_length: string; default_language: string; max_tokens_per_run: number; budget_limit_usd: number | null; warn_cost_usd: number }; available: Record<string, string[]> }

function ProviderRow({ kind, label, view, onSaved }: { kind: "llm" | "search" | "image"; label: string; view: View; onSaved: (v: View) => void }) {
  const toast = useToast(); const cur = view.providers.find((p) => p.kind === kind && p.is_default);
  const [name, setName] = useState(cur?.name ?? view.available[kind][0]); const [model, setModel] = useState(cur?.model ?? ""); const [key, setKey] = useState(""); const [busy, setBusy] = useState(false);
  const stored = view.providers.find((p) => p.kind === kind && p.name === name);
  async function save() { setBusy(true); try { onSaved(await put<View>("/settings", { providers: [{ kind, name, model: model || null, ...(key ? { api_key: key } : {}), is_default: true }] })); setKey(""); toast("ok", `${label} saved`); } catch (e) { toast("danger", e instanceof ApiError ? e.message : "Failed"); } finally { setBusy(false); } }
  return (
    <div className="grid items-end gap-3 md:grid-cols-4">
      <Field label={`${label} provider`}>{(id) => <Select id={id} value={name} onChange={(e) => setName(e.target.value)}>{view.available[kind].map((n) => <option key={n}>{n}</option>)}</Select>}</Field>
      {kind !== "search" && <Field label="Model">{(id) => <Input id={id} placeholder={kind === "llm" ? view.environment.defaults.llm_model : "provider default"} value={model} onChange={(e) => setModel(e.target.value)} />}</Field>}
      <Field label="API key" hint={stored?.api_key ? `Stored: ${stored.api_key}` : "Not set (environment key used if present)"}>{(id, d) => <Input id={id} aria-describedby={d} type="password" autoComplete="off" placeholder="Paste to replace" value={key} onChange={(e) => setKey(e.target.value)} />}</Field>
      <Button loading={busy} onClick={save}>Save</Button>
    </div>
  );
}

function SettingsInner() {
  const toast = useToast(); const welcome = useSearchParams().get("welcome");
  const [v, setV] = useState<View | null>(null); const [accts, setAccts] = useState<PublishingAccount[]>([]);
  const [wp, setWp] = useState({ label: "", base_url: "", username: "", app_password: "" }); const [busy, setBusy] = useState(false);
  const emptyKt = { label: "kthedev.com", base_url: "", username: "", app_password: "", publishable_key: "", site_url: "https://www.kthedev.com" };
  const [kt, setKt] = useState(emptyKt); const [preset, setPreset] = useState<{ platform: BlogPlatform; url: string; n: number } | null>(null);
  useEffect(() => { void get<View>("/settings").then(setV); void get<{ items: PublishingAccount[] }>("/publishing/accounts").then((r) => setAccts(r.items)); }, []);
  if (!v) return <div className="py-16 text-center"><Spinner size={22} /></div>;
  const p = v.preferences;
  async function savePrefs(patch: Partial<View["preferences"]>) { try { setV(await put<View>("/settings", { preferences: patch })); toast("ok", "Preferences saved"); } catch (e) { toast("danger", e instanceof ApiError ? e.message : "Failed"); } }
  return (
    <div className="max-w-4xl space-y-4">
      <h1 className="text-2xl font-semibold">Settings</h1>
      {welcome && <Alert tone="ok" title="Welcome!">Add an LLM and a search provider key below to run your first blog. Keys are encrypted at rest and never shown again.</Alert>}
      <Card title="Providers">
        <div className="space-y-4"><ProviderRow kind="llm" label="LLM" view={v} onSaved={setV} /><ProviderRow kind="search" label="Search" view={v} onSaved={setV} /><ProviderRow kind="image" label="Image" view={v} onSaved={setV} /></div>
        <p className="mt-3 flex flex-wrap gap-1.5 text-xs text-ink-soft">Server environment keys: {Object.entries({ OpenAI: v.environment.openai_key, Gemini: v.environment.gemini_key, Tavily: v.environment.tavily_key, Brave: v.environment.brave_key }).map(([k, on]) => <Badge key={k} tone={on ? "ok" : "neutral"}>{k} {on ? "set" : "not set"}</Badge>)}</p>
      </Card>
      <Card title="Defaults & limits">
        <div className="grid gap-4 md:grid-cols-3">
          <Field label="Default research depth">{(id) => <Select id={id} value={p.default_depth} onChange={(e) => savePrefs({ default_depth: e.target.value })}><option>quick</option><option>standard</option><option>deep</option></Select>}</Field>
          <Field label="Token limit per run">{(id) => <Input id={id} type="number" min={10000} defaultValue={p.max_tokens_per_run} onBlur={(e) => Number(e.target.value) !== p.max_tokens_per_run && savePrefs({ max_tokens_per_run: Number(e.target.value) })} />}</Field>
          <Field label="Warn above est. cost (USD)">{(id) => <Input id={id} type="number" step="0.5" min={0} defaultValue={p.warn_cost_usd} onBlur={(e) => savePrefs({ warn_cost_usd: Number(e.target.value) })} />}</Field>
          <Field label="Monthly budget limit (USD)" hint="Runs that would exceed it are blocked. Empty = no limit.">{(id, d) => <Input id={id} aria-describedby={d} type="number" step="1" min={0} defaultValue={p.budget_limit_usd ?? ""} onBlur={(e) => savePrefs({ budget_limit_usd: e.target.value === "" ? null : Number(e.target.value) })} />}</Field>
        </div>
      </Card>
      <ConnectWebsite accounts={accts} onAdded={(a) => setAccts((x) => [...x, a])} onRemoved={(id) => setAccts((x) => x.filter((a) => a.id !== id))}
        onDetected={(platform, site) => {
          if (platform === "wordpress") { setWp((w) => ({ ...w, base_url: site, label: w.label || new URL(site).hostname })); document.getElementById("wordpress-card")?.scrollIntoView({ behavior: "smooth" }); return; }
          setPreset({ platform, url: site, n: Date.now() }); document.getElementById("platforms-card")?.scrollIntoView({ behavior: "smooth" });
        }} />
      <div id="platforms-card"><ConnectPlatform accounts={accts} preset={preset} onAdded={(a) => setAccts((x) => [...x, a])} onRemoved={(id) => setAccts((x) => x.filter((a) => a.id !== id))} /></div>
      <div id="wordpress-card"><Card title="WordPress sites">
        <ul className="mb-3 space-y-1 text-sm">{accts.filter((a) => a.platform === "wordpress").map((a) => <li key={a.id} className="flex items-center justify-between"><span>{a.label} <span className="text-ink-faint">· {a.base_url} · {a.username}</span></span><Button variant="ghost" onClick={async () => { await del(`/publishing/accounts/${a.id}`); setAccts(accts.filter((x) => x.id !== a.id)); }}>Remove</Button></li>)}{!accts.some((a) => a.platform === "wordpress") && <li className="text-ink-faint">No sites connected.</li>}</ul>
        <div className="grid gap-3 md:grid-cols-2">
          <Field label="Label">{(id) => <Input id={id} value={wp.label} onChange={(e) => setWp({ ...wp, label: e.target.value })} />}</Field>
          <Field label="Site URL">{(id) => <Input id={id} placeholder="https://example.com" value={wp.base_url} onChange={(e) => setWp({ ...wp, base_url: e.target.value })} />}</Field>
          <Field label="Username">{(id) => <Input id={id} value={wp.username} onChange={(e) => setWp({ ...wp, username: e.target.value })} />}</Field>
          <Field label="Application password" hint="Create one in WordPress → Users → Profile.">{(id, d) => <Input id={id} aria-describedby={d} type="password" autoComplete="off" value={wp.app_password} onChange={(e) => setWp({ ...wp, app_password: e.target.value })} />}</Field>
        </div>
        <Button className="mt-3" loading={busy} disabled={!wp.label || !wp.base_url || !wp.username || wp.app_password.length < 4} onClick={async () => { setBusy(true); try { const a = await post<PublishingAccount>("/publishing/accounts", { platform: "wordpress", ...wp }); setAccts([...accts, a]); setWp({ label: "", base_url: "", username: "", app_password: "" }); toast("ok", "Site connected"); } catch (e) { toast("danger", e instanceof ApiError ? e.message : "Failed"); } finally { setBusy(false); } }}>Connect site</Button>
      </Card></div>
      <Card title="kthedev.com (portfolio blog)">
        <p className="mb-3 text-sm text-ink-soft">Sends posts to the portfolio&apos;s Supabase as <strong>drafts only</strong>. Review and publish them in the site admin (/admin → Blog). Use a dedicated admin account for BlogFlow and the <em>publishable</em> key; secret keys are refused.</p>
        <ul className="mb-3 space-y-1 text-sm">{accts.filter((a) => a.platform === "kthedev").map((a) => <li key={a.id} className="flex items-center justify-between"><span>{a.label} <span className="text-ink-faint">· {a.base_url} · {a.username}</span></span><Button variant="ghost" onClick={async () => { await del(`/publishing/accounts/${a.id}`); setAccts(accts.filter((x) => x.id !== a.id)); }}>Remove</Button></li>)}{!accts.some((a) => a.platform === "kthedev") && <li className="text-ink-faint">Not connected.</li>}</ul>
        <div className="grid gap-3 md:grid-cols-2">
          <Field label="Supabase project URL">{(id) => <Input id={id} placeholder="https://xxxx.supabase.co" value={kt.base_url} onChange={(e) => setKt({ ...kt, base_url: e.target.value })} />}</Field>
          <Field label="Publishable key" hint="Same value as in the site's js/config.js.">{(id, d) => <Input id={id} aria-describedby={d} autoComplete="off" placeholder="sb_publishable_…" value={kt.publishable_key} onChange={(e) => setKt({ ...kt, publishable_key: e.target.value })} />}</Field>
          <Field label="Publisher email">{(id) => <Input id={id} type="email" value={kt.username} onChange={(e) => setKt({ ...kt, username: e.target.value })} />}</Field>
          <Field label="Publisher password">{(id) => <Input id={id} type="password" autoComplete="off" value={kt.app_password} onChange={(e) => setKt({ ...kt, app_password: e.target.value })} />}</Field>
          <Field label="Site URL" hint="Used for the link to the site admin.">{(id, d) => <Input id={id} aria-describedby={d} value={kt.site_url} onChange={(e) => setKt({ ...kt, site_url: e.target.value })} />}</Field>
        </div>
        <Button className="mt-3" loading={busy} disabled={!kt.base_url || !kt.username || kt.app_password.length < 4 || !kt.publishable_key} onClick={async () => { setBusy(true); try { const a = await post<PublishingAccount>("/publishing/accounts", { platform: "kthedev", ...kt }); setAccts([...accts, a]); setKt(emptyKt); toast("ok", "kthedev.com connected"); } catch (e) { toast("danger", e instanceof ApiError ? e.message : "Failed"); } finally { setBusy(false); } }}>Connect kthedev.com</Button>
      </Card>
    </div>
  );
}
export default function Settings() { return <Suspense fallback={<Spinner />}><SettingsInner /></Suspense>; }
