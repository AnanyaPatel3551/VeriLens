"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import {
  BookOpen,
  CheckSquare,
  FileSearch,
  ListChecks,
  Menu,
  Plus,
  X,
} from "lucide-react";
import { apiFetch, type HealthResponse } from "@/lib/api";

const NAV_ITEMS = [
  { href: "/runs", label: "Research runs", icon: ListChecks },
  { href: "/library", label: "Document library", icon: BookOpen },
  { href: "/evaluations", label: "Evaluations", icon: CheckSquare },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);

  useEffect(() => {
    let active = true;
    const load = () => {
      apiFetch<HealthResponse>("/api/health")
        .then((res) => {
          if (active) setHealth(res);
        })
        .catch(() => {
          if (active) setHealth(null);
        });
    };
    load();
    const timer = window.setInterval(load, 20_000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  const serviceStatus = (key: string) => health?.services?.[key] ?? "unavailable";

  const sidebarContent = (
    <div className="flex h-full flex-col justify-between px-3 py-5">
      <div>
        <div className="mb-5 flex items-center justify-between px-2">
          <Link href="/" className="flex items-center gap-2 text-[var(--ink)]">
            <span className="flex h-7 w-7 items-center justify-center rounded border border-[var(--rule)] bg-white">
              <FileSearch className="h-4 w-4" aria-hidden="true" />
            </span>
            <span className="font-editorial text-lg font-semibold tracking-tight">
              VeriLens
            </span>
          </Link>
          <button
            type="button"
            className="rounded p-1 text-[var(--ink-muted)] lg:hidden"
            onClick={() => setDrawerOpen(false)}
            aria-label="Close navigation"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <Link
          href="/"
          onClick={() => setDrawerOpen(false)}
          className="mb-5 flex items-center justify-center gap-2 rounded-md bg-[var(--ink)] px-3 py-2 text-sm font-medium text-white transition hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
        >
          <Plus className="h-4 w-4" aria-hidden="true" />
          New research
        </Link>

        <nav aria-label="Workspace" className="space-y-1">
          {NAV_ITEMS.map(({ href, label, icon: Icon }) => {
            const active =
              pathname === href || pathname.startsWith(href + "/");
            return (
              <Link
                key={href}
                href={href}
                onClick={() => setDrawerOpen(false)}
                className={`flex items-center gap-2.5 rounded-md px-2.5 py-2 text-sm transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] ${
                  active
                    ? "bg-white font-medium text-[var(--ink)] shadow-[inset_0_0_0_1px_var(--rule)]"
                    : "text-[var(--ink-muted)] hover:bg-white/60 hover:text-[var(--ink)]"
                }`}
              >
                <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                {label}
              </Link>
            );
          })}
        </nav>
      </div>

      <div className="border-t border-[var(--rule)] px-2 pt-4 text-xs">
        <div className="space-y-1.5 text-[var(--ink-muted)]">
          {[
            { key: "ai_gateway", label: "AI gateway" },
            { key: "langfuse", label: "Langfuse" },
            { key: "postgres", label: "Postgres + pgvector" },
          ].map(({ key, label }) => {
            const status = serviceStatus(key);
            const ok = status === "healthy";
            return (
              <div key={key} className="flex items-center justify-between">
                <span>{label}</span>
                <span className="flex items-center gap-1.5 font-medium">
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      ok ? "bg-[var(--supported)]" : "bg-[var(--unverified)]"
                    }`}
                    aria-hidden="true"
                  />
                  {ok ? "Healthy" : "Unavailable"}
                </span>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen bg-[var(--paper)] lg:flex">
      {/* Desktop rail */}
      <aside className="hidden w-60 shrink-0 border-r border-[var(--rule)] bg-[var(--chrome)] lg:sticky lg:top-0 lg:block lg:h-screen">
        {sidebarContent}
      </aside>

      {/* Mobile header */}
      <header className="sticky top-0 z-30 flex items-center justify-between border-b border-[var(--rule)] bg-[var(--chrome)] px-4 py-3 lg:hidden">
        <button
          type="button"
          onClick={() => setDrawerOpen(true)}
          className="rounded p-1.5 text-[var(--ink)] hover:bg-white/70"
          aria-label="Open navigation"
        >
          <Menu className="h-5 w-5" />
        </button>
        <Link
          href="/"
          className="font-editorial text-lg font-semibold text-[var(--ink)]"
        >
          VeriLens
        </Link>
        <Link
          href="/"
          className="rounded border border-[var(--rule)] bg-white px-2.5 py-1 text-xs font-medium"
        >
          New
        </Link>
      </header>

      {/* Mobile drawer */}
      {drawerOpen && (
        <div className="fixed inset-0 z-40 flex lg:hidden">
          <div
            className="fixed inset-0 bg-black/25"
            onClick={() => setDrawerOpen(false)}
            aria-hidden="true"
          />
          <aside className="relative z-50 w-64 max-w-[80vw] bg-[var(--chrome)] shadow-xl">
            {sidebarContent}
          </aside>
        </div>
      )}

      <main className="min-w-0 flex-1">{children}</main>
    </div>
  );
}
