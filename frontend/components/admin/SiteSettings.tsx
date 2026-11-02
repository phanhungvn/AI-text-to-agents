"use client";

import { useEffect, useState } from "react";

import { IconCheck, IconPlus, IconTrash } from "@/components/Icons";
import {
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
} from "@/components/admin/Primitives";
import { SkeletonCard } from "@/components/ui/Skeleton";
import { useToast } from "@/components/ui/Toast";
import {
  getAdminSite,
  putAdminSite,
  type SiteLink,
  type SiteSettings,
} from "@/lib/api";
import { describeError, truncate } from "@/lib/format";
import { cn } from "@/lib/utils";

/** Same ceiling as the backend: a longer list is rejected before it is stored. */
const MAX_LINKS = 8;
const ALLOWED_PREFIXES = ["https://", "mailto:", "/"];

const THEME_OPTIONS = [
  { value: "light", label: "Sáng" },
  { value: "dark", label: "Tối" },
  { value: "system", label: "Theo hệ thống" },
];

const LEVEL_OPTIONS = [
  { value: "info", label: "Thông tin" },
  { value: "warning", label: "Cảnh báo" },
  { value: "success", label: "Xong" },
];

const BANNER_TONE: Record<string, string> = {
  info: "border-info/30 bg-info/10 text-info",
  warning: "border-warning/30 bg-warning/10 text-warning",
  success: "border-success/30 bg-success/10 text-success",
};

const LEVEL_NAME: Record<string, string> = {
  info: "Thông tin",
  warning: "Cảnh báo",
  success: "Xong",
};

const THEME_NAME: Record<string, string> = {
  light: "Sáng",
  dark: "Tối",
  system: "Theo hệ thống",
};

type Draft = {
  site_title: string;
  site_tagline: string;
  announcement_enabled: boolean;
  announcement_text: string;
  announcement_level: string;
  announcement_dismiss_hours: number | "";
  footer_text: string;
  footer_links: SiteLink[];
  support_email: string;
  theme_default: string;
};

function draftOf(site: SiteSettings): Draft {
  return {
    site_title: site.site_title ?? "",
    site_tagline: site.site_tagline ?? "",
    announcement_enabled: site.announcement_enabled === true,
    announcement_text: site.announcement_text ?? "",
    announcement_level: LEVEL_OPTIONS.some((option) => option.value === site.announcement_level)
      ? site.announcement_level
      : "info",
    announcement_dismiss_hours:
      typeof site.announcement_dismiss_hours === "number" ? site.announcement_dismiss_hours : 24,
    footer_text: site.footer_text ?? "",
    footer_links: Array.isArray(site.footer_links)
      ? site.footer_links.slice(0, MAX_LINKS).map((link) => ({
          label: String(link?.label ?? ""),
          href: String(link?.href ?? ""),
        }))
      : [],
    support_email: site.support_email ?? "",
    theme_default: THEME_OPTIONS.some((option) => option.value === site.theme_default)
      ? site.theme_default
      : "system",
  };
}

/** Kiểm tra ngay trong trình duyệt — máy chủ sẽ từ chối mọi đường dẫn dẫn tới JavaScript. */
function linkProblem(links: SiteLink[]): string | null {
  for (let index = 0; index < links.length; index += 1) {
    const label = links[index].label.trim();
    const href = links[index].href.trim();
    if (!label || !href) {
      return `Liên kết ${index + 1} thiếu nhãn hoặc đường dẫn.`;
    }
    if (href.startsWith("//") || href.startsWith("/\\")) {
      return `Liên kết ${index + 1} trỏ ra ngoài trang: “${truncate(href, 60)}”. Đường dẫn nội bộ không được bắt đầu bằng //.`;
    }
    if (!ALLOWED_PREFIXES.some((prefix) => href.startsWith(prefix))) {
      return `Liên kết ${index + 1} có đường dẫn không được phép: “${truncate(href, 60)}”. Chỉ nhận https://, mailto: hoặc đường dẫn nội bộ bắt đầu bằng dấu /.`;
    }
  }
  return null;
}

function SitePreview({ draft }: { draft: Draft }) {
  const showBanner = draft.announcement_enabled && draft.announcement_text.trim().length > 0;
  const links = draft.footer_links.filter(
    (link) => link.label.trim() && link.href.trim(),
  );

  return (
    <div className="space-y-3 rounded-2xl border border-line bg-canvas p-3">
      {showBanner ? (
        <div
          className={cn(
            "mx-1 rounded-xl border px-3 py-2 text-xs leading-5",
            BANNER_TONE[draft.announcement_level] ?? BANNER_TONE.info,
          )}
        >
          <p className="break-words font-medium">{draft.announcement_text.trim()}</p>
          <p className="mt-1 text-[0.68rem] opacity-80">
            Mức {LEVEL_NAME[draft.announcement_level] ?? "Thông tin"} · ẩn {draft.announcement_dismiss_hours || 24}{" "}
            giờ sau khi đóng
          </p>
        </div>
      ) : (
        <p className="mx-1 rounded-xl border border-dashed border-line px-3 py-2 text-[0.72rem] text-faint">
          {draft.announcement_enabled
            ? "Thông báo đang bật nhưng chưa có nội dung — người dùng sẽ không thấy dải nào."
            : "Thông báo đang tắt: người dùng mở web chỉ thấy tiêu đề, phụ đề và chân trang."}
        </p>
      )}

      <div className="rounded-xl border border-line bg-panel px-3 py-2.5">
        <p className="truncate text-sm font-semibold text-ink">
          {draft.site_title.trim() || "(tiêu đề để trống)"}
        </p>
        <p className="mt-0.5 break-words text-xs text-muted">
          {draft.site_tagline.trim() || "(phụ đề để trống)"}
        </p>
        <p className="mt-1 text-[0.68rem] text-faint">
          Chủ đề mặc định: {THEME_NAME[draft.theme_default] ?? draft.theme_default}
        </p>
      </div>

      <div className="rounded-xl border border-line bg-elevated px-3 py-2.5">
        <p className="break-words text-xs text-muted">
          {draft.footer_text.trim() || "(chân trang để trống)"}
        </p>
        {links.length > 0 ? (
          <ul className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1">
            {links.map((link, index) => (
              <li
                key={`${link.href}-${index}`}
                className="break-words text-xs text-accent"
                title={link.href}
              >
                {link.label.trim()}
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-1 text-[0.68rem] text-faint">Chưa có liên kết nào ở chân trang.</p>
        )}
        {draft.support_email.trim() ? (
          <p className="mt-1.5 break-words text-[0.7rem] text-faint">
            Email hỗ trợ: {draft.support_email.trim()}
          </p>
        ) : null}
      </div>
    </div>
  );
}

export function SiteTab() {
  const state = useAsync(getAdminSite);
  const toast = useToast();
  const site = state.data;

  const [draft, setDraft] = useState<Draft | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);

  useEffect(() => {
    if (site) setDraft(draftOf(site));
  }, [site]);

  if (!site || !draft) {
    return (
      <div className="space-y-4">
        {state.error ? <InlineMessage kind="error">{state.error}</InlineMessage> : null}
        {state.loading ? <SkeletonCard lines={8} /> : null}
      </div>
    );
  }

  const patch = (changes: Partial<Draft>) => {
    setDraft((previous) => (previous ? { ...previous, ...changes } : previous));
    setSaved(null);
  };

  const patchLink = (index: number, changes: Partial<SiteLink>) => {
    setDraft((previous) => {
      if (!previous) return previous;
      const links = previous.footer_links.map((link, position) =>
        position === index ? { ...link, ...changes } : link,
      );
      return { ...previous, footer_links: links };
    });
    setSaved(null);
  };

  const addLink = () => {
    if (draft && draft.footer_links.length >= MAX_LINKS) {
      toast.error(`Chỉ tối đa ${MAX_LINKS} liên kết ở chân trang.`, "Xoá một dòng cũ trước khi thêm dòng mới.");
      return;
    }
    setDraft((previous) => {
      if (!previous || previous.footer_links.length >= MAX_LINKS) return previous;
      return { ...previous, footer_links: [...previous.footer_links, { label: "", href: "" }] };
    });
    setSaved(null);
    toast.info("Đã thêm một dòng liên kết", "Nhập nhãn và đường dẫn, rồi bấm Lưu để trang hiển thị.");
  };

  const removeLink = (index: number) => {
    setDraft((previous) =>
      previous
        ? { ...previous, footer_links: previous.footer_links.filter((_, position) => position !== index) }
        : previous,
    );
    setSaved(null);
  };

  const reload = () => {
    setError(null);
    setSaved(null);
    void state.reload();
  };

  const save = async () => {
    if (!draft) return;

    const badLink = linkProblem(draft.footer_links);
    if (badLink) {
      setError(badLink);
      setSaved(null);
      return;
    }
    const hours = draft.announcement_dismiss_hours;
    if (typeof hours !== "number" || !Number.isFinite(hours)) {
      setError("Cần nhập số giờ ẩn thông báo, từ 1 tới 720.");
      return;
    }
    if (draft.site_title.trim().length === 0) {
      setError("Tiêu đề website không được để trống.");
      return;
    }

    const payload: Partial<SiteSettings> = {
      site_title: draft.site_title.trim(),
      site_tagline: draft.site_tagline.trim(),
      announcement_enabled: draft.announcement_enabled,
      announcement_text: draft.announcement_text.trim(),
      announcement_level: draft.announcement_level,
      announcement_dismiss_hours: Number(draft.announcement_dismiss_hours),
      footer_text: draft.footer_text.trim(),
      footer_links: draft.footer_links.map((link) => ({
        label: link.label.trim(),
        href: link.href.trim(),
      })),
      support_email: draft.support_email.trim(),
      theme_default: draft.theme_default,
    };

    setSaving(true);
    setError(null);
    setSaved(null);
    try {
      const updated = await putAdminSite(payload);
      void state.setData(updated);
      setDraft(draftOf(updated));
      setSaved("Đã lưu. Trang sẽ hiển thị nội dung mới sau lần tải tới.");
    } catch (err) {
      setError(describeError(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Panel
          title="Giao diện chung"
          hint="Chữ hiển thị trên mọi trang của website."
          action={
            site.updated_at ? (
              <span className="text-[0.68rem] text-faint">
                Cập nhật lúc {new Date(site.updated_at).toLocaleString("vi-VN", { hour12: false })}
              </span>
            ) : null
          }
        >
          <div className="space-y-3.5">
            <TextField
              label="Tiêu đề website"
              value={draft.site_title}
              onChange={(value) => patch({ site_title: value })}
              maxLength={120}
              required
              hint="Hiện trên thanh tiêu đề và trong kết quả tìm kiếm."
            />
            <TextField
              label="Phụ đề"
              value={draft.site_tagline}
              onChange={(value) => patch({ site_tagline: value })}
              maxLength={200}
              placeholder="Trợ lý AI làm việc trong môi trường tách biệt"
            />
            <TextField
              label="Email hỗ trợ"
              type="email"
              value={draft.support_email}
              onChange={(value) => patch({ support_email: value })}
              maxLength={200}
              placeholder="ho-tro@example.com"
              hint="Người dùng thấy địa chỉ này ở chân trang khi cần trợ giúp."
            />
            <TextareaField
              label="Chữ ở chân trang"
              value={draft.footer_text}
              onChange={(value) => patch({ footer_text: value })}
              rows={3}
              maxLength={600}
              hint="Một câu ngắn về quyền riêng tư hoặc vòng đời phiên làm việc."
            />
            <SelectField
              label="Chủ đề mặc định"
              value={draft.theme_default}
              onChange={(value) => patch({ theme_default: value })}
              options={THEME_OPTIONS}
              hint="Người dùng vẫn tự đổi được trong Cài đặt cá nhân."
            />
          </div>
        </Panel>

        <Panel
          title="Thông báo khi mở web"
          hint="Dải thông báo hiện cho mọi người dùng, kể cả chưa đăng nhập."
        >
          <div className="space-y-3.5">
            <SwitchField
              label="Bật thông báo"
              checked={draft.announcement_enabled}
              onChange={(checked) => patch({ announcement_enabled: checked })}
              hint="Hiện một dải thông báo trên đầu trang với mọi người dùng"
            />
            <TextareaField
              label="Nội dung thông báo"
              value={draft.announcement_text}
              onChange={(value) => patch({ announcement_text: value })}
              rows={4}
              maxLength={600}
              placeholder="Ví dụ: Hệ thống bảo trì lúc 22:00 tối nay."
              hint="Tối đa 600 ký tự. Để trống thì dải thông báo sẽ không hiện."
            />
            <SelectField
              label="Mức thông báo"
              value={draft.announcement_level}
              onChange={(value) => patch({ announcement_level: value })}
              options={LEVEL_OPTIONS}
              hint="Quyết định màu của dải thông báo."
            />
            <NumberField
              label="Thời gian ẩn sau khi đóng"
              value={draft.announcement_dismiss_hours}
              onChange={(value) => patch({ announcement_dismiss_hours: value })}
              min={1}
              max={720}
              step={1}
              unit="giờ"
              hint="Sau khi người dùng bấm đóng, thông báo không hiện lại trong số giờ này"
            />
            {draft.announcement_enabled && draft.announcement_text.trim().length === 0 ? (
              <InlineMessage kind="info">
                Đang bật nhưng chưa có nội dung: máy chủ sẽ tắt dải thông báo cho tới khi bạn nhập chữ.
              </InlineMessage>
            ) : null}
          </div>
        </Panel>
      </div>

      <Panel
        title="Liên kết ở chân trang"
        hint={`Tối đa ${MAX_LINKS} liên kết. Chỉ nhận https://, mailto: hoặc đường dẫn nội bộ bắt đầu bằng dấu /.`}
        action={
          <ToolbarButton
            tone="accent"
            onClick={addLink}
            disabled={draft.footer_links.length >= MAX_LINKS}
            title={
              draft.footer_links.length >= MAX_LINKS
                ? `Đã đủ ${MAX_LINKS} liên kết`
                : "Thêm một liên kết vào chân trang"
            }
          >
            <IconPlus size={13} />
            Thêm liên kết
          </ToolbarButton>
        }
      >
        {draft.footer_links.length === 0 ? (
          <p className="rounded-xl border border-dashed border-line px-3 py-3 text-xs text-faint">
            Chưa có liên kết nào. Người dùng chỉ thấy chữ ở chân trang.
          </p>
        ) : (
          <ul className="space-y-3">
            {draft.footer_links.map((link, index) => (
              <li
                key={`${index}-${link.href}`}
                className="grid grid-cols-1 gap-2 rounded-xl border border-line bg-elevated p-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,1.6fr)_auto] sm:items-end"
              >
                <TextField
                  label="Nhãn"
                  value={link.label}
                  onChange={(value) => patchLink(index, { label: value })}
                  maxLength={60}
                  placeholder="Hướng dẫn"
                />
                <TextField
                  label="Đường dẫn"
                  value={link.href}
                  onChange={(value) => patchLink(index, { href: value })}
                  maxLength={300}
                  placeholder="https://example.com/huong-dan"
                />
                <ToolbarButton
                  tone="danger"
                  onClick={() => removeLink(index)}
                  title={`Xoá liên kết ${index + 1}`}
                >
                  <IconTrash size={13} />
                  Xoá
                </ToolbarButton>
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Panel title="Xem trước" hint="Thay đổi chỉ hiện ra sau khi lưu; khung dưới đây mô phỏng trang.">
          <SitePreview draft={draft} />
        </Panel>
        <Panel title="Lưu cài đặt" hint="Mọi trường đều được gửi lại khi bạn bấm lưu.">
          <p className="text-xs leading-relaxed text-muted">
            Chữ bạn nhập ở đây là nội dung duy nhất website lấy từ máy chủ. Người xem không đăng nhập
            cũng đọc được tiêu đề, phụ đề, thông báo và chân trang — vì vậy liên kết phải là địa chỉ
            an toàn, không dùng loại script.
          </p>
          <div className="mt-3 space-y-2">
            {error ? <InlineMessage kind="error">{error}</InlineMessage> : null}
            {!error && saved ? <InlineMessage kind="success">{saved}</InlineMessage> : null}
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => void save()}
                disabled={saving}
                className="inline-flex h-10 items-center justify-center gap-2 rounded-xl bg-accent px-4 text-sm font-medium text-white transition-colors hover:bg-accent-ink/90 disabled:opacity-50"
              >
                {saving ? <span aria-hidden="true" className="spinner" /> : <IconCheck size={15} />}
                Lưu cài đặt website
              </button>
              <ReloadButton onClick={reload} busy={state.loading} />
            </div>
          </div>
        </Panel>
      </div>
    </div>
  );
}
