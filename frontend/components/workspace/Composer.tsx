"use client";

import { useEffect, useRef, useState } from "react";

import { IconSend, IconStop } from "@/components/Icons";
import { Button } from "@/components/ui/Button";
import type { ChatModel } from "@/lib/api";
import { cn } from "@/lib/utils";

export const MAX_MESSAGE_LENGTH = 32000;

export function Composer({
  running,
  disabled,
  disabledReason,
  models,
  modelId,
  onModelChange,
  onSend,
  onStop,
}: {
  running: boolean;
  disabled: boolean;
  disabledReason?: string;
  /** Model catalogue; the picker renders only when it is non-empty. */
  models?: ChatModel[];
  modelId?: string;
  onModelChange?: (id: string) => void;
  onSend: (content: string) => void;
  onStop: () => void;
}) {
  const [value, setValue] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const tooLong = value.length > MAX_MESSAGE_LENGTH;

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 240)}px`;
  }, [value]);

  const submit = () => {
    const content = value.trim();
    if (disabled || running || content.length === 0 || tooLong) return;
    onSend(content);
    setValue("");
    const el = textareaRef.current;
    if (el) el.style.height = "auto";
  };

  return (
    <div className={cn("border-t border-line bg-panel/80 px-4 py-3 backdrop-blur", disabled && "bg-elevated")}>
      {disabledReason ? (
        <p
          role="status"
          className="mb-2 rounded-xl border border-line bg-elevated px-3 py-2 text-xs text-muted"
        >
          {disabledReason}
        </p>
      ) : null}

      <div
        className={cn(
          "flex items-end gap-2 rounded-2xl border bg-panel p-2 shadow-card transition-colors",
          disabled ? "border-line opacity-70" : "border-line focus-within:border-accent/60",
        )}
      >
        <label htmlFor="composer-input" className="sr-only">
          Tin nhắn gửi agent
        </label>
        <textarea
          id="composer-input"
          ref={textareaRef}
          rows={1}
          value={value}
          disabled={disabled}
          aria-invalid={tooLong}
          aria-describedby="composer-help"
          placeholder={disabled ? "Phiên đã kết thúc" : "Nhập yêu cầu cho agent…"}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              submit();
            }
          }}
          className="scroll-slim max-h-60 min-h-[2.5rem] flex-1 resize-none bg-transparent px-2 py-1.5 text-sm text-ink outline-none placeholder:text-faint disabled:cursor-not-allowed"
        />

        <div className="flex shrink-0 items-center gap-2">
          {running ? (
            <Button variant="danger" size="sm" onClick={onStop} aria-label="Dừng agent">
              <IconStop size={13} />
              Stop
            </Button>
          ) : null}
          <Button
            size="sm"
            onClick={submit}
            disabled={disabled || running || value.trim().length === 0 || tooLong}
            aria-label="Gửi tin nhắn"
          >
            <IconSend size={14} />
            Gửi
          </Button>
        </div>
      </div>

      <div id="composer-help" className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1.5 px-1">
        {models && models.length > 0 ? (
          <label className="flex w-full items-center gap-1.5 sm:w-auto">
            <span className="shrink-0 text-[0.7rem] text-faint">Mô hình</span>
            <select
              value={modelId ?? ""}
              onChange={(event) => onModelChange?.(event.target.value)}
              disabled={disabled}
              aria-label="Chọn mô hình AI cho tin nhắn"
              className="min-w-0 flex-1 rounded-xl border border-line bg-elevated px-2.5 py-1 text-xs text-muted outline-none focus:border-accent/60 disabled:cursor-not-allowed disabled:opacity-60 sm:flex-none"
            >
              <option value="">Mặc định của hệ thống</option>
              {models.map((model) => (
                <option key={model.id} value={model.id} title={model.note ? model.note : undefined}>
                  {model.tier_label ? `${model.name} · ${model.tier_label}` : model.name}
                </option>
              ))}
            </select>
          </label>
        ) : null}
        <p className="text-[0.7rem] text-faint">
          Enter để gửi · Shift+Enter để xuống dòng
          {running ? " · Agent đang chạy, vui lòng chờ kết quả" : ""}
        </p>
        <p
          className={cn(
            "ml-auto font-mono text-[0.7rem]",
            tooLong ? "text-danger" : value.length > MAX_MESSAGE_LENGTH * 0.9 ? "text-warning" : "text-faint",
          )}
        >
          {value.length}/{MAX_MESSAGE_LENGTH}
        </p>
      </div>
    </div>
  );
}
