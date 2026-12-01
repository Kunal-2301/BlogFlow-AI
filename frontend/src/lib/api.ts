import type { ApiErrorBody, TokenPair } from "@/types/api";

const BASE = "/api/v1"; // proxied to the backend by next.config.mjs
const SESSION_HINT = "blogflow.session"; // "1" when a login happened; the refresh token itself is an httpOnly cookie JS cannot read

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) { super(message); }
}

let accessToken: string | null = null;
let refreshing: Promise<boolean> | null = null;
const listeners = new Set<(authed: boolean) => void>();

export const tokens = {
  get access() { return accessToken; },
  /** Keeps the short-lived access token in memory only. The refresh token never touches JS storage. */
  set(pair: TokenPair | null) {
    accessToken = pair?.access_token ?? null;
    try { pair ? localStorage.setItem(SESSION_HINT, "1") : localStorage.removeItem(SESSION_HINT); } catch { /* storage unavailable */ }
    listeners.forEach((l) => l(!!pair));
  },
  get hasSession(): boolean { try { return localStorage.getItem(SESSION_HINT) === "1"; } catch { return false; } },
  onChange(fn: (authed: boolean) => void) { listeners.add(fn); return () => { listeners.delete(fn); }; },
};

async function doRefresh(): Promise<boolean> {
  // The browser attaches the httpOnly cookie; the custom header is the CSRF guard the server requires for cookie refreshes.
  const r = await fetch(`${BASE}/auth/refresh`, { method: "POST", headers: { "Content-Type": "application/json", "X-BlogFlow-CSRF": "1" }, body: "{}", credentials: "same-origin" });
  if (!r.ok) { tokens.set(null); return false; }
  tokens.set((await r.json()) as TokenPair);
  return true;
}

/** Single-flight refresh: concurrent 401s share one rotation (a second use of the old token would revoke the session family). */
export function refreshSession(): Promise<boolean> {
  refreshing ??= doRefresh().finally(() => { refreshing = null; });
  return refreshing;
}

async function toError(r: Response): Promise<ApiError> {
  let body: Partial<ApiErrorBody> = {};
  try { body = await r.json(); } catch { /* non-JSON */ }
  return new ApiError(r.status, body.error?.code ?? "http_error", body.error?.message ?? `Request failed (${r.status})`);
}

export async function api<T>(path: string, init: RequestInit & { json?: unknown; raw?: boolean } = {}, retry = true): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.json !== undefined) headers.set("Content-Type", "application/json");
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  const send = () => fetch(`${BASE}${path}`, { ...init, headers, body: init.json !== undefined ? JSON.stringify(init.json) : init.body });
  const idempotent = !init.method || init.method === "GET";
  let r: Response;
  try { r = await send(); } catch (e) { if (!idempotent) throw e; await new Promise((x) => setTimeout(x, 400)); r = await send(); }
  // A dev proxy can hand us a connection the server already closed (ECONNRESET -> 5xx). Reads are safe to repeat once; writes never are.
  if (idempotent && [500, 502, 503, 504].includes(r.status)) { await new Promise((x) => setTimeout(x, 400)); r = await send(); }
  if (r.status === 401 && retry && tokens.hasSession && (await refreshSession())) return api<T>(path, init, false);
  if (!r.ok) throw await toError(r);
  if (r.status === 204) return undefined as T;
  return (init.raw ? ((await r.text()) as unknown) : await r.json()) as T;
}

export const get = <T,>(p: string) => api<T>(p);
export const post = <T,>(p: string, json?: unknown) => api<T>(p, { method: "POST", json: json ?? {} });
export const put = <T,>(p: string, json: unknown) => api<T>(p, { method: "PUT", json });
export const patch = <T,>(p: string, json: unknown) => api<T>(p, { method: "PATCH", json });
export const del = <T,>(p: string) => api<T>(p, { method: "DELETE" });
