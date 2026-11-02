"use client";

import { useCallback, useState } from "react";
import { useRouter } from "next/navigation";

import { AppHeader } from "@/components/AppHeader";
import { RequireAuth } from "@/components/AuthGuard";
import { IconPlus, IconSpark } from "@/components/Icons";
import { AnnouncementBanner, SiteFooter } from "@/components/SiteChrome";
import { SessionRow } from "@/components/workspace/SessionRow";
import { Button } from "@/components/ui/Button";
import { ErrorState, EmptyState } from "@/components/ui/EmptyState";
import { SkeletonList } from "@/components/ui/Skeleton";
import { describeError } from "@/lib/format";
import { useNow } from "@/lib/hooks";
import { useSessionList } from "@/lib/use-sessions";

function Sessions() {
  const router = useRouter();
  const list = useSessionList();
  const now = useNow(1000);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const create = useCallback(async () => {
    setError(null);
    setCreating(true);
    try {
      const created = await list.createOptimistic();
      router.push(`/chat/${created.id}`);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setCreating(false);
    }
  }, [list, router]);

  const remove = useCallback(
    async (id: string) => {
      if (!window.confirm("Xóa phiên này? Môi trường tạm thời, file và lịch sử sẽ bị hủy ngay.")) {
        return;
      }
      await list.remove(id);
    },
    [list],
  );

  const active = list.sessions.filter((session) => session.status === "ACTIVE").length;

  return (
    <main id="main" className="mx-auto w-full max-w-4xl px-4 py-8">
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div className="space-y-1">
          <h1 className="text-xl font-semibold tracking-tight">Cuộc trò chuyện</h1>
          <p className="text-sm text-muted">
            {list.loading
              ? "Đang tải danh sách phiên…"
              : `${list.sessions.length} phiên · ${active} phiên đang hoạt động`}
          </p>
        </div>
        <Button size="lg" onClick={() => void create()} loading={creating}>
          <IconPlus size={16} />
          Cuộc trò chuyện mới
        </Button>
      </div>

      {error ? <ErrorState className="mb-4" message={error} /> : null}
      {list.error ? (
        <ErrorState className="mb-4" message={list.error} onRetry={() => void list.refresh()} />
      ) : null}

      <section aria-label="Danh sách phiên làm việc">
        {list.loading ? (
          <SkeletonList rows={4} />
        ) : list.sessions.length === 0 ? (
          <EmptyState
            icon={<IconSpark size={20} />}
            title="Chưa có phiên làm việc nào"
            description="Bắt đầu một cuộc trò chuyện để agent tạo tài liệu (Word, PDF, Excel, PowerPoint) và chạy mã trong môi trường tạm thời."
            action={
              <Button onClick={() => void create()} loading={creating}>
                <IconPlus size={15} />
                Tạo phiên đầu tiên
              </Button>
            }
          />
        ) : (
          <ul className="card space-y-1 p-1.5">
            {list.sessions.map((session) => (
              <SessionRow
                key={session.id}
                session={session}
                now={now}
                anchorAt={list.anchorAt}
                onDelete={(id) => void remove(id)}
              />
            ))}
          </ul>
        )}
      </section>

      <p className="mt-6 text-center text-xs text-faint">
        Mỗi phiên có tối đa 24 giờ. Khi hết hạn, môi trường tạm thời và toàn bộ file của phiên bị xóa.
      </p>
    </main>
  );
}

export default function ChatIndexPage() {
  return (
    <RequireAuth>
      <AnnouncementBanner />
      <div className="flex min-h-dvh flex-col bg-canvas">
        <AppHeader active="chat" />
        <div className="flex-1">
          <Sessions />
        </div>
        <SiteFooter />
      </div>
    </RequireAuth>
  );
}
