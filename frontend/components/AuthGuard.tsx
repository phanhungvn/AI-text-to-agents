"use client";

import { useEffect, type ReactNode } from "react";
import { useRouter } from "next/navigation";

import { useAuth } from "@/lib/auth";
import { SkeletonCard } from "@/components/ui/Skeleton";

function Waiting({ label }: { label: string }) {
  return (
    <div className="grid min-h-dvh place-items-center px-4">
      <div className="w-full max-w-sm space-y-3">
        <SkeletonCard lines={3} />
        <p role="status" className="text-center text-xs text-faint">
          {label}
        </p>
      </div>
    </div>
  );
}

/** Unauthenticated users are sent to /login; while `me` loads a skeleton shows. */
export function RequireAuth({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (status === "anonymous") router.replace("/login");
  }, [router, status]);

  if (status === "loading") return <Waiting label="Đang kiểm tra phiên đăng nhập…" />;
  if (status === "anonymous") return <Waiting label="Đang chuyển tới trang đăng nhập…" />;
  return <>{children}</>;
}

/** Only role=admin reaches /admin; everyone else goes back to /chat. */
export function RequireAdmin({ children }: { children: ReactNode }) {
  const { status, isAdmin } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (status === "anonymous") router.replace("/login");
    if (status === "authenticated" && !isAdmin) router.replace("/chat");
  }, [isAdmin, router, status]);

  if (status === "loading") return <Waiting label="Đang tải bảng quản trị…" />;
  if (status === "anonymous") return <Waiting label="Đang chuyển tới trang đăng nhập…" />;
  if (!isAdmin) return <Waiting label="Bạn không có quyền truy cập trang quản trị…" />;
  return <>{children}</>;
}
