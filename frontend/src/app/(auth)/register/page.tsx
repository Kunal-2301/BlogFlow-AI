"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Alert, Button, Card, Field, Input } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export function validatePassword(pw: string): string | null {
  if (pw.length < 10) return "Use at least 10 characters.";
  if (!/[a-z]/.test(pw) || !/[A-Z]/.test(pw)) return "Include upper and lower case letters.";
  if (!/\d/.test(pw)) return "Include at least one digit.";
  return null;
}

export default function RegisterPage() {
  const { register } = useAuth(); const router = useRouter();
  const [f, setF] = useState({ name: "", email: "", password: "" });
  const [err, setErr] = useState<string | null>(null); const [busy, setBusy] = useState(false);
  const pwErr = f.password ? validatePassword(f.password) : null;
  async function submit(e: FormEvent) {
    e.preventDefault(); setErr(null);
    if (validatePassword(f.password)) return;
    setBusy(true);
    try { await register(f.email, f.password, f.name); router.replace("/settings?welcome=1"); } catch (x) { setErr(x instanceof ApiError ? x.message : "Could not register"); } finally { setBusy(false); }
  }
  return (
    <Card title="Create your account">
      <form onSubmit={submit} className="space-y-4" noValidate>
        {err && <Alert tone="danger">{err}</Alert>}
        <Field label="Name">{(id) => <Input id={id} autoComplete="name" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />}</Field>
        <Field label="Email">{(id) => <Input id={id} type="email" autoComplete="email" required value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} />}</Field>
        <Field label="Password" hint="At least 10 characters with upper/lower case and a digit." error={pwErr ?? undefined}>
          {(id, d) => <Input id={id} aria-describedby={d} type="password" autoComplete="new-password" required value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} />}
        </Field>
        <Button type="submit" variant="primary" loading={busy} disabled={!f.email || !f.password || !!pwErr} className="w-full">Create account</Button>
        <p className="text-center text-sm text-ink-soft">Already registered? <Link className="text-accent underline" href="/login">Sign in</Link></p>
      </form>
    </Card>
  );
}
