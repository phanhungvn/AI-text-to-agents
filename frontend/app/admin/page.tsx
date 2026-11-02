"use client";

import { useState, type ReactNode } from "react";

import { AppHeader } from "@/components/AppHeader";
import { RequireAdmin } from "@/components/AuthGuard";
import { AiTab } from "@/components/admin/Ai";
import { AuditTab } from "@/components/admin/Audit";
import { LimitsTab } from "@/components/admin/Limits";
import { OverviewTab } from "@/components/admin/Overview";
import { TabButton } from "@/components/admin/Primitives";
import { SessionsTab } from "@/components/admin/Sessions";
import { UsersTab } from "@/components/admin/Users";
import {
  IconActivity,
  IconClock,
  IconList,
  IconSettings,
  IconSpark,
  IconUsers,
} from "@/components/Icons";

type TabKey = "overview" | "users" | "sessions" | "limits" | "ai" | "audit";

const TABS: Array<{ key: TabKey; label: string; icon: ReactNode }> = [
  { key: "overview", label: "Tổng quan", icon: <IconActivity size={14} /> },
  { key: "users", label: "Người dùng", icon: <IconUsers size={14} /> },
  { key: "sessions", label: "Phiên", icon: <IconClock size={14} /> },
  { key: "limits", label: "Giới hạn", icon: <IconSettings size={14} /> },
  { key: "ai", label: "AI", icon: <IconSpark size={14} /> },
  { key: "audit", label: "Kiểm toán", icon: <IconList size={14} /> },
];

function AdminDashboard() {
  const [tab, setTab] = useState<TabKey>("overview");

  return (
    <main id="main" className="mx-auto w-full max-w-6xl px-4 py-8">
      <div className="mb-6 space-y-1">
        <h1 className="text-xl font-semibold tracking-tight">Bảng quản trị</h1>
        <p className="text-sm text-muted">
          Thống kê và điều khiển nền tảng. Không có quyền truy cập máy chủ, đường dẫn hệ thống hay
          thông tin bí mật — chỉ số liệu, giới hạn và cấu hình kết nối AI (khoá AI không bao giờ được
          gửi trở lại trình duyệt).
        </p>
      </div>

      <nav
        aria-label="Các mục quản trị"
        className="mb-5 flex flex-wrap gap-1 rounded-2xl border border-line bg-panel p-1.5"
      >
        {TABS.map((item) => (
          <TabButton key={item.key} active={tab === item.key} onClick={() => setTab(item.key)} icon={item.icon}>
            {item.label}
          </TabButton>
        ))}
      </nav>

      <div key={tab} className="animate-fade-in">
        {tab === "overview" ? <OverviewTab /> : null}
        {tab === "users" ? <UsersTab /> : null}
        {tab === "sessions" ? <SessionsTab /> : null}
        {tab === "limits" ? <LimitsTab /> : null}
        {tab === "ai" ? <AiTab /> : null}
        {tab === "audit" ? <AuditTab /> : null}
      </div>
    </main>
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
