"use client";

import { useState } from "react";

import { IconPlus, IconTag } from "@/components/Icons";
import {
  DeleteButton,
  FormDrawer,
  InlineMessage,
  NumberField,
  ReloadButton,
  SectionTitle,
  SelectField,
  SwitchField,
  TextField,
  TextareaField,
  ToolbarButton,
  useAsync,
} from "@/components/admin/Primitives";
import { Badge } from "@/components/ui/Badge";
import { useToast } from "@/components/ui/Toast";
import { EmptyState, ErrorState } from "@/components/ui/EmptyState";
import { Skeleton } from "@/components/ui/Skeleton";
import {
  createPlan,
  deletePlan,
  listPlans,
  updatePlan,
  type LimitSchemaItem,
  type Limits,
  type Plan,
  type PlansResponse,
  type PlanPayload,
} from "@/lib/api";
import {
  describeError,
  formatLimitValue,
  formatNumber,
  formatVnd,
  limitLabel,
  truncate,
} from "@/lib/format";

interface Draft {
  code: string;
  name: string;
  description: string;
  period: string;
  price: number | "";
  is_active: boolean;
  /** Một ô cho mỗi giới hạn nền tảng; "" nghĩa là gói không đổi giới hạn đó. */
  limits: Record<string, number | "">;
}

function limitOf(limits: Limits | undefined, key: string): number | "" {
  const value = limits?.[key];
  return typeof value === "number" ? value : "";
}

function draftOf(plan: Plan | null, schema: LimitSchemaItem[], fallbackPeriod: string): Draft {
  const limits: Record<string, number | ""> = {};
  for (const item of schema) limits[item.key] = limitOf(plan?.limits, item.key);
  return {
    code: plan?.code ?? "",
    name: plan?.name ?? "",
    description: plan?.description ?? "",
    period: plan?.period ?? fallbackPeriod,
    price: plan ? plan.price : 0,
    is_active: plan ? plan.is_active : true,
    limits,
  };
}

/** Giới hạn để trống bị loại hẳn khỏi payload — nền tảng giữ trần của nó cho tới khi gói siết lại. */
function payloadOf(draft: Draft): PlanPayload {
  const limits: Limits = {};
  for (const [key, value] of Object.entries(draft.limits)) {
    if (value !== "") limits[key] = value;
  }
  return {
    code: draft.code.trim().toLowerCase(),
    name: draft.name.trim(),
    description: draft.description.trim(),
    period: draft.period,
    price: draft.price === "" ? 0 : Math.round(draft.price),
    is_active: draft.is_active,
    limits,
  };
}

function byPriceThenName(a: Plan, b: Plan): number {
  if (a.price !== b.price) return a.price - b.price;
  return a.name.localeCompare(b.name, "vi");
}

function upsert(current: PlansResponse, plan: Plan, id: string | null): PlansResponse {
  if (id) {
    return {
      ...current,
      plans: current.plans
        .map((item) => (item.id === id ? { ...item, ...plan, users: item.users ?? plan.users } : item))
        .sort(byPriceThenName),
    };
  }
  return {
    ...current,
    plans: [...current.plans, { ...plan, users: plan.users ?? 0 }].sort(byPriceThenName),
  };
}

export function PlansTab() {
  const { data, error, loading, reload, setData } = useAsync(listPlans);
  const toast = useToast();
  const [editor, setEditor] = useState<{ id: string | null; draft: Draft } | null>(null);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<{ id: string; message: string } | null>(null);

  const schema = data?.limit_schema ?? [];
  const periods = data?.periods ?? [];

  const openEditor = (plan: Plan | null) => {
    setFormError(null);
    setEditor({ id: plan?.id ?? null, draft: draftOf(plan, schema, periods[0]?.value ?? "month") });
  };

  const patch = (changes: Partial<Draft>) => {
    setEditor((previous) => (previous ? { ...previous, draft: { ...previous.draft, ...changes } } : previous));
  };

  const patchLimit = (key: string, value: number | "") => {
    setEditor((previous) =>
      previous ? { ...previous, draft: { ...previous.draft, limits: { ...previous.draft.limits, [key]: value } } } : previous,
    );
  };

  const save = async () => {
    if (!editor || !data) return;
    const code = editor.draft.code.trim().toLowerCase();
    if (code.length === 0 || editor.draft.name.trim().length === 0) {
      setFormError("Cần mã gói và tên gói trước khi lưu.");
      return;
    }
    setSaving(true);
    setFormError(null);
    try {
      const payload = payloadOf(editor.draft);
      const saved = editor.id ? await updatePlan(editor.id, payload) : await createPlan(payload);
      setData({ ...data, plans: upsert(data, saved, editor.id).plans });
      setEditor(null);
      toast.success(
        editor.id ? `Đã cập nhật gói ${saved.name}` : `Đã thêm gói ${saved.name}`,
        editor.id ? "Áp dụng cho các lần tính giá tiếp theo." : "Gán gói cho người dùng ở mục Người dùng.",
      );
    } catch (err) {
      setFormError(describeError(err));
    } finally {
      setSaving(false);
    }
  };

  const remove = async (plan: Plan) => {
    setDeletingId(plan.id);
    setDeleteError(null);
    try {
      await deletePlan(plan.id);
      if (data) setData({ ...data, plans: data.plans.filter((item) => item.id !== plan.id) });
      toast.info(`Đã xoá gói ${plan.name}`, "Người dùng từng gán gói này trở về giới hạn mặc định.");
    } catch (err) {
      setDeleteError({ id: plan.id, message: describeError(err) });
    } finally {
      setDeletingId(null);
    }
  };

  if (loading && !data) {
    return (
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {Array.from({ length: 6 }, (_, index) => (
          <Skeleton key={index} className="h-44 w-full" />
        ))}
      </div>
    );
  }
  if (!data) return <ErrorState message={error ?? "Không tải được danh sách gói."} onRetry={() => void reload()} />;

  return (
    <section aria-label="Gói sử dụng" className="space-y-3">
      <SectionTitle
        hint="Mỗi gói là một tập giới hạn kèm giá bán. Gói chỉ siết trần của nền tảng, không vượt qua trần đó."
        action={
          <div className="flex flex-wrap gap-2">
            <ReloadButton onClick={() => void reload()} busy={loading} />
            <ToolbarButton tone="accent" onClick={() => openEditor(null)}>
              <IconPlus size={13} />
              Thêm gói
            </ToolbarButton>
          </div>
        }
      >
        Danh mục gói ({data.plans.length})
      </SectionTitle>

      {data.plans.length === 0 ? (
        <EmptyState
          icon={<IconTag size={18} />}
          title="Chưa có gói nào"
          description="Tạo gói đầu tiên để gán giới hạn và giá cho người dùng."
          action={
            <ToolbarButton tone="accent" onClick={() => openEditor(null)}>
              <IconPlus size={13} />
              Thêm gói
            </ToolbarButton>
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {data.plans.map((plan) => {
            const limitRows = Object.entries(plan.limits).filter(
              (entry): entry is [string, number] => typeof entry[1] === "number",
            );
            const users = plan.users ?? 0;
            return (
              <article key={plan.id} className="card flex h-full flex-col gap-3 p-4">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <h3 className="min-w-0 flex-1 truncate text-sm font-semibold text-ink">{plan.name}</h3>
                  <div className="flex shrink-0 flex-wrap gap-1.5">
                    <Badge tone="neutral" className="font-mono" title="Mã gói dùng để tra cứu">
                      {plan.code}
                    </Badge>
                    <Badge tone="info">{plan.period_label}</Badge>
                    {plan.is_active ? null : <Badge tone="danger">Đã tắt</Badge>}
                  </div>
                </div>

                <p
                  className={
                    plan.price > 0
                      ? "font-mono text-2xl font-semibold tabular-nums text-accent"
                      : "font-mono text-2xl font-semibold tabular-nums text-ink"
                  }
                >
                  {plan.price > 0 ? formatVnd(plan.price) : "Miễn phí"}
                </p>

                {plan.description ? (
                  <p className="line-clamp-2 text-xs leading-5 text-muted">{truncate(plan.description, 180)}</p>
                ) : (
                  <p className="text-xs text-faint">Chưa có mô tả.</p>
                )}

                {limitRows.length > 0 ? (
                  <dl className="space-y-1 rounded-xl border border-line bg-elevated px-3 py-2">
                    {limitRows.map(([key, value]) => (
                      <div key={key} className="flex items-baseline justify-between gap-2 text-xs">
                        <dt className="min-w-0 truncate text-faint">{limitLabel(key)}</dt>
                        <dd className="shrink-0 font-mono tabular-nums text-ink">{formatLimitValue(key, value)}</dd>
                      </div>
                    ))}
                  </dl>
                ) : (
                  <p className="rounded-xl border border-dashed border-line px-3 py-2 text-xs text-faint">
                    Gói không kèm giới hạn riêng — người dùng theo giới hạn chung của nền tảng.
                  </p>
                )}

                <p className="mt-auto text-xs text-faint">
                  {users > 0 ? `${formatNumber(users)} người dùng đang dùng gói này` : "Chưa có người dùng nào dùng gói này"}
                </p>

                {deleteError?.id === plan.id ? <InlineMessage kind="error">{deleteError.message}</InlineMessage> : null}

                <div className="flex flex-wrap gap-2 border-t border-line pt-3">
                  <ToolbarButton onClick={() => openEditor(plan)}>Sửa</ToolbarButton>
                  <DeleteButton onConfirm={() => void remove(plan)} busy={deletingId === plan.id} />
                </div>
              </article>
            );
          })}
        </div>
      )}

      <FormDrawer
        open={editor !== null}
        title={editor?.id ? "Sửa gói sử dụng" : "Thêm gói sử dụng"}
        onClose={() => {
          setEditor(null);
          setFormError(null);
        }}
        onSave={() => void save()}
        saving={saving}
        footer={formError ? <InlineMessage kind="error">{formError}</InlineMessage> : null}
      >
        {editor ? (
          <>
            <TextField
              label="Mã gói"
              value={editor.draft.code}
              onChange={(value) => patch({ code: value })}
              placeholder="ca-nhan"
              maxLength={48}
              required
              hint="Chữ thường, không dấu, dùng để tra cứu gói"
            />
            <TextField
              label="Tên hiển thị"
              value={editor.draft.name}
              onChange={(value) => patch({ name: value })}
              placeholder="Cá nhân"
              maxLength={120}
              required
            />
            <TextareaField
              label="Mô tả"
              value={editor.draft.description}
              onChange={(value) => patch({ description: value })}
              maxLength={1000}
              rows={3}
              placeholder="Vài dòng giới thiệu gói cho khách."
              hint="Hiển thị dưới giá gói trong danh mục."
            />
            <SelectField
              label="Kỳ hạn"
              value={editor.draft.period}
              onChange={(value) => patch({ period: value })}
              options={periods.length > 0 ? periods : [{ value: editor.draft.period, label: editor.draft.period }]}
              hint="Giá bán là giá cho một kỳ hạn này."
            />
            <NumberField
              label="Giá bán"
              value={editor.draft.price}
              onChange={(value) => patch({ price: value })}
              min={0}
              max={1_000_000_000}
              step={1000}
              unit="₫"
              hint="0 đồng = gói miễn phí."
            />
            <SwitchField
              label="Cho phép gán gói này"
              checked={editor.draft.is_active}
              onChange={(checked) => patch({ is_active: checked })}
              hint="Tắt gói thì khách hàng mới không chọn được nữa; người đang dùng vẫn giữ nguyên."
            />

            <div className="space-y-3 border-t border-line pt-3.5">
              <div className="space-y-1">
                <h3 className="panel-title">Giới hạn kèm theo gói</h3>
                <p className="text-xs text-muted">
                  Gói chỉ siết trần của nền tảng, không bao giờ vượt quá trần. Điền ô nào thì gói đặt giới hạn đó;
                  để trống ô nào thì gói giữ nguyên giới hạn chung. Giá trị ngoài khoảng cho phép sẽ bị máy chủ từ
                  chối và báo rõ lý do.
                </p>
              </div>
              <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
                {schema.map((item) => (
                  <NumberField
                    key={item.key}
                    label={limitLabel(item.key)}
                    value={editor.draft.limits[item.key] ?? ""}
                    onChange={(value) => patchLimit(item.key, value)}
                    min={item.min}
                    max={item.max}
                    step={Number.isInteger(item.min) && Number.isInteger(item.max) ? 1 : 0.1}
                    unit={item.unit ? item.unit : undefined}
                  />
                ))}
              </div>
            </div>
          </>
        ) : null}
      </FormDrawer>
    </section>
  );
}
