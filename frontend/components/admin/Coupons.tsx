"use client";

import { useState, type ReactNode } from "react";

import { IconPlus, IconTicket } from "@/components/Icons";
import {
  DataTable,
  DeleteButton,
  FormDrawer,
  InlineMessage,
  NumberField,
  Panel,
  ReloadButton,
  SectionTitle,
  SelectField,
  SwitchField,
  TextField,
  TextareaField,
  ToolbarButton,
  useAsync,
  type Column,
} from "@/components/admin/Primitives";
import { Badge, type Tone } from "@/components/ui/Badge";
import { useToast } from "@/components/ui/Toast";
import { EmptyState, ErrorState } from "@/components/ui/EmptyState";
import { SkeletonCard, SkeletonList } from "@/components/ui/Skeleton";
import {
  createCoupon,
  deleteCoupon,
  listCoupons,
  quoteCoupon,
  updateCoupon,
  type Coupon,
  type CouponQuote,
  type CouponPayload,
} from "@/lib/api";
import { describeError, formatDateTime, formatNumber, formatVnd } from "@/lib/format";

const PERCENT = "percent";
const AMOUNT = "amount";
const DEFAULT_KINDS = [PERCENT, AMOUNT];

interface Draft {
  code: string;
  kind: string;
  value: number | "";
  plan_id: string;
  min_amount: number | "";
  max_uses: number | "";
  /** Chuỗi ISO nguyên văn từ máy chủ hoặc từ ô datetime-local; "" nghĩa là để trống. */
  starts_at: string;
  ends_at: string;
  is_active: boolean;
  note: string;
}

function kindLabel(kind: string): string {
  if (kind === PERCENT) return "Giảm theo %";
  if (kind === AMOUNT) return "Giảm theo số tiền";
  return kind;
}

/** datetime-local chỉ hiểu định dạng YYYY-MM-DDTHH:MM, nên cắt bỏ phần giây và múi giờ. */
function momentInput(iso: string): string {
  return iso ? iso.slice(0, 16) : "";
}

function draftOf(coupon: Coupon | null, fallbackKind: string): Draft {
  return {
    code: coupon?.code ?? "",
    kind: coupon?.kind ?? fallbackKind,
    value: coupon ? coupon.value : 0,
    plan_id: coupon?.plan_id ?? "",
    min_amount: coupon ? coupon.min_amount : 0,
    max_uses: coupon ? coupon.max_uses : 0,
    starts_at: coupon?.starts_at ?? "",
    ends_at: coupon?.ends_at ?? "",
    is_active: coupon ? coupon.is_active : true,
    note: coupon?.note ?? "",
  };
}

function payloadOf(draft: Draft): CouponPayload {
  return {
    code: draft.code.trim().toUpperCase(),
    kind: draft.kind,
    value: draft.value === "" ? 0 : Math.round(draft.value),
    // "" là cách xoá giới hạn: bản cập nhật bỏ qua khoá có giá trị null.
    plan_id: draft.plan_id,
    min_amount: draft.min_amount === "" ? 0 : Math.round(draft.min_amount),
    max_uses: draft.max_uses === "" ? 0 : Math.round(draft.max_uses),
    starts_at: draft.starts_at,
    ends_at: draft.ends_at,
    is_active: draft.is_active,
    note: draft.note.trim(),
  };
}

function isExpired(coupon: Coupon): boolean {
  if (!coupon.ends_at) return false;
  const end = new Date(coupon.ends_at).getTime();
  return Number.isFinite(end) && end <= Date.now();
}

function statusOf(coupon: Coupon): { tone: Tone; label: string } {
  if (!coupon.is_active) return { tone: "danger", label: "Đã tắt" };
  if (isExpired(coupon)) return { tone: "warning", label: "Hết hạn" };
  return { tone: "success", label: "Đang hiệu lực" };
}

function validityLine(coupon: Coupon): string {
  const start = coupon.starts_at ? formatDateTime(coupon.starts_at) : "";
  const end = coupon.ends_at ? formatDateTime(coupon.ends_at) : "";
  if (start && end) return `Từ ${start} đến ${end}`;
  if (start) return `Từ ${start}`;
  if (end) return `Đến ${end}`;
  return "Vĩnh viễn";
}

function valueLabel(coupon: Coupon): string {
  return coupon.kind === PERCENT ? `${formatNumber(coupon.value)}%` : formatVnd(coupon.value);
}

/** Ô chọn ngày giờ có nhãn, dùng riêng cho hai mốc hiệu lực của mã giảm giá. */
function MomentField({
  label,
  value,
  onChange,
  hint,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  hint?: ReactNode;
}) {
  return (
    <label className="block space-y-1">
      <span className="field-label">{label}</span>
      <input
        type="datetime-local"
        value={momentInput(value)}
        onChange={(event) => onChange(event.target.value)}
        className="w-full rounded-xl border border-line bg-panel px-3.5 py-2.5 font-mono text-sm text-ink focus:border-accent/60"
      />
      {hint ? <span className="block text-xs text-muted">{hint}</span> : null}
    </label>
  );
}

export function CouponsTab() {
  const { data, error, loading, reload, setData } = useAsync(listCoupons);
  const toast = useToast();
  const [editor, setEditor] = useState<{ id: string | null; draft: Draft } | null>(null);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [deleteMessage, setDeleteMessage] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const [quotePlan, setQuotePlan] = useState("");
  const [quoteCode, setQuoteCode] = useState("");
  const [quote, setQuote] = useState<CouponQuote | null>(null);
  const [quoteError, setQuoteError] = useState<string | null>(null);
  const [quoting, setQuoting] = useState(false);

  const kinds = data && data.kinds.length > 0 ? data.kinds : DEFAULT_KINDS;
  const plans = data?.plans ?? [];
  const quotePlanCode = quotePlan !== "" ? quotePlan : plans[0]?.code ?? "";

  const openEditor = (coupon: Coupon | null) => {
    setFormError(null);
    setEditor({ id: coupon?.id ?? null, draft: draftOf(coupon, kinds[0] ?? PERCENT) });
  };

  const patch = (changes: Partial<Draft>) => {
    setEditor((previous) => (previous ? { ...previous, draft: { ...previous.draft, ...changes } } : previous));
  };

  const save = async () => {
    if (!editor || !data) return;
    const code = editor.draft.code.trim().toUpperCase();
    if (code.length < 3) {
      setFormError("Mã giảm giá cần tối thiểu 3 ký tự.");
      return;
    }
    setSaving(true);
    setFormError(null);
    try {
      const payload = payloadOf(editor.draft);
      if (editor.id) await updateCoupon(editor.id, payload);
      else await createCoupon(payload);
      setEditor(null);
      // The write endpoints answer with the bare coupon; only the list adds the plan
      // label, so the table has to come back from the list to stay truthful.
      await reload();
      toast.success(
        editor.id ? "Đã cập nhật mã giảm giá" : `Đã thêm mã ${payload.code}`,
        editor.id
          ? "Áp dụng cho các báo giá tiếp theo."
          : "Kiểm tra thử bằng ô Tính giá phía dưới trước khi gửi mã cho khách.",
      );
    } catch (err) {
      setFormError(describeError(err));
    } finally {
      setSaving(false);
    }
  };

  const remove = async (coupon: Coupon) => {
    setDeletingId(coupon.id);
    setDeleteMessage(null);
    try {
      await deleteCoupon(coupon.id);
      if (data) setData({ ...data, coupons: data.coupons.filter((item) => item.id !== coupon.id) });
      toast.info(`Đã xoá mã ${coupon.code}`);
    } catch (err) {
      setDeleteMessage(`Không xoá được mã ${coupon.code}: ${describeError(err)}`);
    } finally {
      setDeletingId(null);
    }
  };

  const runQuote = async () => {
    if (quotePlanCode === "") return;
    setQuoting(true);
    setQuoteError(null);
    setQuote(null);
    try {
      setQuote(await quoteCoupon(quotePlanCode, quoteCode.trim()));
    } catch (err) {
      setQuoteError(describeError(err));
    } finally {
      setQuoting(false);
    }
  };

  if (loading && !data) {
    return (
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_21rem] xl:items-start">
        <SkeletonList rows={5} />
        <SkeletonCard lines={4} />
      </div>
    );
  }
  if (!data) {
    return <ErrorState message={error ?? "Không tải được danh sách mã giảm giá."} onRetry={() => void reload()} />;
  }

  const columns: Array<Column<Coupon>> = [
    {
      key: "code",
      label: "Mã",
      render: (coupon) => <span className="break-all font-mono font-medium uppercase text-ink">{coupon.code}</span>,
    },
    {
      key: "kind",
      label: "Kiểu giảm",
      render: (coupon) => (
        <span className="font-mono tabular-nums text-ink" title={kindLabel(coupon.kind)}>
          {valueLabel(coupon)}
        </span>
      ),
    },
    {
      key: "plan",
      label: "Áp dụng cho",
      render: (coupon) =>
        coupon.plan_id && coupon.plan_code ? (
          <span className="font-mono text-ink">{coupon.plan_code}</span>
        ) : (
          <span className="text-muted">Mọi gói</span>
        ),
    },
    {
      key: "min",
      label: "Đơn tối thiểu",
      render: (coupon) => (
        <span className="font-mono tabular-nums text-muted">{coupon.min_amount > 0 ? formatVnd(coupon.min_amount) : "—"}</span>
      ),
    },
    {
      key: "uses",
      label: "Đã dùng",
      render: (coupon) =>
        coupon.max_uses === 0 ? (
          <span className="text-muted">không giới hạn</span>
        ) : (
          <span className={coupon.used_count >= coupon.max_uses ? "font-mono tabular-nums text-danger" : "font-mono tabular-nums text-ink"}>
            {formatNumber(coupon.used_count)} / {formatNumber(coupon.max_uses)}
          </span>
        ),
    },
    {
      key: "validity",
      label: "Hiệu lực",
      render: (coupon) => <span className="text-xs leading-4 text-muted">{validityLine(coupon)}</span>,
    },
    {
      key: "status",
      label: "Trạng thái",
      render: (coupon) => {
        const status = statusOf(coupon);
        return (
          <Badge tone={status.tone} title={`Tạo lúc ${formatDateTime(coupon.created_at)}`}>
            {status.label}
          </Badge>
        );
      },
    },
    {
      key: "actions",
      label: "Thao tác",
      align: "end",
      render: (coupon) => (
        <div className="flex flex-wrap items-center justify-end gap-2">
          <ToolbarButton onClick={() => openEditor(coupon)}>Sửa</ToolbarButton>
          <DeleteButton onConfirm={() => void remove(coupon)} busy={deletingId === coupon.id} />
        </div>
      ),
    },
  ];

  const table =
    data.coupons.length === 0 ? (
      <EmptyState
        icon={<IconTicket size={18} />}
        title="Chưa có mã giảm giá"
        description="Tạo mã đầu tiên, rồi dùng khung Thử giá bên cạnh để kiểm tra trước khi báo cho khách."
        action={
          <ToolbarButton tone="accent" onClick={() => openEditor(null)}>
            <IconPlus size={13} />
            Thêm mã
          </ToolbarButton>
        }
      />
    ) : (
      <DataTable
        columns={columns}
        rows={data.coupons}
        getKey={(coupon) => coupon.id}
        template="minmax(7rem,1fr) minmax(5rem,0.8fr) minmax(6rem,0.9fr) minmax(6rem,0.9fr) minmax(6rem,0.9fr) minmax(10rem,1.6fr) minmax(7rem,1fr) minmax(11rem,1.3fr)"
        breakpoint="xl"
      />
    );

  return (
    <section aria-label="Mã giảm giá" className="space-y-3">
      <SectionTitle
        hint="Một mã chỉ giảm cho một gói hoặc cho mọi gói; luôn kiểm tra giá trước khi gửi cho khách."
        action={
          <div className="flex flex-wrap gap-2">
            <ReloadButton onClick={() => void reload()} busy={loading} />
            <ToolbarButton tone="accent" onClick={() => openEditor(null)}>
              <IconPlus size={13} />
              Thêm mã
            </ToolbarButton>
          </div>
        }
      >
        Danh mục mã giảm giá ({data.coupons.length})
      </SectionTitle>

      {deleteMessage ? <InlineMessage kind="error">{deleteMessage}</InlineMessage> : null}

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_21rem] xl:items-start">
        <div className="min-w-0 space-y-3">{table}</div>

        <div className="space-y-3">
          <Panel title="Thử giá" hint="Tính đúng số tiền khách phải trả trước khi bạn báo giá.">
            <div className="space-y-3">
              <SelectField
                label="Gói cần báo giá"
                value={quotePlanCode}
                onChange={setQuotePlan}
                options={
                  plans.length > 0
                    ? plans.map((plan) => ({ value: plan.code, label: `${plan.name} (${plan.code})` }))
                    : [{ value: "", label: "Chưa có gói nào" }]
                }
              />
              <TextField
                label="Mã giảm giá"
                value={quoteCode}
                onChange={(value) => setQuoteCode(value.toUpperCase())}
                placeholder="VD: SALE2026"
                maxLength={64}
                hint="Để trống nếu chỉ muốn xem giá gốc của gói."
              />
              <ToolbarButton tone="accent" onClick={() => void runQuote()} disabled={quoting || quotePlanCode === ""}>
                {quoting ? <span aria-hidden="true" className="spinner" /> : null}
                Xem giá
              </ToolbarButton>

              {quoteError ? <InlineMessage kind="error">{quoteError}</InlineMessage> : null}

              {quote ? (
                <div className="space-y-2 rounded-xl border border-line bg-elevated p-3">
                  <div className="flex items-baseline justify-between gap-2 text-xs">
                    <span className="min-w-0 truncate text-faint">Giá gói {quote.plan.name}</span>
                    <span className="shrink-0 font-mono tabular-nums text-ink">{formatVnd(quote.plan.price)}</span>
                  </div>
                  <div className="flex items-baseline justify-between gap-2 text-xs">
                    <span className="min-w-0 truncate text-faint">
                      Giảm giá{quote.coupon ? ` (${quote.coupon.code})` : ""}
                    </span>
                    <span className="shrink-0 font-mono tabular-nums text-success">
                      − {formatNumber(quote.discount)} ₫
                    </span>
                  </div>
                  <div className="flex flex-wrap items-baseline justify-between gap-2 border-t border-line pt-2">
                    <span className="panel-title">Khách hàng trả</span>
                    <span className="font-mono text-xl font-semibold tabular-nums text-accent">
                      {formatVnd(quote.final_price)}
                    </span>
                  </div>
                  {quote.reason ? <InlineMessage kind="info">{quote.reason}</InlineMessage> : null}
                </div>
              ) : null}
            </div>
          </Panel>
        </div>
      </div>

      <FormDrawer
        open={editor !== null}
        title={editor?.id ? "Sửa mã giảm giá" : "Thêm mã giảm giá"}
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
              label="Mã giảm giá"
              value={editor.draft.code}
              onChange={(value) => patch({ code: value.toUpperCase() })}
              placeholder="SALE2026"
              maxLength={64}
              required
              hint="Chữ in hoa, 3 tới 64 ký tự, dùng để tra cứu khi thanh toán."
            />
            <SelectField
              label="Kiểu giảm"
              value={editor.draft.kind}
              onChange={(value) => patch({ kind: value })}
              options={kinds.map((kind) => ({ value: kind, label: kindLabel(kind) }))}
            />
            <NumberField
              label="Giá trị giảm"
              value={editor.draft.value}
              onChange={(value) => patch({ value })}
              min={0}
              max={editor.draft.kind === PERCENT ? 100 : 1_000_000_000}
              step={editor.draft.kind === PERCENT ? 1 : 1000}
              unit={editor.draft.kind === PERCENT ? "%" : "₫"}
              hint={
                editor.draft.kind === PERCENT
                  ? "Tối đa 100% giá gói."
                  : "Số tiền giảm tuyệt đối, không vượt quá giá gói."
              }
            />
            <SelectField
              label="Gói áp dụng"
              value={editor.draft.plan_id}
              onChange={(value) => patch({ plan_id: value })}
              options={[
                { value: "", label: "Áp dụng cho mọi gói" },
                ...plans.map((plan) => ({ value: plan.id, label: `${plan.name} (${plan.code})` })),
              ]}
            />
            <NumberField
              label="Đơn tối thiểu"
              value={editor.draft.min_amount}
              onChange={(value) => patch({ min_amount: value })}
              min={0}
              max={1_000_000_000}
              step={1000}
              unit="₫"
              hint="0 = không yêu cầu mức tối thiểu."
            />
            <NumberField
              label="Số lượt sử dụng tối đa"
              value={editor.draft.max_uses}
              onChange={(value) => patch({ max_uses: value })}
              min={0}
              step={1}
              hint="0 = không giới hạn lượt dùng."
            />
            <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
              <MomentField
                label="Bắt đầu có hiệu lực"
                value={editor.draft.starts_at}
                onChange={(value) => patch({ starts_at: value })}
                hint="Để trống = dùng được ngay."
              />
              <MomentField
                label="Kết thúc hiệu lực"
                value={editor.draft.ends_at}
                onChange={(value) => patch({ ends_at: value })}
                hint="Để trống = dùng vô thời hạn."
              />
            </div>
            <SwitchField
              label="Cho phép dùng mã này"
              checked={editor.draft.is_active}
              onChange={(checked) => patch({ is_active: checked })}
              hint="Tắt mã thì khách nhập vào sẽ nhận thông báo mã đã tắt."
            />
            <TextareaField
              label="Ghi chú nội bộ"
              value={editor.draft.note}
              onChange={(value) => patch({ note: value })}
              maxLength={400}
              rows={3}
              placeholder="VD: chiến dịch tháng này, gửi cho nhóm khách nào."
              hint="Chỉ quản trị viên nhìn thấy."
            />
          </>
        ) : null}
      </FormDrawer>
    </section>
  );
}
