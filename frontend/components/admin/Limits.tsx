"use client";

import { useCallback, useEffect, useState } from "react";

import { IconCheck, IconRefresh } from "@/components/Icons";
import { SectionTitle } from "@/components/admin/Primitives";
import { Button } from "@/components/ui/Button";
import { ErrorState } from "@/components/ui/EmptyState";
import { Field, Input } from "@/components/ui/Input";
import { SkeletonCard } from "@/components/ui/Skeleton";
import { getAdminLimits, putAdminLimits, type Limits } from "@/lib/api";
import { describeError, limitLabel } from "@/lib/format";

/** The nine tunables the contract defines for PUT /api/admin/limits. */
const FIELDS: Array<{ key: keyof Limits; hint: string; min: number }> = [
  { key: "memory_mb", hint: "Bộ nhớ tối đa mỗi sandbox (MB, tối thiểu 1024)", min: 1024 },
  { key: "cpu", hint: "Số nhân CPU cho phép", min: 1 },
  { key: "pids", hint: "Số tiến trình tối đa", min: 16 },
  { key: "workspace_mb", hint: "Dung lượng không gian làm việc (MB)", min: 64 },
  { key: "command_timeout_s", hint: "Thời gian tối đa một lệnh (giây)", min: 1 },
  { key: "max_agent_steps", hint: "Số bước tool tối đa mỗi lượt", min: 1 },
  { key: "max_concurrent_sandboxes", hint: "Số sandbox chạy đồng thời", min: 1 },
  { key: "max_upload_mb", hint: "Kích thước file tải lên tối đa (MB)", min: 1 },
  { key: "session_ttl_hours", hint: "Tuổi thọ phiên (giờ)", min: 1 },
];

type Draft = Record<string, string>;

export function LimitsTab() {
  const [draft, setDraft] = useState<Draft | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedAt, setSavedAt] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const limits = await getAdminLimits();
      const next: Draft = {};
      for (const field of FIELDS) {
        const value = limits[field.key];
        next[field.key as string] = typeof value === "number" ? String(value) : "";
      }
      setDraft(next);
    } catch (err) {
      setError(describeError(err));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const invalid = draft
    ? FIELDS.filter((field) => {
        const raw = draft[field.key as string] ?? "";
        if (raw === "") return true;
        const parsed = Number(raw);
        return !Number.isFinite(parsed) || parsed < field.min;
      })
    : [];

  const save = async () => {
    if (!draft) return;
    setSaving(true);
    setError(null);
    try {
      const payload: Limits = {};
      for (const field of FIELDS) {
        payload[field.key] = Number(draft[field.key as string]);
      }
      const updated = await putAdminLimits(payload);
      const next: Draft = {};
      for (const field of FIELDS) {
        const value = updated[field.key];
        next[field.key as string] =
          typeof value === "number" ? String(value) : (draft[field.key as string] ?? "");
      }
      setDraft(next);
      setSavedAt(new Date().toLocaleTimeString("vi-VN", { hour12: false }));
    } catch (err) {
      setError(describeError(err));
    } finally {
      setSaving(false);
    }
  };

  if (!draft && !error) return <SkeletonCard lines={6} />;

  return (
    <section aria-label="Giới hạn hệ thống" className="space-y-3">
      <SectionTitle
        action={
          <Button variant="ghost" size="sm" onClick={() => void load()} aria-label="Tải lại giới hạn">
            <IconRefresh size={14} />
            Tải lại
          </Button>
        }
      >
        Giới hạn mặc định
      </SectionTitle>

      {error ? <ErrorState message={error} onRetry={() => void load()} /> : null}

      <div className="card space-y-4 p-5">
        <p className="text-xs text-muted">
          Áp dụng cho mọi phiên mới. Giá trị chỉ giới hạn tài nguyên bên trong môi trường tạm thời —
          không có quyền truy cập máy chủ.
        </p>

        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {FIELDS.map((field) => {
            const key = field.key as string;
            const raw = draft?.[key] ?? "";
            const bad = invalid.some((item) => item.key === field.key);
            return (
              <Field key={key} label={limitLabel(key)} hint={field.hint} htmlFor={`limit-${key}`}>
                <Input
                  id={`limit-${key}`}
                  type="number"
                  min={field.min}
                  value={raw}
                  aria-invalid={bad}
                  onChange={(event) => {
                    setDraft((previous) => (previous ? { ...previous, [key]: event.target.value } : previous));
                    setSavedAt(null);
                  }}
                />
              </Field>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <Button loading={saving} disabled={invalid.length > 0} onClick={() => void save()}>
            <IconCheck size={15} />
            Lưu giới hạn
          </Button>
          {invalid.length > 0 ? (
            <span role="status" className="text-xs text-warning">
              Vui lòng điền số hợp lệ cho {invalid.length} trường.
            </span>
          ) : null}
          {savedAt ? (
            <span role="status" className="text-xs text-success">
              Đã lưu lúc {savedAt}.
            </span>
          ) : null}
        </div>
      </div>
    </section>
  );
}
