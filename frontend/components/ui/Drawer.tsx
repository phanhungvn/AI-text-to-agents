"use client";

import { useEffect, useRef, type ReactNode } from "react";

import { IconClose } from "@/components/Icons";
import { cn } from "@/lib/utils";

/**
 * Off-canvas panel used for the right-hand sandbox panel (<1280px) and the
 * session sidebar (<768px).
 */
export function Drawer({
  open,
  onClose,
  title,
  side = "right",
  width = "w-[min(22rem,90vw)]",
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  side?: "left" | "right";
  width?: string;
  children: ReactNode;
}) {
  const panelRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKeyDown);
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    panelRef.current?.focus();
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = previousOverflow;
    };
  }, [onClose, open]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-40" role="dialog" aria-modal="true" aria-label={title}>
      <button
        type="button"
        aria-label="Đóng bảng"
        onClick={onClose}
        className="absolute inset-0 h-full w-full cursor-default bg-black/40 backdrop-blur-[2px]"
      />
      <div
        ref={panelRef}
        tabIndex={-1}
        className={cn(
          "absolute inset-y-0 flex flex-col bg-panel shadow-pop outline-none animate-fade-in",
          side === "right" ? "right-0 border-l" : "left-0 border-r",
          "border-line",
          width,
        )}
      >
        <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-3">
          <h2 className="text-sm font-semibold">{title}</h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="Đóng"
            className="rounded-lg p-1.5 text-muted hover:bg-elevated hover:text-ink"
          >
            <IconClose size={18} />
          </button>
        </div>
        <div className="scroll-slim flex-1 overflow-y-auto">{children}</div>
      </div>
    </div>
  );
}
