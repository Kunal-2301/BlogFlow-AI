"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState, type FormEvent } from "react";
import { Alert, Button, Card, Field, Input } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";

function LoginInner() {
  const { login } = useAuth(); const router = useRouter();
  const [email, setEmail] = useState(""); const [password, setPassword] = useState("");
  const [err, setErr] = useState<string | null>(null); const [busy, setBusy] = useState(false); const expired = useSearchParams().get("expired");
  async function submit(e: FormEvent) {
    e.preventDefault(); setErr(null); setBusy(true);
    try { await login(email, password); router.replace("/"); } catch (x) { setErr(x instanceof ApiError ? x.message : "Could not sign in"); } finally { setBusy(false); }
  }
  return (
    <Card title="Sign in">
      <form onSubmit={submit} className="space-y-4" noValidate>
        {expired && !err && <Alert tone="warn">Your session expired. Please sign in again; your work is saved.</Alert>}
        {err && <Alert tone="danger">{err}</Alert>}
        <Field label="Email">{(id) => <Input id={id} type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>
        <Field label="Password">{(id) => <Input id={id} type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />}</Field>
        <Button type="submit" variant="primary" loading={busy} className="w-full">Sign in</Button>
        <p className="text-center text-sm text-ink-soft">New here? <Link className="text-accent underline" href="/register">Create an account</Link></p>
      </form>
    </Card>
  );
}

export default function LoginPage() { return <Suspense fallback={null}><LoginInner /></Suspense>; }
