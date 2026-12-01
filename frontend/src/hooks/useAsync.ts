"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/api";

/** Loads data on mount and whenever `deps` change. `reload()` re-runs the latest loader. */
export function useAsync<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const latest = useRef(fn);
  useEffect(() => { latest.current = fn; });
  const run = useCallback(async () => {
    setLoading(true);
    try { setData(await latest.current()); setError(null); } catch (e) { setError(e instanceof ApiError ? e.message : "Something went wrong"); }
    finally { setLoading(false); }
  }, []);
  const key = JSON.stringify(deps);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- standard load-on-mount/param-change; state is set after awaiting the request
  useEffect(() => { void run(); }, [run, key]);
  return { data, error, loading, reload: run, setData };
}
