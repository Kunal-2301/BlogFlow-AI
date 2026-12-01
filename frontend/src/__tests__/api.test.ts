import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, tokens } from "@/lib/api";
import type { TokenPair } from "@/types/api";

const pair = (a: string, r: string): TokenPair => ({ access_token: a, refresh_token: r, user: { id: "u", email: "e", display_name: "", role: "user", created_at: "" } });
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("api client", () => {
  beforeEach(() => { localStorage.clear(); tokens.set(null); vi.restoreAllMocks(); });

  it("refreshes ONCE for concurrent 401s, then retries with the new token", async () => {
    tokens.set(pair("old", "r1"));
    let refreshCalls = 0;
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
      const u = String(url);
      if (u.endsWith("/auth/refresh")) {
        refreshCalls++;
        expect(new Headers(init?.headers).get("X-BlogFlow-CSRF")).toBe("1"); // cookie refreshes must carry the CSRF header
        expect(init?.body).toBe("{}"); // the refresh token is NOT sent from JS: it travels in the httpOnly cookie
        return json(200, pair("new", "r2"));
      }
      const auth = new Headers(init?.headers).get("Authorization");
      return auth === "Bearer new" ? json(200, { ok: true }) : json(401, { error: { code: "unauthorized", message: "expired" } });
    });
    const [a, b] = await Promise.all([api<{ ok: boolean }>("/blogs"), api<{ ok: boolean }>("/analytics/overview")]);
    expect(a.ok && b.ok).toBe(true);
    expect(refreshCalls).toBe(1); // a second rotation with the old token would revoke the whole session family
    expect(tokens.access).toBe("new");
    expect(Object.values(localStorage)).not.toContain("r2"); // refresh token never stored in JS-readable storage
    expect(fetchMock).toHaveBeenCalled();
  });

  it("signs out when refresh fails and surfaces structured errors", async () => {
    tokens.set(pair("old", "r1"));
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => (String(url).endsWith("/auth/refresh") ? json(401, {}) : json(401, { error: { code: "unauthorized", message: "expired" } })));
    await expect(api("/blogs")).rejects.toMatchObject({ status: 401, code: "unauthorized" });
    expect(tokens.hasSession).toBe(false);
  });

  it("maps backend error bodies to ApiError", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(json(409, { error: { code: "version_conflict", message: "The article changed" } }));
    const e = (await api("/x").catch((x: unknown) => x)) as ApiError;
    expect(e).toBeInstanceOf(ApiError); expect(e.code).toBe("version_conflict"); expect(e.message).toBe("The article changed");
  });

  it("retries an idempotent GET once on a transient 500, but never repeats a write", async () => {
    let n = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => (++n === 1 ? new Response("Internal Server Error", { status: 500 }) : json(200, { ok: true })));
    expect(await api<{ ok: boolean }>("/blogs")).toEqual({ ok: true }); expect(n).toBe(2);
    n = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => { n++; return new Response("Internal Server Error", { status: 500 }); });
    await expect(api("/blogs", { method: "POST", json: {} })).rejects.toMatchObject({ status: 500 });
    expect(n).toBe(1); // POST was not retried
  });
});
