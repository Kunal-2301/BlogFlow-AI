"use client";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { get, post, refreshSession, tokens } from "@/lib/api";
import type { TokenPair, User } from "@/types/api";

interface AuthCtx { user: User | null; loading: boolean; expired: boolean; login(email: string, password: string): Promise<void>; register(email: string, password: string, name: string): Promise<void>; logout(): Promise<void> }
const Ctx = createContext<AuthCtx | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [expired, setExpired] = useState(false); const userRef = useRef<User | null>(null); const leaving = useRef(false);
  useEffect(() => { userRef.current = user; }, [user]);

  useEffect(() => {
    let alive = true;
    (async () => {
      try { if (tokens.hasSession && (await refreshSession())) { const me = await get<User>("/auth/me"); if (alive) setUser(me); } } catch { /* signed out */ }
      if (alive) setLoading(false);
    })();
    // Losing the session while signed in (refresh cookie expired/revoked) is different from signing out.
    const off = tokens.onChange((authed) => { if (!authed) { if (userRef.current && !leaving.current) setExpired(true); setUser(null); } else setExpired(false); });
    return () => { alive = false; off(); };
  }, []);

  const login = useCallback(async (email: string, password: string) => { const t = await post<TokenPair>("/auth/login", { email, password }); tokens.set(t); setUser(t.user); }, []);
  const register = useCallback(async (email: string, password: string, display_name: string) => { const t = await post<TokenPair>("/auth/register", { email, password, display_name }); tokens.set(t); setUser(t.user); }, []);
  const logout = useCallback(async () => { leaving.current = true; try { await post("/auth/logout", {}); } catch { /* best effort; the cookie is also cleared server-side */ } tokens.set(null); setUser(null); leaving.current = false; }, []);
  const value = useMemo(() => ({ user, loading, expired, login, register, logout }), [user, loading, expired, login, register, logout]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthCtx { const c = useContext(Ctx); if (!c) throw new Error("useAuth outside AuthProvider"); return c; }
