"use client";

import { useState } from "react";

import { IconLayers, IconPlus } from "@/components/Icons";
import {
  DataTable,
  DeleteButton,
  FormDrawer,
  InlineMessage,
  NumberField,
  Panel,
  ReloadButton,
  SelectField,
  SwitchField,
  TextField,
  TextareaField,
  ToolbarButton,
  useAsync,
  type Column,
  type Option,
} from "@/components/admin/Primitives";
import { Badge } from "@/components/ui/Badge";
import { EmptyState } from "@/components/ui/EmptyState";
import { SkeletonList } from "@/components/ui/Skeleton";
import { useToast } from "@/components/ui/Toast";
import {
  createAdminModel,
  deleteAdminModel,
  listAdminModels,
  testAdminModel,
  updateAdminModel,
  type AdminModel,
  type AdminModelsResponse,
  type ModelPayload,
  type ModelTestResult,
} from "@/lib/api";
import { describeError, truncate } from "@/lib/format";

const TIER_TONE: Record<string, "success" | "accent" | "warning"> = {
  "tiet-kiem": "success",
  "can-bang": "accent",
  "manh-nhat": "warning",
};

const KEY_TITLE =
  "Khoá API chỉ được ghi một chiều vào máy chủ. API không bao giờ trả giá trị khoá về trình duyệt.";

type Draft = {
  name: string;
  model: string;
  base_url: string;
  tier: string;
  api_key: string;
  max_tokens: number | "";
  temperature: number | "";
  json_mode: boolean;
  is_default: boolean;
  is_active: boolean;
  note: string;
};

function draftOf(model: AdminModel | null, fallbackTier: string): Draft {
  return {
    name: model?.name ?? "",
    model: model?.model ?? "",
    base_url: model?.base_url ?? "",
    tier: model?.tier ?? fallbackTier,
    api_key: "",
    max_tokens: model?.max_tokens ?? 8000,
    temperature: model?.temperature ?? 0.1,
    json_mode: model ? model.json_mode : true,
    is_default: model?.is_default ?? false,
    is_active: model ? model.is_active : true,
    note: model?.note ?? "",
  };
}

/** Khoá để trống nghĩa là "giữ nguyên khoá đang lưu" — nên nó bị loại hẳn khỏi payload. */
function payloadOf(draft: Draft): ModelPayload {
  const payload: ModelPayload = {
    name: draft.name.trim(),
    model: draft.model.trim(),
    base_url: draft.base_url.trim(),
    tier: draft.tier,
    max_tokens: typeof draft.max_tokens === "number" ? Math.round(draft.max_tokens) : 8000,
    temperature: typeof draft.temperature === "number" ? draft.temperature : 0.1,
    json_mode: draft.json_mode,
    is_default: draft.is_default,
    is_active: draft.is_active,
    note: draft.note.trim(),
  };
  if (draft.api_key.trim()) payload.api_key = draft.api_key.trim();
  return payload;
}

function sortModels(models: AdminModel[]): AdminModel[] {
  return [...models].sort(
    (a, b) => Number(b.is_default) - Number(a.is_default) || a.name.localeCompare(b.name, "vi"),
  );
}

/** Một model mặc định duy nhất: máy chủ tự tắt các model khác khi lưu, nên ô cũng làm vậy. */
function mergeModel(current: AdminModelsResponse, saved: AdminModel, id: string | null): AdminModelsResponse {
  const list = id ? current.models.map((item) => (item.id === id ? saved : item)) : [...current.models, saved];
  const next = saved.is_default
    ? list.map((item) => (item.id === saved.id ? item : { ...item, is_default: false }))
    : list;
  return { ...current, models: sortModels(next) };
}

function resultLine(result: ModelTestResult): string {
  if (result.ok) {
    const reply = (result.reply ?? "").trim();
    return `Đáp hồi ${result.latency_ms ?? 0} ms — ${reply || "model trả về không có chữ."}`;
  }
  return result.message || "Không gọi được model này.";
}

function globalText(global: Record<string, unknown>, keys: string[]): string {
  for (const key of keys) {
    const value = global[key];
    if (typeof value === "string" && value.trim().length > 0) return value.trim();
  }
  return "";
}

export function ModelsTab() {
  const { data, error, loading, reload, setData } = useAsync(listAdminModels);
  const toast = useToast();

  const [editor, setEditor] = useState<{ id: string | null; draft: Draft } | null>(null);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<{ id: string; message: string } | null>(null);
  const [testingId, setTestingId] = useState<string | null>(null);
  const [results, setResults] = useState<Record<string, ModelTestResult>>({});

  const models = data?.models ?? [];
  const tiers = data?.tiers ?? [];
  const fallbackTier = tiers.some((tier) => tier.value === "can-bang")
    ? "can-bang"
    : (tiers[0]?.value ?? "can-bang");

  const openEditor = (model: AdminModel | null) => {
    setFormError(null);
    setEditor({ id: model?.id ?? null, draft: draftOf(model, fallbackTier) });
  };

  const closeEditor = () => {
    setEditor(null);
    setFormError(null);
  };

  const patch = (changes: Partial<Draft>) => {
    setEditor((previous) => (previous ? { ...previous, draft: { ...previous.draft, ...changes } } : previous));
    setFormError(null);
  };

  const save = async () => {
    if (!editor || !data) return;
    const draft = editor.draft;
    const name = draft.name.trim();
    const modelId = draft.model.trim();

    if (!name || !modelId) {
      setFormError("Cần tên hiển thị và định danh model.");
      return;
    }
    if (data.models.some((item) => item.name === name && item.id !== editor.id)) {
      setFormError("Tên model này đã có.");
      return;
    }
    if (typeof draft.max_tokens !== "number" || draft.max_tokens < 256 || draft.max_tokens > 32000) {
      setFormError("Token tối đa phải từ 256 tới 32000.");
      return;
    }
    if (typeof draft.temperature !== "number" || draft.temperature < 0 || draft.temperature > 2) {
      setFormError("Nhiệt độ phải từ 0 tới 2.");
      return;
    }

    setSaving(true);
    setFormError(null);
    try {
      const payload = payloadOf(draft);
      const saved = editor.id ? await updateAdminModel(editor.id, payload) : await createAdminModel(payload);
      setData(mergeModel(data, saved, editor.id));
      const wasDefault = editor.id ? (data.models.find((item) => item.id === editor.id)?.is_default ?? false) : false;
      toast.success(
        editor.id ? `Đã cập nhật model ${saved.name}` : `Đã thêm model ${saved.name}`,
        saved.is_default && !wasDefault
          ? "Model này là lựa chọn mặc định cho cuộc trò chuyện."
          : undefined,
      );
      closeEditor();
    } catch (err) {
      setFormError(describeError(err));
    } finally {
      setSaving(false);
    }
  };

  const remove = async (model: AdminModel) => {
    if (!data) return;
    setDeletingId(model.id);
    setDeleteError(null);
    try {
      await deleteAdminModel(model.id);
      setData({ ...data, models: data.models.filter((item) => item.id !== model.id) });
      toast.info(`Đã xoá model ${model.name}`, model.is_default ? "Hãy chọn model mặc định khác." : undefined);
      setResults((previous) => {
        const next = { ...previous };
        delete next[model.id];
        return next;
      });
      if (editor?.id === model.id) closeEditor();
    } catch (err) {
      setDeleteError({ id: model.id, message: describeError(err) });
    } finally {
      setDeletingId(null);
    }
  };

  const runTest = async (model: AdminModel) => {
    setTestingId(model.id);
    try {
      const result = await testAdminModel(model.id);
      setResults((previous) => ({ ...previous, [model.id]: result }));
    } catch (err) {
      setResults((previous) => ({ ...previous, [model.id]: { ok: false, message: describeError(err) } }));
    } finally {
      setTestingId(null);
    }
  };

  if (loading && !data) {
    return (
      <div className="space-y-4">
        <SkeletonList rows={4} />
      </div>
    );
  }
  if (!data) {
    return <InlineMessage kind="error">{error ?? "Không tải được danh mục model."}</InlineMessage>;
  }

  const tierOptions: Option[] =
    tiers.length > 0
      ? tiers.map((tier) => ({ value: tier.value, label: tier.label }))
      : [{ value: fallbackTier, label: "Cân bằng" }];

  const globalModel = globalText(data.global, ["ai_model", "model"]);
  const globalUrl = globalText(data.global, ["ai_base_url", "base_url"]);
  const tested = sortModels(models).filter((model) => results[model.id]);

  const columns: Array<Column<AdminModel>> = [
    {
      key: "name",
      label: "Tên model",
      render: (model) => (
        <div className="min-w-0">
          <p className="truncate font-semibold text-ink">{model.name}</p>
          <p className="truncate font-mono text-[0.7rem] text-faint" title={model.model}>
            {model.model}
          </p>
        </div>
      ),
    },
    {
      key: "tier",
      label: "Mức độ",
      render: (model) => (
        <Badge tone={TIER_TONE[model.tier] ?? "neutral"} title={model.tier}>
          {model.tier_label || model.tier}
        </Badge>
      ),
    },
    {
      key: "default",
      label: "Mặc định",
      render: (model) =>
        model.is_default ? (
          <Badge tone="accent">Mặc định</Badge>
        ) : (
          <span className="text-xs text-faint">—</span>
        ),
    },
    {
      key: "status",
      label: "Trạng thái",
      render: (model) =>
        model.is_active ? (
          <Badge tone="success">Đang bật</Badge>
        ) : (
          <Badge tone="neutral">Đang tắt</Badge>
        ),
    },
    {
      key: "key",
      label: "Khoá API",
      render: (model) => (
        <Badge tone={model.key_present ? "info" : "neutral"} title={KEY_TITLE}>
          {model.key_present ? "Đã lưu" : "Dùng khoá chung"}
        </Badge>
      ),
    },
    {
      key: "actions",
      label: "Thao tác",
      align: "end",
      render: (model) => (
        <span
          className="flex flex-wrap justify-end gap-1.5"
          onClick={(event) => event.stopPropagation()}
        >
          <ToolbarButton
            onClick={() => void runTest(model)}
            disabled={testingId !== null}
            title="Gửi một câu ngắn tới model này"
          >
            {testingId === model.id ? <span aria-hidden="true" className="spinner" /> : null}
            Thử
          </ToolbarButton>
          <ToolbarButton onClick={() => openEditor(model)}>Sửa</ToolbarButton>
          <DeleteButton onConfirm={() => void remove(model)} busy={deletingId === model.id} />
        </span>
      ),
    },
  ];

  return (
    <section aria-label="Danh mục model AI" className="space-y-4">
      <div className="space-y-2">
        <p className="text-xs leading-relaxed text-muted">
          Danh mục này quyết định những model người dùng nhìn thấy trong ô chọn model khi trò chuyện.
          Trình duyệt chỉ gửi mã model, không bao giờ gửi kèm khoá API hay đường dẫn — vì vậy thêm một
          model ở đây không mở thêm quyền gọi API nào từ phía khách.
        </p>
        {globalModel || globalUrl ? (
          <div className="rounded-xl border border-line bg-elevated px-3 py-2 text-xs">
            <p className="panel-title mb-1">Cấu hình AI chung dùng khi model bỏ trống</p>
            <p className="break-words text-muted">
              Model: <span className="font-mono text-ink">{truncate(globalModel || "—", 80)}</span>
            </p>
            <p className="mt-0.5 break-words text-muted">
              Đường dẫn: <span className="font-mono text-ink">{truncate(globalUrl || "—", 90)}</span>
            </p>
          </div>
        ) : null}
      </div>

      <Panel
        title={`Model đã có (${models.length})`}
        hint="Bấm vào một dòng để mở form sửa."
        action={
          <div className="flex flex-wrap gap-2">
            <ReloadButton onClick={() => void reload()} busy={loading} />
            <ToolbarButton tone="accent" onClick={() => openEditor(null)}>
              <IconPlus size={13} />
              Thêm model
            </ToolbarButton>
          </div>
        }
      >
        {error ? <InlineMessage kind="error">{error}</InlineMessage> : null}

        {models.length === 0 ? (
          <EmptyState
            icon={<IconLayers size={18} />}
            title="Danh mục còn trống"
            description="Chưa có model nào: mọi đoạn chat đang dùng Cấu hình AI chung. Thêm model đầu tiên để người dùng chọn được mức độ."
            action={
              <ToolbarButton tone="accent" onClick={() => openEditor(null)}>
                <IconPlus size={13} />
                Thêm model
              </ToolbarButton>
            }
          />
        ) : (
          <div className="space-y-3">
            <DataTable
              columns={columns}
              rows={sortModels(models)}
              getKey={(model) => model.id}
              template="1.7fr 0.9fr 0.7fr 0.8fr 1fr auto"
              onRowClick={openEditor}
            />
            {deleteError ? (
              <InlineMessage kind="error">
                {models.find((model) => model.id === deleteError.id)?.name ?? ""}: {deleteError.message}
              </InlineMessage>
            ) : null}
            {tested.length > 0 ? (
              <ul className="space-y-1.5">
                {tested.map((model) => (
                  <li key={`result-${model.id}`}>
                    <InlineMessage kind={results[model.id]?.ok ? "success" : "error"}>
                      <span className="font-semibold">{model.name}</span> — {resultLine(results[model.id])}
                    </InlineMessage>
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        )}
      </Panel>

      <FormDrawer
        open={editor !== null}
        title={editor?.id ? "Sửa model AI" : "Thêm model AI"}
        onClose={closeEditor}
        onSave={() => void save()}
        saving={saving}
        saveLabel={editor?.id ? "Lưu model" : "Tạo model"}
        width="w-[min(34rem,94vw)]"
        footer={
          <div className="space-y-2">
            {editor?.id && results[editor.id] ? (
              <InlineMessage kind={results[editor.id].ok ? "success" : "error"}>
                {resultLine(results[editor.id])}
              </InlineMessage>
            ) : null}
            {formError ? <InlineMessage kind="error">{formError}</InlineMessage> : null}
          </div>
        }
      >
        {editor ? (
          <>
            <TextField
              label="Tên hiển thị"
              value={editor.draft.name}
              onChange={(value) => patch({ name: value })}
              maxLength={120}
              required
              placeholder="Nhanh · GPT-4o mini"
              hint="Tên người dùng thấy trong ô chọn model — phải duy nhất trong danh mục."
            />
            <TextField
              label="Định danh model"
              value={editor.draft.model}
              onChange={(value) => patch({ model: value })}
              maxLength={200}
              required
              placeholder="gpt-4o-mini"
              hint="Ví dụ gpt-4o-mini, claude-sonnet… — gửi nguyên văn tới nhà cung cấp"
            />
            <TextField
              label="Đường dẫn API"
              type="url"
              value={editor.draft.base_url}
              onChange={(value) => patch({ base_url: value })}
              maxLength={500}
              placeholder="https://gateway.example.com/v1"
              hint="Để trống để dùng đường dẫn trong Cấu hình AI; máy chủ chặn đường dẫn hướng vào mạng nội bộ."
            />
            <SelectField
              label="Mức độ"
              value={editor.draft.tier}
              onChange={(value) => patch({ tier: value })}
              options={tierOptions}
              hint="Nhóm hiển thị cho người dùng khi chọn model."
            />
            <TextField
              label="Khoá API của model này"
              type="password"
              value={editor.draft.api_key}
              onChange={(value) => patch({ api_key: value })}
              maxLength={400}
              placeholder={editor.id ? "•••••• (đã lưu)" : "dán khoá mới"}
              hint="Chỉ ghi vào máy chủ, không hiển thị lại; để trống để giữ khoá hiện có"
            />
            <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
              <NumberField
                label="Token tối đa"
                value={editor.draft.max_tokens}
                onChange={(value) => patch({ max_tokens: value })}
                min={256}
                max={32000}
                step={256}
              />
              <NumberField
                label="Nhiệt độ"
                value={editor.draft.temperature}
                onChange={(value) => patch({ temperature: value })}
                min={0}
                max={2}
                step={0.1}
              />
            </div>
            <SwitchField
              label="Ép trả JSON"
              checked={editor.draft.json_mode}
              onChange={(checked) => patch({ json_mode: checked })}
              hint="Chỉ bật khi nhà cung cấp hỗ trợ response_format=json_object."
            />
            <SwitchField
              label="Đặt làm model mặc định"
              checked={editor.draft.is_default}
              onChange={(checked) => patch({ is_default: checked })}
              hint="Model này được chọn sẵn khi người dùng mở đoạn chat"
            />
            <SwitchField
              label="Cho phép người dùng chọn"
              checked={editor.draft.is_active}
              onChange={(checked) => patch({ is_active: checked })}
              hint="Tắt model thì nó biến mất khỏi ô chọn model, dữ liệu cũ vẫn giữ."
            />
            <TextareaField
              label="Ghi chú nội bộ"
              value={editor.draft.note}
              onChange={(value) => patch({ note: value })}
              rows={3}
              maxLength={400}
              placeholder="Ví dụ: dùng cho bài toán dài, cẩn thận khi gọi song song."
              hint="Người dùng thấy ghi chú này trong ô chọn model."
            />
          </>
        ) : null}
      </FormDrawer>
    </section>
  );
}
