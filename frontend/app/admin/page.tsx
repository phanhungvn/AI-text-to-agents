"use client";

import { useEffect, useState } from "react";

import { AppHeader } from "@/components/AppHeader";
import { RequireAdmin } from "@/components/AuthGuard";
import { AiTab } from "@/components/admin/Ai";
import { AuditTab } from "@/components/admin/Audit";
import { CouponsTab } from "@/components/admin/Coupons";
import { HomeTab } from "@/components/admin/Home";
import { LimitsTab } from "@/components/admin/Limits";
import { LogsTab } from "@/components/admin/Logs";
import { ModelsTab } from "@/components/admin/Models";
import { PlansTab } from "@/components/admin/Plans";
import { SessionsTab } from "@/components/admin/Sessions";
import { SiteTab } from "@/components/admin/SiteSettings";
import { UsersTab } from "@/components/admin/Users";
import { GROUPS, TABS, type TabKey } from "@/components/admin/tabs";
import { Badge } from "@/components/ui/Badge";
import { cn } from "@/lib/utils";

function tabFromHash(): TabKey {
  const raw = window.location.hash.replace("#", "");
  return TABS.some((tab) => tab.key === raw) ? (raw as TabKey) : "home";
}

function AdminDashboard() {
  const [tab, setTab] = useState<TabKey>("home");

  // The tab lives in the URL hash so a dashboard link can be shared or reloaded
  // without pulling in a router search param (and the Suspense boundary it needs).
  useEffect(() => {
    setTab(tabFromHash());
    const onHashChange = () => setTab(tabFromHash());
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  const select = (next: TabKey) => {
    setTab(next);
    window.history.replaceState(null, "", `#${next}`);
  };

  const meta = TABS.find((item) => item.key === tab) ?? TABS[0];

  return (
    <div className="mx-auto w-full max-w-[88rem] gap-5 px-3 py-5 sm:px-5 lg:flex">
      <nav aria-label="Các mục quản trị" className="mb-4 lg:mb-0 lg:w-56 lg:shrink-0">
        <div className="scroll-slim -mx-3 flex gap-3 overflow-x-auto px-3 pb-1 lg:sticky lg:top-16 lg:mx-0 lg:flex-col lg:overflow-visible lg:px-0 lg:pb-0">
          {GROUPS.map((group) => (
            <div key={group} className="space-y-1">
              <p className="hidden px-3 pt-2 text-[0.65rem] font-semibold uppercase tracking-[0.16em] text-faint lg:block">
                {group}
              </p>
              <div className="flex gap-1.5 lg:flex-col">
                {TABS.filter((item) => item.group === group).map((item) => (
                  <button
                    key={item.key}
                    type="button"
                    aria-current={tab === item.key ? "page" : undefined}
                    onClick={() => select(item.key)}
                    className={cn(
                      "inline-flex shrink-0 items-center gap-2 rounded-xl px-3 py-2 text-sm transition-colors lg:w-full",
                      tab === item.key
                        ? "bg-accent-soft font-medium text-accent-ink"
                        : "text-muted hover:bg-elevated hover:text-ink",
                    )}
                  >
                    <span className={tab === item.key ? "text-accent" : "text-faint"}>{item.icon}</span>
                    {item.label}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      </nav>

      <main id="main" className="min-w-0 flex-1">
        <div className="mb-4 flex flex-wrap items-start justify-between gap-2">
          <div className="space-y-1">
            <h1 className="text-xl font-semibold tracking-tight">{meta.title}</h1>
            <p className="max-w-3xl text-sm text-muted">{meta.subtitle}</p>
          </div>
          <Badge tone="neutral" title="Bảng này chỉ đọc số liệu và sửa cấu hình — không có shell trên máy chủ">
            Không truy cập máy chủ
          </Badge>
        </div>

        <div key={tab} className="animate-fade-in">
          {tab === "home" ? <HomeTab onNavigate={select} /> : null}
          {tab === "sessions" ? <SessionsTab /> : null}
          {tab === "logs" ? <LogsTab /> : null}
          {tab === "audit" ? <AuditTab /> : null}
          {tab === "ai" ? <AiTab /> : null}
          {tab === "models" ? <ModelsTab /> : null}
          {tab === "chat" ? <LimitsTab /> : null}
          {tab === "site" ? <SiteTab /> : null}
          {tab === "plans" ? <PlansTab /> : null}
          {tab === "coupons" ? <CouponsTab /> : null}
          {tab === "users" ? <UsersTab /> : null}
        </div>
      </main>
    </div>
  );
}

export default function AdminPage() {
  return (
    <RequireAdmin>
      <div className="min-h-dvh bg-canvas">
        <AppHeader active="admin" />
        <AdminDashboard />
      </div>
    </RequireAdmin>
  );
}
