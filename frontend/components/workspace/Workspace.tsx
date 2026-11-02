"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import {
  IconList,
  IconPlus,
  IconRefresh,
  IconStop,
  IconTerminal,
} from "@/components/Icons";
import { Composer } from "@/components/workspace/Composer";
import { FilePanel } from "@/components/workspace/FilePanel";
import { MessageThread } from "@/components/workspace/MessageThread";
import { SandboxStatus } from "@/components/workspace/SandboxStatus";
import { SessionCountdown } from "@/components/workspace/SessionCountdown";
import { SessionSidebar } from "@/components/workspace/SessionSidebar";
import { StepsTimeline } from "@/components/workspace/StepsTimeline";
import { TaskHistory } from "@/components/workspace/TaskHistory";
import { Button } from "@/components/ui/Button";
import { Drawer } from "@/components/ui/Drawer";
import { EmptyState, ErrorState } from "@/components/ui/EmptyState";
import { SkeletonCard } from "@/components/ui/Skeleton";
import { useAuth } from "@/lib/auth";
import { UI, describeError } from "@/lib/format";
import { useMediaQuery } from "@/lib/hooks";
import { useSessionList } from "@/lib/use-sessions";
import { useWorkspace } from "@/lib/use-workspace";
import type { Limits } from "@/lib/api";

function RightPanelContent({
  sessionId,
  limits,
  files,
  filesLoading,
  filesError,
  sandbox,
  sandboxError,
  tasks,
  countdown,
  totalSeconds,
  expired,
  loading,
  onRefreshFiles,
  onNewSession,
}: {
  sessionId: string;
  limits: Limits;
  files: ReturnType<typeof useWorkspace>["files"];
  filesLoading: boolean;
  filesError: string | null;
  sandbox: ReturnType<typeof useWorkspace>["sandbox"];
  sandboxError: string | null;
  tasks: ReturnType<typeof useWorkspace>["tasks"];
  countdown: ReturnType<typeof useWorkspace>["countdown"];
  totalSeconds: number;
  expired: boolean;
  loading: boolean;
  onRefreshFiles: () => void;
  onNewSession: () => void;
}) {
  return (
    <div className="space-y-3 p-3">
      <SessionCountdown
        remaining={countdown.remaining}
        total={totalSeconds}
        loading={loading}
        expired={expired}
        onNewSession={onNewSession}
      />
      <SandboxStatus
        sandbox={sandbox}
        fallbackLimits={limits}
        loading={loading}
        error={sandboxError}
      />
      <FilePanel
        sessionId={sessionId}
        data={files}
        loading={filesLoading}
        error={filesError}
        expired={expired}
        onUploaded={onRefreshFiles}
        onRefresh={onRefreshFiles}
      />
      <TaskHistory tasks={tasks} />
    </div>
  );
}

export function Workspace({ sessionId }: { sessionId: string }) {
  const router = useRouter();
  const { limits } = useAuth();
  const list = useSessionList();
  const workspace = useWorkspace(sessionId);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [panelOpen, setPanelOpen] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  const isTabletDown = useMediaQuery("(max-width: 1279px)");
  const isMobileDown = useMediaQuery("(max-width: 767px)");

  const threadRef = useRef<HTMLDivElement>(null);
  const stickToBottom = useRef(true);

  useEffect(() => {
    if (!toast) return;
    const id = window.setTimeout(() => setToast(null), 4500);
    return () => window.clearTimeout(id);
  }, [toast]);

  const startNewSession = useCallback(async () => {
    try {
      const created = await list.createOptimistic();
      setSidebarOpen(false);
      setPanelOpen(false);
      router.push(`/chat/${created.id}`);
    } catch (err) {
      setToast(describeError(err));
    }
  }, [list, router]);

  const scrollToBottom = useCallback(() => {
    const el = threadRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
  }, []);

  useEffect(() => {
    if (stickToBottom.current) scrollToBottom();
  }, [scrollToBottom, workspace.items]);

  const onThreadScroll = useCallback(() => {
    const el = threadRef.current;
    if (!el) return;
    stickToBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 140;
  }, []);

  const headerTitle = useMemo(
    () => workspace.session?.title?.trim() || "Cuộc trò chuyện mới",
    [workspace.session?.title],
  );

  const sidebar = (
    <SessionSidebar
      currentId={sessionId}
      list={list}
      onNewChat={() => void startNewSession()}
      onNavigated={() => setSidebarOpen(false)}
    />
  );

  const rightPanel = (
    <RightPanelContent
      sessionId={sessionId}
      limits={limits}
      files={workspace.files}
      filesLoading={workspace.filesLoading}
      filesError={workspace.filesError}
      sandbox={workspace.sandbox}
      sandboxError={workspace.sandboxError}
      tasks={workspace.tasks}
      countdown={workspace.countdown}
      totalSeconds={workspace.totalSeconds}
      expired={workspace.expired}
      loading={workspace.loading}
      onRefreshFiles={workspace.refreshFiles}
      onNewSession={() => void startNewSession()}
    />
  );

  return (
    <div className="flex h-dvh w-full overflow-hidden bg-canvas">
      {!isMobileDown ? <div className="w-[19rem] shrink-0">{sidebar}</div> : null}

      <main id="main" className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center gap-2 border-b border-line bg-panel/85 px-3 py-2.5 backdrop-blur">
          {isMobileDown ? (
            <Button
              variant="ghost"
              size="icon"
              onClick={() => setSidebarOpen(true)}
              aria-label="Mở danh sách phiên"
            >
              <IconList size={17} />
            </Button>
          ) : null}

          <div className="min-w-0 flex-1">
            <h1 className="truncate text-sm font-semibold">{headerTitle}</h1>
            <p className="flex items-center gap-2 text-[0.68rem] text-faint">
              <span className="font-mono tabular-nums">
                {workspace.expired ? "00:00:00" : workspace.countdown.label}
              </span>
              <span aria-hidden="true">·</span>
              <span>
                {workspace.expired
                  ? "đã kết thúc"
                  : workspace.running
                    ? "agent đang chạy"
                    : "sẵn sàng"}
              </span>
            </p>
          </div>

          {workspace.running ? (
            <Button variant="danger" size="sm" onClick={workspace.stop}>
              <IconStop size={12} />
              Dừng agent
            </Button>
          ) : (
            <Button
              variant="ghost"
              size="sm"
              onClick={workspace.refreshFiles}
              disabled={workspace.expired}
              aria-label="Làm mới dữ liệu phiên"
              title="Làm mới dữ liệu phiên"
            >
              <IconRefresh size={14} />
            </Button>
          )}

          <Button variant="secondary" size="sm" onClick={() => void startNewSession()}>
            <IconPlus size={14} />
            <span className="hidden sm:inline">Phiên mới</span>
          </Button>

          {isTabletDown ? (
            <Button
              variant="ghost"
              size="icon"
              onClick={() => setPanelOpen(true)}
              aria-label="Mở bảng môi trường và tài nguyên"
              title="Môi trường & tài nguyên"
            >
              <IconTerminal size={17} />
            </Button>
          ) : null}
        </header>

        <div
          ref={threadRef}
          onScroll={onThreadScroll}
          className="scroll-slim min-h-0 flex-1 overflow-y-auto px-4"
        >
          <div className="mx-auto w-full max-w-4xl">
            {workspace.loadError ? (
              <div className="pt-4">
                <ErrorState message={workspace.loadError} onRetry={workspace.reload} />
              </div>
            ) : null}

            {workspace.steps.length > 0 ? <StepsTimeline steps={workspace.steps} /> : null}

            <MessageThread
              items={workspace.items}
              sessionId={sessionId}
              loading={workspace.loading}
              emptyState={
                workspace.expired ? (
                  <EmptyState
                    className="mt-10"
                    icon={<IconTerminal size={20} />}
                    title="Phiên đã kết thúc"
                    description={UI.expiredSession}
                    action={
                      <Button onClick={() => void startNewSession()}>
                        <IconPlus size={15} />
                        Tạo phiên mới
                      </Button>
                    }
                  />
                ) : (
                  <EmptyState
                    className="mt-10"
                    icon={<IconTerminal size={20} />}
                    title="Bắt đầu cuộc trò chuyện"
                    description="Mô tả việc cần làm: agent tạo tài liệu Word/PDF/Excel/PowerPoint, viết và chạy mã trong môi trường tạm thời, rồi trả file kết quả."
                  />
                )
              }
            />

            {workspace.running && workspace.items.length === 0 ? (
              <div className="py-4">
                <SkeletonCard lines={2} />
              </div>
            ) : null}
          </div>
        </div>

        {workspace.expired ? (
          <div className="border-t border-line bg-panel px-4 py-4">
            <div className="mx-auto flex max-w-3xl flex-col items-center gap-3 rounded-2xl border border-danger/30 bg-danger/5 px-4 py-4 text-center">
              <p role="alert" className="text-sm font-medium text-ink">
                {UI.expiredSession}
              </p>
              <Button onClick={() => void startNewSession()}>
                <IconPlus size={15} />
                Tạo phiên mới
              </Button>
            </div>
          </div>
        ) : (
          <Composer
            running={workspace.running}
            disabled={workspace.loading || Boolean(workspace.loadError)}
            disabledReason={
              workspace.loading
                ? "Đang tải phiên làm việc…"
                : workspace.running
                  ? "Agent đang chạy. Hãy chờ kết quả hoặc bấm Stop để dừng."
                  : undefined
            }
            onSend={(content) => workspace.send(content)}
            onStop={workspace.stop}
          />
        )}
      </main>

      {!isTabletDown ? (
        <aside
          aria-label="Bảng điều khiển phiên"
          className="scroll-slim hidden w-[21rem] shrink-0 overflow-y-auto border-l border-line bg-canvas xl:block"
        >
          {rightPanel}
        </aside>
      ) : (
        <Drawer open={panelOpen} onClose={() => setPanelOpen(false)} title="Môi trường & tài nguyên">
          {rightPanel}
        </Drawer>
      )}

      <Drawer open={sidebarOpen} onClose={() => setSidebarOpen(false)} title="Phiên làm việc" side="left">
        {sidebar}
      </Drawer>

      {toast ? (
        <p
          role="alert"
          className="fixed bottom-6 left-1/2 z-50 -translate-x-1/2 rounded-2xl border border-danger/40 bg-panel px-4 py-2.5 text-sm text-danger shadow-pop"
        >
          {toast}
        </p>
      ) : null}
    </div>
  );
}
