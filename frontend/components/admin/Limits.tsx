"use client";

import { useEffect, useState } from "react";

import { IconCheck } from "@/components/Icons";
import { InlineMessage, NumberField, Panel, ReloadButton, useAsync } from "@/components/admin/Primitives";
import { SkeletonCard } from "@/components/ui/Skeleton";
import {
  getAdminLimits,
  putAdminLimits,
  type LimitSchemaItem,
  type Limits,
  type LimitsResponse,
} from "@/lib/api";
import { describeError, formatLimitValue } from "@/lib/format";

function num(value: unknown): number | undefined {
  return typeof value === "number" && Number.isFinite(value) ? value : undefined;
}

function draftFromPlatform(data: LimitsResponse): Record<string, number | ""> {
  const next: Record<string, number | ""> = {};
  for (const item of data.schema) next[item.key] = num(data.platform[item.key]) ?? "";
  return next;
}

export function LimitsTab() {
  const state = useAsync(getAdminLimits);
  const resp = state.data;

  const [draft, setDraft] = useState<Record<string, number | "">>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);

  useEffect(() => {
    if (resp) setDraft(draftFromPlatform(resp));
  }, [resp]);

  if (!resp) {
    return (
      <div className="space-y-4">
        {state.error ? <InlineMessage kind="error">{state.error}</InlineMessage> : null}
        {state.loading ? <SkeletonCard lines={8} /> : null}
      </div>
    );
  }

  const sandboxItems = resp.schema.filter((item) => item.sandbox);
  const accountItems = resp.schema.filter((item) => !item.sandbox);

  const reload = () => {
    setError(null);
    setSavedMsg(null);
    void state.reload();
  };

  const save = async () => {
    const changed: Limits = {};
    for (const item of resp.schema) {
      const value = draft[item.key] ?? (num(resp.platform[item.key]) ?? "");
      const base = num(resp.platform[item.key]);
      if (typeof value === "number" && Number.isFinite(value) && value !== base) {
        changed[item.key] = value;
      }
    }
    if (Object.keys(changed).length === 0) {
      setError("Chưa có thay đổi nào để lưu.");
      return;
    }

    setSaving(true);
    setError(null);
    setSavedMsg(null);
    try {
      await putAdminLimits(changed);
      setSavedMsg("Đã lưu. Giới hạn có hiệu lực với sandbox tạo sau lần lưu này.");
      void state.reload();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setSaving(false);
    }
  };

  const renderField = (item: LimitSchemaItem) => {
    const value = draft[item.key] ?? (num(resp.platform[item.key]) ?? "");
    const base = num(resp.platform[item.key]);
    const effective = num(resp.limits[item.key]);
    const differs = base !== undefined && effective !== undefined && base !== effective;
    return (
      <div key={item.key} className="space-y-1">
        <NumberField
          label={item.label}
          value={value}
          onChange={(next) => {
            setDraft((prev) => ({ ...prev, [item.key]: next }));
            setSavedMsg(null);
          }}
          min={item.min}
          max={item.max}
          step={item.key === "cpu" ? 0.1 : 1}
          unit={item.unit}
        />
        {differs ? (
          <p className="text-[0.72rem] text-warning">
            Đang áp dụng cho phiên tiếp theo: {formatLimitValue(item.key, effective as number)}
          </p>
        ) : null}
      </div>
    );
  };

  return (
    <div className="space-y-4">
      <Panel title="Cách áp dụng giới hạn">
        <p className="text-xs leading-relaxed text-muted">
          Dòng nền tảng ở đây là mức trần cho môi trường chạy mã. Gói sử dụng hoặc giới hạn riêng của
          một người dùng chỉ có thể siết chặt một giới hạn, không nâng nó vượt quá mức này. Giá trị bạn
          sửa chỉ ảnh hưởng tới các sandbox được tạo sau lần lưu — phiên đang chạy giữ nguyên cấu hình
          lúc khởi tạo. Trang này chỉ chỉnh bản ghi cấu hình, không mở quyền truy cập máy chủ.
        </p>
      </Panel>

      {state.error ? <InlineMessage kind="error">{state.error}</InlineMessage> : null}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Panel title="Môi trường chạy mã" hint="Tài nguyên áp lên sandbox thực thi.">
          <div className="space-y-4">{sandboxItems.map(renderField)}</div>
        </Panel>
        <Panel title="Giới hạn tài khoản" hint="Ngưỡng áp lên từng tài khoản người dùng.">
          <div className="space-y-4">{accountItems.map(renderField)}</div>
        </Panel>
      </div>

      <div className="sticky bottom-3 z-10 space-y-2 rounded-2xl border border-line bg-panel/90 p-3 backdrop-blur">
        {error ? <InlineMessage kind="error">{error}</InlineMessage> : null}
        {!error && savedMsg ? <InlineMessage kind="success">{savedMsg}</InlineMessage> : null}
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void save()}
            disabled={saving}
            className="inline-flex h-10 items-center justify-center gap-2 rounded-xl bg-accent px-4 text-sm font-medium text-white transition-colors hover:bg-accent-ink/90 disabled:opacity-50"
          >
            {saving ? (
              <span aria-hidden="true" className="spinner" />
            ) : (
              <IconCheck size={15} />
            )}
            Lưu giới hạn
          </button>
          <ReloadButton onClick={reload} busy={state.loading} />
          <span className="ml-auto text-[0.72rem] text-faint">Chỉ lưu các giá trị bạn đã sửa.</span>
        </div>
      </div>
    </div>
  );
}
