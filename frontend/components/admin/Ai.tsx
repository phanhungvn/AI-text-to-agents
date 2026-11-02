"use client";

import { useCallback, useEffect, useState } from "react";

import { IconCheck, IconEye, IconEyeOff, IconRefresh, IconSpark } from "@/components/Icons";
import { SectionTitle } from "@/components/admin/Primitives";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { ErrorState } from "@/components/ui/EmptyState";
import { Field, Input } from "@/components/ui/Input";
import { SkeletonCard } from "@/components/ui/Skeleton";
import { getAdminAi, putAdminAi, testAdminAi, type AdminAi, type AiTestResult } from "@/lib/api";
import { describeError } from "@/lib/format";

type Draft = {
  base_url: string;
  model: string;
  api_key: string;
  max_tokens: string;
  temperature: string;
  json_mode: boolean;
};

function draftOf(ai: AdminAi): Draft {
  return {
    base_url: ai.base_url,
    model: ai.model,
    api_key: "",
    max_tokens: String(ai.max_tokens),
    temperature: String(ai.temperature),
    json_mode: ai.json_mode,
  };
}

export function AiTab() {
  const [ai, setAi] = useState<AdminAi | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [showKey, setShowKey] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [test, setTest] = useState<AiTestResult | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const next = await getAdminAi();
      setAi(next);
      setDraft(draftOf(next));
    } catch (err) {
      setError(describeError(err));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (!ai || !draft) return error ? <ErrorState message={error} onRetry={() => void load()} /> : <SkeletonCard lines={6} />;

  const numbers = [draft.max_tokens, draft.temperature];
  const invalid =
    !draft.base_url.trim() ||
    !draft.model.trim() ||
    numbers.some((raw) => !Number.isFinite(Number(raw)) || Number(raw) < 0) ||
    Number(draft.max_tokens) < 256 ||
    Number(draft.temperature) > 2;

  const patch = () => {
    const body: Record<string, string | number | boolean> = {};
    if (draft.base_url.trim() !== ai.base_url) body.ai_base_url = draft.base_url.trim();
    if (draft.model.trim() !== ai.model) body.ai_model = draft.model.trim();
    if (Number(draft.max_tokens) !== ai.max_tokens) body.ai_max_tokens = Number(draft.max_tokens);
    if (Number(draft.temperature) !== ai.temperature) body.ai_temperature = Number(draft.temperature);
    if (draft.json_mode !== ai.json_mode) body.ai_json_mode = draft.json_mode;
    if (draft.api_key.trim()) body.api_key = draft.api_key.trim();
    return body;
  }

  const save = async () => {
    const body = patch();
    if (Object.keys(body).length === 0) {
      setNotice("Chưa có thay đổi nào để lưu.");
      return;
    }
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await putAdminAi(body);
      setAi(updated);
      setDraft(draftOf(updated));
      setNotice(`Đã lưu lúc ${new Date().toLocaleTimeString("vi-VN", { hour12: false })}. Áp dụng cho lượt kế tiếp, không cần khởi động lại.`);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setSaving(false);
    }
  };

  const runTest = async () => {
    setTesting(true);
    setError(null);
    setTest(null);
    try {
      setTest(await testAdminAi());
    } catch (err) {
      setError(describeError(err));
    } finally {
      setTesting(false);
    }
  };

  return (
    <section aria-label="Cấu hình AI" className="space-y-3">
      <SectionTitle
        action={
          <Button variant="ghost" size="sm" onClick={() => void load()} aria-label="Tải lại cấu hình AI">
            <IconRefresh size={14} />
            Tải lại
          </Button>
        }
      >
        Kết nối AI
      </SectionTitle>

      <div className="card space-y-4 p-5">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={ai.configured ? "success" : "danger"}>
            {ai.configured ? "Đã cấu hình" : "Chưa cấu hình"}
          </Badge>
          <Badge tone={ai.key_present ? "neutral" : "warning"} title={`Nguồn khoá: ${ai.key_source || "trống"}`}>
            {ai.key_present ? `API key: ${ai.key_source === "db" ? "lưu trong hệ thống" : "từ biến môi trường"}` : "Chưa có API key"}
          </Badge>
          {ai.overridden.length > 0 ? (
            <Badge tone="accent" title={ai.overridden.join(", ")}>
              {ai.overridden.length} trường đang ghi đè môi trường
            </Badge>
          ) : null}
          {ai.updated_at ? <span className="text-xs text-faint">Cập nhật lúc {new Date(ai.updated_at).toLocaleString("vi-VN")}</span> : null}
        </div>

        <p className="text-xs text-muted">
          Để trống trường nào thì trường đó giữ theo giá trị trong biến môi trường của máy chủ. Khoá AI chỉ được
          gửi lên một lần và không bao giờ trả về trình duyệt — vì vậy không có ô hiện giá trị khoá cũ.
        </p>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <Field label="Đường dẫn API (OpenAI-compatible)" hint="Ví dụ https://gateway.example.com/v1" htmlFor="ai-base-url">
            <Input
              id="ai-base-url"
              value={draft.base_url}
              placeholder={ai.env_base_url}
              onChange={(event) => {
                setDraft((p) => (p ? { ...p, base_url: event.target.value } : p));
                setNotice(null);
              }}
            />
          </Field>
          <Field label="Tên model" hint="Model mà đường dẫn trên hỗ trợ" htmlFor="ai-model">
            <Input
              id="ai-model"
              value={draft.model}
              placeholder={ai.env_model}
              onChange={(event) => {
                setDraft((p) => (p ? { ...p, model: event.target.value } : p));
                setNotice(null);
              }}
            />
          </Field>
          <Field label="API key" hint="Để trống nếu không đổi" htmlFor="ai-key">
            <div className="flex items-center gap-2">
              <Input
                id="ai-key"
                type={showKey ? "text" : "password"}
                value={draft.api_key}
                autoComplete="new-password"
                placeholder={ai.key_present ? "••••••••  (đã lưu)" : "dán khoá mới"}
                onChange={(event) => {
                  setDraft((p) => (p ? { ...p, api_key: event.target.value } : p));
                  setNotice(null);
                }}
              />
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setShowKey((v) => !v)}
                aria-label={showKey ? "Ẩn API key" : "Hiện API key"}
              >
                {showKey ? <IconEyeOff size={15} /> : <IconEye size={15} />}
              </Button>
            </div>
          </Field>
          <Field label="Chế độ JSON" hint="Ép API trả JSON nếu model hỗ trợ" htmlFor="ai-json-mode">
            <label className="flex h-10 items-center gap-2 text-sm" htmlFor="ai-json-mode">
              <input
                id="ai-json-mode"
                type="checkbox"
                className="size-4 accent-[var(--accent)]"
                checked={draft.json_mode}
                onChange={(event) => {
                  setDraft((p) => (p ? { ...p, json_mode: event.target.checked } : p));
                  setNotice(null);
                }}
              />
              Bật response_format=json_object
            </label>
          </Field>
          <Field label="Token tối đa mỗi phản hồi" hint="Tiếng Việt cần nhiều token hơn tiếng Anh" htmlFor="ai-max-tokens">
            <Input
              id="ai-max-tokens"
              type="number"
              min={256}
              value={draft.max_tokens}
              onChange={(event) => {
                setDraft((p) => (p ? { ...p, max_tokens: event.target.value } : p));
                setNotice(null);
              }}
            />
          </Field>
          <Field label="Nhiệt độ" hint="0 tới 2" htmlFor="ai-temperature">
            <Input
              id="ai-temperature"
              type="number"
              step="0.1"
              min={0}
              max={2}
              value={draft.temperature}
              onChange={(event) => {
                setDraft((p) => (p ? { ...p, temperature: event.target.value } : p));
                setNotice(null);
              }}
            />
          </Field>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <Button loading={saving} disabled={invalid} onClick={() => void save()}>
            <IconCheck size={15} />
            Lưu cấu hình
          </Button>
          <Button variant="ghost" loading={testing} onClick={() => void runTest()}>
            <IconSpark size={15} />
            Kiểm tra kết nối
          </Button>
          {invalid ? (
            <span role="status" className="text-xs text-warning">
              Điền đủ đường dẫn, tên model và số hợp lệ (token ≥ 256, nhiệt độ ≤ 2).
            </span>
          ) : null}
          {notice ? (
            <span role="status" className="text-xs text-success">
              {notice}
            </span>
          ) : null}
        </div>

        {test ? (
          <p role="status" className={test.ok ? "text-xs text-success" : "text-xs text-danger"}>
            {test.ok
              ? `Kết nối tốt — ${test.latency_ms} ms, phản hồi: “${test.reply?.trim().slice(0, 40) ?? ""}”.`
              : `Không kết nối được: ${test.message ?? "không rõ lý do"}`}
          </p>
        ) : null}

        {error ? <ErrorState message={error} onRetry={() => void load()} /> : null}
      </div>
    </section>
  );
}
