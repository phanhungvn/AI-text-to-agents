"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { AppHeader } from "@/components/AppHeader";
import { RequireAuth } from "@/components/AuthGuard";
import { IconClock, IconLogout, IconShield } from "@/components/Icons";
import { AnnouncementBanner, SiteFooter } from "@/components/SiteChrome";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { ErrorState } from "@/components/ui/EmptyState";
import { SkeletonCard } from "@/components/ui/Skeleton";
import { getHealth, type HealthResponse } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatLimitValue, limitLabel } from "@/lib/format";

function InfoRow({ label, value, mono = false }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="flex items-baseline justify-between gap-3 border-b border-line py-2 last:border-0">
      <dt className="text-xs text-muted">{label}</dt>
      <dd className={mono ? "min-w-0 truncate font-mono text-sm text-ink" : "text-sm font-medium text-ink"}>
        {value}
      </dd>
    </div>
  );
}

function Settings() {
  const router = useRouter();
  const { user, limits, signOut } = useAuth();
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [signingOut, setSigningOut] = useState(false);

  useEffect(() => {
    let cancelled = false;
    getHealth()
      .then((value) => {
        if (!cancelled) setHealth(value);
      })
      .catch(() => {
        if (!cancelled) setHealthError("Máy chủ không phản hồi. Một số tính năng có thể tạm gián đoạn.");
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const limitEntries = Object.entries(limits).filter(
    ([, value]) => value !== null && value !== undefined,
  );

  return (
    <main id="main" className="mx-auto w-full max-w-3xl px-4 py-8">
      <h1 className="mb-1 text-xl font-semibold tracking-tight">Cài đặt</h1>
      <p className="mb-6 text-sm text-muted">
        Thông tin tài khoản và giới hạn tài nguyên áp dụng cho phiên làm việc của bạn.
      </p>

      <div className="space-y-4">
        <section aria-label="Thông tin tài khoản" className="card p-5">
          <h2 className="panel-title mb-3">Tài khoản</h2>
          <dl className="grid gap-x-6 sm:grid-cols-2">
            <InfoRow label="Họ tên" value={user?.name || "—"} />
            <InfoRow label="Email" value={user?.email || "—"} mono />
            <div className="flex items-baseline justify-between gap-3 border-b border-line py-2 sm:border-0">
              <dt className="text-xs text-muted">Vai trò</dt>
              <dd>
                <Badge tone={user?.role === "admin" ? "accent" : "neutral"}>
                  {user?.role === "admin" ? "quản trị viên" : "thành viên"}
                </Badge>
              </dd>
            </div>
            <InfoRow label="Mã người dùng" value={user?.id || "—"} mono />
          </dl>

          <div className="mt-4 flex flex-wrap items-center gap-2">
            <Button
              variant="danger"
              loading={signingOut}
              onClick={() => {
                setSigningOut(true);
                void signOut().then(() => router.replace("/login"));
              }}
            >
              <IconLogout size={15} />
              Đăng xuất
            </Button>
            <Link
              href="/chat"
              className="inline-flex items-center gap-1.5 rounded-xl border border-line px-3 py-2 text-sm text-muted hover:bg-elevated hover:text-ink"
            >
              <IconClock size={15} />
              Quay lại trò chuyện
            </Link>
            {user?.role === "admin" ? (
              <Link
                href="/admin"
                className="inline-flex items-center gap-1.5 rounded-xl border border-line px-3 py-2 text-sm text-muted hover:bg-elevated hover:text-ink"
              >
                <IconShield size={15} />
                Bảng quản trị
              </Link>
            ) : null}
          </div>
        </section>

        <section aria-label="Giới hạn tài nguyên" className="card p-5">
          <h2 className="panel-title mb-3">Giới hạn phiên &amp; môi trường tạm thời</h2>
          {limitEntries.length === 0 ? (
            <SkeletonCard lines={4} />
          ) : (
            <dl className="grid gap-x-8 sm:grid-cols-2">
              {limitEntries.map(([key, value]) => (
                <InfoRow
                  key={key}
                  label={limitLabel(key)}
                  value={formatLimitValue(key, value as number | string | boolean)}
                />
              ))}
            </dl>
          )}
          <p className="mt-3 text-xs text-faint">
            Khi phiên chạm giới hạn (thời lượng, dung lượng hoặc số bước), agent sẽ dừng và môi trường
            tạm thời được giải phóng.
          </p>
        </section>

        <section aria-label="Trạng thái nền tảng" className="card p-5">
          <h2 className="panel-title mb-3">Trạng thái nền tảng</h2>
          {healthError ? <ErrorState message={healthError} /> : null}
          {health ? (
            <dl className="grid gap-x-8 sm:grid-cols-2">
              <InfoRow label="API" value={health.status === "ok" ? "hoạt động" : health.status} />
              <InfoRow label="Phiên bản" value={health.version} mono />
              <InfoRow label="Kiểu cách ly" value={health.sandbox_runtime} mono />
              <InfoRow
                label="Thời gian máy chủ"
                value={new Date(health.time).toLocaleString("vi-VN", { hour12: false })}
              />
            </dl>
          ) : null}
        </section>
      </div>
    </main>
  );
}

export default function SettingsPage() {
  return (
    <RequireAuth>
      <AnnouncementBanner />
      <div className="flex min-h-dvh flex-col bg-canvas">
        <AppHeader active="settings" />
        <div className="flex-1">
          <Settings />
        </div>
        <SiteFooter />
      </div>
    </RequireAuth>
  );
}
