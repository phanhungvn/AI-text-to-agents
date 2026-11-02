"use client";

import { useCallback, useEffect, useState } from "react";

import { IconCheck, IconRefresh, IconShield, IconUsers } from "@/components/Icons";
import { SectionTitle } from "@/components/admin/Primitives";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { ErrorState, EmptyState } from "@/components/ui/EmptyState";
import { Input } from "@/components/ui/Input";
import { SkeletonList } from "@/components/ui/Skeleton";
import {
  listAdminUsers,
  patchAdminUser,
  type AdminUser,
  type QuotaPatch,
  type Role,
} from "@/lib/api";
import { describeError, formatRelativeTime } from "@/lib/format";

interface Draft {
  role: Role;
  is_active: boolean;
  max_concurrent_sandboxes: string;
  workspace_mb: string;
  messages_per_hour: string;
}

function toDraft(user: AdminUser): Draft {
  const quota = user.quota ?? {};
  return {
    role: user.role ?? "user",
    is_active: user.is_active ?? true,
    max_concurrent_sandboxes: String(quota.max_concurrent_sandboxes ?? ""),
    workspace_mb: String(quota.workspace_mb ?? ""),
    messages_per_hour: String(quota.messages_per_hour ?? ""),
  };
}

function numberOrUndefined(value: string): number | undefined {
  if (value.trim() === "") return undefined;
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : undefined;
}

export function UsersTab() {
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const list = await listAdminUsers();
      setUsers(list);
      setDrafts(Object.fromEntries(list.map((user) => [user.id, toDraft(user)])));
      setError(null);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const update = (id: string, patch: Partial<Draft>) => {
    setDrafts((previous) => ({ ...previous, [id]: { ...previous[id], ...patch } }));
    setSaved(null);
  };

  const save = async (user: AdminUser) => {
    const draft = drafts[user.id];
    if (!draft) return;
    const quota: QuotaPatch = {};
    const concurrent = numberOrUndefined(draft.max_concurrent_sandboxes);
    const workspace = numberOrUndefined(draft.workspace_mb);
    const messages = numberOrUndefined(draft.messages_per_hour);
    if (concurrent !== undefined) quota.max_concurrent_sandboxes = concurrent;
    if (workspace !== undefined) quota.workspace_mb = workspace;
    if (messages !== undefined) quota.messages_per_hour = messages;

    setSaving(user.id);
    try {
      const updated = await patchAdminUser(user.id, {
        role: draft.role,
        is_active: draft.is_active,
        ...(Object.keys(quota).length > 0 ? { quota } : {}),
      });
      setUsers((previous) =>
        previous.map((item) => (item.id === user.id ? { ...item, ...updated } : item)),
      );
      setSaved(user.id);
      setError(null);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setSaving(null);
    }
  };

  return (
    <section aria-label="Quản lý người dùng" className="space-y-3">
      <SectionTitle
        action={
          <Button variant="ghost" size="sm" onClick={() => void load()} aria-label="Tải lại danh sách người dùng">
            <IconRefresh size={14} />
            Tải lại
          </Button>
        }
      >
        Người dùng
      </SectionTitle>

      {error ? <ErrorState message={error} onRetry={() => void load()} /> : null}

      {loading ? (
        <SkeletonList rows={4} />
      ) : users.length === 0 ? (
        <EmptyState
          icon={<IconUsers size={18} />}
          title="Chưa có người dùng"
          description="Danh sách người dùng sẽ xuất hiện sau khi tài khoản đầu tiên đăng nhập."
        />
      ) : (
        <ul className="space-y-3">
          {users.map((user) => {
            const draft = drafts[user.id];
            if (!draft) return null;
            return (
              <li key={user.id} className="card space-y-3 p-4">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium">{user.email}</span>
                    <span className="block text-[0.7rem] text-faint">
                      {user.name ? `${user.name} · ` : ""}
                      hoạt động {formatRelativeTime(user.last_used_at ?? user.created_at)}
                      {typeof user.sessions_active === "number"
                        ? ` · ${user.sessions_active} phiên`
                        : ""}
                    </span>
                  </span>
                  {user.role === "admin" ? (
                    <Badge tone="accent" icon={<IconShield size={11} />}>
                      admin
                    </Badge>
                  ) : null}
                  <Badge tone={draft.is_active ? "success" : "danger"}>
                    {draft.is_active ? "đang kích hoạt" : "đã vô hiệu hóa"}
                  </Badge>
                </div>

                <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                  <label className="space-y-1 text-xs">
                    <span className="field-label">Vai trò</span>
                    <select
                      value={draft.role}
                      onChange={(event) =>
                        update(user.id, { role: event.target.value as Role })
                      }
                      className="w-full rounded-xl border border-line bg-panel px-3 py-2 text-sm"
                    >
                      <option value="user">Thành viên</option>
                      <option value="admin">Quản trị viên</option>
                    </select>
                  </label>

                  <label className="space-y-1 text-xs">
                    <span className="field-label">Sandbox đồng thời</span>
                    <Input
                      type="number"
                      min={0}
                      value={draft.max_concurrent_sandboxes}
                      onChange={(event) =>
                        update(user.id, { max_concurrent_sandboxes: event.target.value })
                      }
                    />
                  </label>

                  <label className="space-y-1 text-xs">
                    <span className="field-label">Không gian làm việc (MB)</span>
                    <Input
                      type="number"
                      min={0}
                      value={draft.workspace_mb}
                      onChange={(event) => update(user.id, { workspace_mb: event.target.value })}
                    />
                  </label>

                  <label className="space-y-1 text-xs">
                    <span className="field-label">Tin nhắn/giờ</span>
                    <Input
                      type="number"
                      min={0}
                      value={draft.messages_per_hour}
                      onChange={(event) => update(user.id, { messages_per_hour: event.target.value })}
                    />
                  </label>
                </div>

                <div className="flex flex-wrap items-center gap-3">
                  <label className="inline-flex items-center gap-2 text-sm text-muted">
                    <input
                      type="checkbox"
                      checked={draft.is_active}
                      onChange={(event) => update(user.id, { is_active: event.target.checked })}
                      className="h-4 w-4 rounded border-line text-accent focus:ring-accent"
                    />
                    Cho phép đăng nhập
                  </label>

                  <Button
                    size="sm"
                    className="ml-auto"
                    loading={saving === user.id}
                    onClick={() => void save(user)}
                  >
                    <IconCheck size={14} />
                    Lưu thay đổi
                  </Button>

                  {saved === user.id ? (
                    <span role="status" className="text-xs text-success">
                      Đã cập nhật.
                    </span>
                  ) : null}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
