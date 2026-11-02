"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { IconAlert, IconCheck, IconClose, IconSpark } from "@/components/Icons";
import { cn } from "@/lib/utils";

export type ToastTone = "success" | "info" | "error";

interface ToastItem {
  id: number;
  tone: ToastTone;
  title: string;
  detail?: string;
  ttl: number;
}

export interface ToastApi {
  success: (title: string, detail?: string) => void;
  info: (title: string, detail?: string) => void;
  error: (title: string, detail?: string) => void;
}

const EMPTY: ToastApi = { success: () => {}, info: () => {}, error: () => {} };
const ToastContext = createContext<ToastApi>(EMPTY);

/** How long a card stays up. An error needs the time to be read; a success does not. */
const TTL: Record<ToastTone, number> = { success: 4200, info: 4200, error: 6500 };
const MAX_VISIBLE = 3;

let nextId = 1;

export function useToast(): ToastApi {
  return useContext(ToastContext);
}

const TONE_STYLES: Record<ToastTone, { chip: string; bar: string; icon: ReactNode }> = {
  success: {
    chip: "border-success/30 bg-success/10 text-success",
    bar: "bg-success/40",
    icon: <IconCheck size={14} />,
  },
  info: {
    chip: "border-accent/30 bg-accent-soft text-accent-ink",
    bar: "bg-accent/40",
    icon: <IconSpark size={14} />,
  },
  error: {
    chip: "border-danger/30 bg-danger/10 text-danger",
    bar: "bg-danger/40",
    icon: <IconAlert size={14} />,
  },
};

function ToastCard({ item, onClose }: { item: ToastItem; onClose: () => void }) {
  const tone = TONE_STYLES[item.tone];
  return (
    <div
      role={item.tone === "error" ? "alert" : "status"}
      className={cn(
        "pointer-events-auto relative w-full overflow-hidden rounded-2xl border border-line bg-panel shadow-pop animate-toast-in",
      )}
    >
      <div className="flex items-start gap-3 px-3.5 py-3">
        <span className={cn("mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-xl border", tone.chip)}>
          {tone.icon}
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium leading-5 text-ink">{item.title}</p>
          {item.detail ? <p className="mt-0.5 break-words text-xs leading-4 text-muted">{item.detail}</p> : null}
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Đóng thông báo"
          className="-mr-1 -mt-1 rounded-lg p-1.5 text-faint transition-colors hover:bg-elevated hover:text-ink"
        >
          <IconClose size={14} />
        </button>
      </div>
      <span
        aria-hidden="true"
        className={cn("absolute inset-x-0 bottom-0 h-[2px] origin-left animate-toast-life", tone.bar)}
        style={{ animationDuration: `${item.ttl}ms` }}
      />
    </div>
  );
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const timers = useRef(new Map<number, number>());

  const dismiss = useCallback((id: number) => {
    const timer = timers.current.get(id);
    if (timer !== undefined) {
      window.clearTimeout(timer);
      timers.current.delete(id);
    }
    setItems((previous) => previous.filter((item) => item.id !== id));
  }, []);

  const push = useCallback(
    (tone: ToastTone, title: string, detail?: string) => {
      const trimmed = title.trim();
      if (!trimmed) return;
      const item: ToastItem = { id: nextId++, tone, title: trimmed, detail, ttl: TTL[tone] };
      setItems((previous) => [...previous.slice(-(MAX_VISIBLE - 1)), item]);
      timers.current.set(
        item.id,
        window.setTimeout(() => dismiss(item.id), item.ttl),
      );
    },
    [dismiss],
  );

  useEffect(() => {
    const pending = timers.current;
    return () => {
      pending.forEach((timer) => window.clearTimeout(timer));
      pending.clear();
    };
  }, []);

  const api = useMemo<ToastApi>(
    () => ({
      success: (title, detail) => push("success", title, detail),
      info: (title, detail) => push("info", title, detail),
      error: (title, detail) => push("error", title, detail),
    }),
    [push],
  );

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div className="pointer-events-none fixed inset-x-0 bottom-0 z-50 flex flex-col items-center gap-2 px-3 pb-4 sm:items-end sm:px-5 sm:pb-5">
        <div className="flex w-full max-w-sm flex-col gap-2">
          {items.map((item) => (
            <ToastCard key={item.id} item={item} onClose={() => dismiss(item.id)} />
          ))}
        </div>
      </div>
    </ToastContext.Provider>
  );
}
