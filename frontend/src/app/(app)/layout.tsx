"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { Logo } from "@/components/Logo";
import { Button, Spinner, cx } from "@/components/ui";
import { useAuth } from "@/lib/auth";

const NAV = [{ href: "/", label: "Dashboard" }, { href: "/blogs/new", label: "New blog" }, { href: "/library", label: "Library" }, { href: "/trends", label: "Trends" },
  { href: "/analytics", label: "Analytics" }, { href: "/settings", label: "Settings" }];

export default function AppLayout({ children }: { children: ReactNode }) {
  const { user, loading, logout, expired } = useAuth(); const router = useRouter(); const path = usePathname(); const [openFor, setOpenFor] = useState<string | null>(null); const open = openFor === path; const setOpen = (v: boolean) => setOpenFor(v ? path : null); // closes automatically on navigation
  useEffect(() => { if (!loading && !user) router.replace(expired ? "/login?expired=1" : "/login"); }, [loading, user, router, expired]);
  if (loading || !user) return <div className="flex min-h-screen items-center justify-center text-ink-soft"><Spinner size={22} /></div>;
  const nav = (
    <nav aria-label="Main" className="space-y-1">
      {NAV.map((n) => {
        const active = n.href === "/" ? path === "/" : path.startsWith(n.href);
        return <Link key={n.href} href={n.href} aria-current={active ? "page" : undefined} className={cx("block rounded-md px-3 py-2 text-sm font-medium", active ? "bg-accent-soft text-accent" : "text-ink-soft hover:bg-line/50")}>{n.label}</Link>;
      })}
    </nav>
  );
  return (
    <div className="min-h-screen md:grid md:grid-cols-[220px_1fr]">
      <aside className="hidden border-r border-line bg-surface p-4 md:flex md:flex-col md:justify-between">
        <div className="space-y-6"><Logo />{nav}</div>
        <div className="space-y-2 text-sm"><p className="truncate text-ink-soft" title={user.email}>{user.display_name || user.email}</p><Button variant="ghost" className="w-full justify-start" onClick={async () => { await logout(); router.replace("/login"); }}>Sign out</Button></div>
      </aside>
      <header className="flex items-center justify-between border-b border-line bg-surface px-4 py-3 md:hidden">
        <Logo /><Button variant="secondary" aria-expanded={open} aria-controls="mobile-nav" onClick={() => setOpen(!open)}>Menu</Button>
      </header>
      {open && <div id="mobile-nav" className="border-b border-line bg-surface p-4 md:hidden">{nav}<Button variant="ghost" className="mt-2 w-full justify-start" onClick={async () => { await logout(); router.replace("/login"); }}>Sign out</Button></div>}
      <main className="mx-auto w-full max-w-6xl px-4 py-6 md:px-8">{children}</main>
    </div>
  );
}
