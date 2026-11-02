"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";

import {
  IconLogout,
  IconPlus,
  IconSettings,
  IconShield,
  IconSpark,
} from "@/components/Icons";
import { SessionRow } from "@/components/workspace/SessionRow";
import { Button } from "@/components/ui/Button";
import { EmptyState, ErrorState } from "@/components/ui/EmptyState";
import { SkeletonList } from "@/components/ui/Skeleton";
import { useToast } from "@/components/ui/Toast";
import { useAuth } from "@/lib/auth";
import { useNow } from "@/lib/hooks";
import type { SessionListState } from "@/lib/use-sessions";
import { cn } from "@/lib/utils";

export function SessionSidebar({
  currentId,
  list,
  onNewChat,
  onNavigated,
  className,
}: {
  currentId?: string;
  list: SessionListState;
  onNewChat: () => void;
  onNavigated?: () => void;
  className?: string;
}) {
  const router = useRouter();
  const { user, isAdmin, signOut } = useAuth();
  const toast = useToast();
  const now = useNow(1000);

  const handleDelete = async (id: string) => {
    if (!window.confirm("Xóa phiên này? Môi trường tạm thời, file và lịch sử sẽ bị hủy ngay.")) {
      return;
    }
    const wasCurrent = id === currentId;
    await list.remove(id);
    toast.info(wasCurrent ? "Đã xoá đoạn chat" : "Đã xoá đoạn chat", "Môi trường tạm và file của phiên này đã bị huỷ.");
    if (wasCurrent) router.push("/chat");
  };

  return (
    <aside
      aria-label="Danh sách phiên làm việc"
      className={cn("flex h-full min-h-0 flex-col gap-3 border-r border-line bg-panel p-3", className)}
    >
      <Link
        href="/chat"
        className="flex items-center gap-2 rounded-xl px-1.5 py-1"
        aria-label="Agent Studio — trang chủ"
      >
        <span className="grid h-8 w-8 place-items-center rounded-xl bg-accent text-white">
          <IconSpark size={16} />
        </span>
        <span className="min-w-0">
          <span className="block text-sm font-semibold leading-tight">Agent Studio</span>
          <span className="block truncate text-[0.68rem] text-faint">Không gian làm việc AI Agent</span>
        </span>
      </Link>

      <Button className="w-full" onClick={onNewChat}>
        <IconPlus size={15} />
        Cuộc trò chuyện mới
      </Button>

      {list.error ? <ErrorState message={list.error} onRetry={() => void list.refresh()} /> : null}

      <nav aria-label="Các phiên gần đây" className="min-h-0 flex-1 overflow-y-auto scroll-slim">
        {list.loading ? (
          <SkeletonList rows={5} />
        ) : list.sessions.length === 0 ? (
          <EmptyState
            className="mt-2 px-3 py-7"
            title="Chưa có phiên nào"
            description="Bắt đầu một cuộc trò chuyện để agent tạo tài liệu và chạy mã trong môi trường tạm thời."
          />
        ) : (
          <ul className="space-y-0.5">
            {list.sessions.map((session) => (
              <SessionRow
                key={session.id}
                session={session}
                now={now}
                anchorAt={list.anchorAt}
                active={session.id === currentId}
                onDelete={(id) => void handleDelete(id)}
              />
            ))}
          </ul>
        )}
      </nav>

      <footer className="space-y-2 border-t border-line pt-3">
        <div className="min-w-0 rounded-xl bg-elevated px-3 py-2">
          <p className="truncate text-xs font-medium text-ink" title={user?.email}>
            {user?.email ?? "Chưa đăng nhập"}
          </p>
          <p className="text-[0.65rem] uppercase tracking-wider text-faint">
            {user?.role === "admin" ? "quản trị viên" : "thành viên"}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-1">
          <Link
            href="/settings"
            onClick={onNavigated}
            className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-xl border border-line px-2 py-1.5 text-xs text-muted hover:bg-elevated hover:text-ink"
          >
            <IconSettings size={14} />
            Cài đặt
          </Link>
          {isAdmin ? (
            <Link
              href="/admin"
              onClick={onNavigated}
              className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-xl border border-line px-2 py-1.5 text-xs text-muted hover:bg-elevated hover:text-ink"
            >
              <IconShield size={14} />
              Quản trị
            </Link>
          ) : null}
          <button
            type="button"
            onClick={() => {
              void signOut().then(() => router.push("/login"));
            }}
            className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-line px-2 py-1.5 text-xs text-muted hover:bg-danger/10 hover:text-danger"
          >
            <IconLogout size={14} />
            Đăng xuất
          </button>
        </div>
      </footer>
    </aside>
  );
}
