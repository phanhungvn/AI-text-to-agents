"use client";

import { useMemo, useState } from "react";

import { IconPlus, IconSearch, IconShield, IconUsers } from "@/components/Icons";
import {
  DataTable,
  FormDrawer,
  InlineMessage,
  NumberField,
  Panel,
  ReloadButton,
  SectionTitle,
  SelectField,
  SwitchField,
  TextField,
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
  createAdminUser,
  listAdminUsers,
  listPlans,
  patchAdminUser,
  type AdminUser,
  type NewUser,
  type Plan,
  type Role,
  type UserPatch,
} from "@/lib/api";
import { describeError, formatLimitValue, formatNumber, limitLabel } from "@/lib/format";

const fieldInput =
  "w-full rounded-xl border border-line bg-panel py-2.5 pl-9 pr-3.5 text-sm text-ink placeholder:text-faint transition-colors focus:border-accent/60";

/** The five per-user overrides the quota block edits. */
type QuotaDraft = {
  max_sessions?: number;
  messages_per_hour?: number;
  monthly_tokens?: number;
  max_concurrent_sandboxes?: number;
  workspace_mb?: number;
};

const QUOTA_KEYS: Array<keyof QuotaDraft> = [
  "max_sessions",
  "messages_per_hour",
  "monthly_tokens",
  "max_concurrent_sandboxes",
  "workspace_mb",
];

/** Keys shown when the drawer previews what assigning a package means. */
const PLAN_PREVIEW_KEYS: Array<keyof QuotaDraft> = [
  "max_sessions",
  "messages_per_hour",
  "monthly_tokens",
  "max_concurrent_sandboxes",
];

type EditDraft = {
  role: Role;
  is_active: boolean;
  plan_id: string;
  password: string;
  quota: Record<keyof QuotaDraft, number | "">;
};

type CreateDraft = {
  email: string;
  name: string;
  password: string;
  role: Role;
  plan_id: string;
};

function asNumber(value: number | undefined): number | "" {
  return typeof value === "number" && Number.isFinite(value) ? value : "";
}

function quotaOf(user: AdminUser): Record<string, number | undefined> {
  return (user.quota ?? {}) as unknown as Record<string, number | undefined>;
}

function toEditDraft(user: AdminUser): EditDraft {
  const current = quotaOf(user);
  return {
    role: user.role ?? "user",
    is_active: user.is_active ?? true,
    plan_id: user.plan_id ?? "",
    password: "",
    quota: {
      max_sessions: asNumber(current.max_sessions),
      messages_per_hour: asNumber(current.messages_per_hour),
      monthly_tokens: asNumber(current.monthly_tokens),
      max_concurrent_sandboxes: asNumber(current.max_concurrent_sandboxes),
      workspace_mb: asNumber(current.workspace_mb),
    },
  };
}

function blankCreate(): CreateDraft {
  return { email: "", name: "", password: "", role: "user", plan_id: "" };
}

function planOptions(plans: Plan[]): Option[] {
  return [
    { value: "", label: "Không dùng gói (theo nền tảng)" },
    ...plans.map((plan) => ({ value: plan.id, label: plan.name })),
  ];
}

const ROLE_OPTIONS: Option[] = [
  { value: "user", label: "Thành viên" },
  { value: "admin", label: "Quản trị viên" },
];

export function UsersTab() {
  const users = useAsync(listAdminUsers);
  const plans = useAsync(listPlans);
  const toast = useToast();

  const [query, setQuery] = useState("");
  const [editing, setEditing] = useState<AdminUser | null>(null);
  const [editDraft, setEditDraft] = useState<EditDraft | null>(null);
  const [editError, setEditError] = useState<string | null>(null);
  const [savingEdit, setSavingEdit] = useState(false);

  const [creating, setCreating] = useState(false);
  const [createDraft, setCreateDraft] = useState<CreateDraft>(blankCreate);
  const [createError, setCreateError] = useState<string | null>(null);
  const [savingCreate, setSavingCreate] = useState(false);

  const allPlans = plans.data?.plans ?? [];
  const options = useMemo(() => planOptions(allPlans), [allPlans]);

  const rows = useMemo(() => {
    const list = users.data ?? [];
    const needle = query.trim().toLowerCase();
    if (!needle) return list;
    return list.filter(
      (user) =>
        user.email.toLowerCase().includes(needle) ||
        (user.name ?? "").toLowerCase().includes(needle),
    );
  }, [users.data, query]);

  const openEdit = (user: AdminUser) => {
    setEditing(user);
    setEditDraft(toEditDraft(user));
    setEditError(null);
  };

  const closeEdit = () => {
    setEditing(null);
    setEditDraft(null);
    setEditError(null);
  };

  const patchQuota = (patch: Partial<EditDraft["quota"]>) =>
    setEditDraft((prev) => (prev ? { ...prev, quota: { ...prev.quota, ...patch } } : prev));

  const saveEdit = async () => {
    if (!editing || !editDraft) return;

    const current = quotaOf(editing);
    // The backend stores the quota object it is given, replacing whatever was there,
    // so the payload has to carry every override still on screen — not only the ones
    // the admin just typed into. A blank box is how an override gets removed.
    const quotaPayload: QuotaDraft = {};
    for (const key of QUOTA_KEYS) {
      const value = editDraft.quota[key];
      if (value !== "") quotaPayload[key] = value;
    }
    const quotaChanged = QUOTA_KEYS.some((key) => quotaPayload[key] !== current[key]);

    const patch: UserPatch = {};
    if (editDraft.role !== (editing.role ?? "user")) patch.role = editDraft.role;
    if (editDraft.is_active !== (editing.is_active ?? true)) patch.is_active = editDraft.is_active;
    if ((editDraft.plan_id || "") !== (editing.plan_id ?? "")) {
      // "" means "no package"; an omitted field means "leave it as it is".
      patch.plan_id = editDraft.plan_id || "";
    }
    if (editDraft.password !== "") {
      if (editDraft.password.length < 8) {
        setEditError("Mật khẩu mới cần tối thiểu 8 ký tự.");
        return;
      }
      patch.password = editDraft.password;
    }
    if (quotaChanged) patch.quota = quotaPayload;

    if (Object.keys(patch).length === 0) {
      setEditError("Chưa có thay đổi nào để lưu.");
      return;
    }

    setSavingEdit(true);
    setEditError(null);
    try {
      await patchAdminUser(editing.id, patch);
      const changed: string[] = [];
      if (patch.role) changed.push(patch.role === "admin" ? "nâng lên quản trị viên" : "hạ xuống thành viên");
      if (patch.is_active !== undefined) changed.push(patch.is_active ? "mở khoá tài khoản" : "khoá tài khoản");
      if (patch.plan_id !== undefined) changed.push(patch.plan_id === "" ? "bỏ gói, về mặc định" : `gán gói ${patch.plan_id}`);
      if (patch.password) changed.push("đổi mật khẩu");
      if (patch.quota) changed.push("cập nhật giới hạn riêng");
      closeEdit();
      void users.reload();
      toast.success(`Đã lưu thay đổi cho ${editing.email}`, changed.length > 0 ? `Gồm: ${changed.join(", ")}.` : undefined);
    } catch (err) {
      setEditError(describeError(err));
    } finally {
      setSavingEdit(false);
    }
  };

  const openCreate = () => {
    setCreateDraft(blankCreate());
    setCreateError(null);
    setCreating(true);
  };

  const saveCreate = async () => {
    const email = createDraft.email.trim();
    if (!email) {
      setCreateError("Email là bắt buộc.");
      return;
    }
    if (createDraft.password.length < 8) {
      setCreateError("Mật khẩu cần tối thiểu 8 ký tự.");
      return;
    }

    const payload: NewUser = { email, password: createDraft.password, role: createDraft.role };
    if (createDraft.name.trim()) payload.name = createDraft.name.trim();
    if (createDraft.plan_id) payload.plan_id = createDraft.plan_id;

    setSavingCreate(true);
    setCreateError(null);
    try {
      await createAdminUser(payload);
      setCreating(false);
      setCreateDraft(blankCreate());
      void users.reload();
      toast.success(
        `Đã tạo tài khoản ${email}`,
        payload.plan_id
          ? `Gói ${payload.plan_id} • ${payload.role === "admin" ? "quản trị viên" : "thành viên"}`
          : payload.role === "admin"
            ? "Tài khoản này có quyền quản trị."
            : "Gói mặc định của nền tảng đang áp dụng cho tài khoản này.",
      );
    } catch (err) {
      setCreateError(describeError(err));
    } finally {
      setSavingCreate(false);
    }
  };

  const columns: Array<Column<AdminUser>> = [
    {
      key: "user",
      label: "Người dùng",
      render: (user) => (
        <div className="min-w-0">
          <p className="truncate font-medium text-ink">{user.email}</p>
          <p className="truncate text-[0.72rem] text-faint">{user.name || "—"}</p>
        </div>
      ),
    },
    {
      key: "role",
      label: "Vai trò",
      render: (user) =>
        user.role === "admin" ? (
          <Badge tone="accent" icon={<IconShield size={11} />}>
            Quản trị
          </Badge>
        ) : (
          <Badge tone="neutral">Thành viên</Badge>
        ),
    },
    {
      key: "plan",
      label: "Gói",
      render: (user) => <span className="truncate">{user.plan_name || "—"}</span>,
    },
    {
      key: "sessions",
      label: "Chat",
      render: (user) => (
        <span className="font-mono tabular-nums">{user.sessions_active ?? 0}</span>
      ),
    },
    {
      key: "tokens",
      label: "Token tháng",
      render: (user) => (
        <span className="font-mono tabular-nums">{formatNumber(user.month_tokens ?? 0)}</span>
      ),
    },
    {
      key: "status",
      label: "Trạng thái",
      render: (user) =>
        user.is_active === false ? (
          <Badge tone="danger">Đã khoá</Badge>
        ) : (
          <Badge tone="success">Đang dùng</Badge>
        ),
    },
    {
      key: "actions",
      label: "Thao tác",
      align: "end",
      render: (user) => (
        <span onClick={(event) => event.stopPropagation()}>
          <ToolbarButton onClick={() => openEdit(user)}>Sửa</ToolbarButton>
        </span>
      ),
    },
  ];

  const selectedPlan = editing && editDraft ? allPlans.find((plan) => plan.id === editDraft.plan_id) : undefined;

  return (
    <div className="space-y-4">
      <Panel
        title="Người dùng"
        hint="Tạo tài khoản, đổi quyền, gán gói và đặt giới hạn riêng."
        action={
          <div className="flex items-center gap-1.5">
            <ReloadButton onClick={() => void users.reload()} busy={users.loading} />
            <ToolbarButton tone="accent" onClick={openCreate}>
              <IconPlus size={13} />
              Thêm người dùng
            </ToolbarButton>
          </div>
        }
      >
        <div className="relative mb-3">
          <IconSearch size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-faint" />
          <input
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Tìm theo email hoặc tên"
            aria-label="Tìm theo email hoặc tên"
            className={fieldInput}
          />
        </div>

        {users.error ? <InlineMessage kind="error">{users.error}</InlineMessage> : null}

        {users.loading && !users.data ? (
          <SkeletonList rows={4} />
        ) : rows.length === 0 ? (
          <EmptyState
            icon={<IconUsers size={18} />}
            title={query ? "Không tìm thấy người dùng" : "Chưa có người dùng"}
            description={
              query
                ? "Thử từ khoá khác, hoặc xoá ô tìm kiếm."
                : "Danh sách sẽ hiện sau khi tài khoản đầu tiên đăng nhập."
            }
          />
        ) : (
          <DataTable
            columns={columns}
            rows={rows}
            getKey={(user) => user.id}
            template="1.7fr 0.9fr 1fr 0.6fr 0.9fr 0.9fr auto"
            onRowClick={openEdit}
          />
        )}
      </Panel>

      <FormDrawer
        open={editing !== null && editDraft !== null}
        title={editing?.email ?? ""}
        onClose={closeEdit}
        onSave={() => void saveEdit()}
        saving={savingEdit}
        saveLabel="Lưu thay đổi"
        footer={editError ? <InlineMessage kind="error">{editError}</InlineMessage> : null}
      >
        {editDraft ? (
          <>
            <p className="text-[0.72rem] text-faint">
              Bạn không thể tự hạ quyền hoặc tự khoá chính mình.
            </p>

            <SelectField
              label="Vai trò"
              value={editDraft.role}
              onChange={(value) => setEditDraft({ ...editDraft, role: value as Role })}
              options={ROLE_OPTIONS}
            />

            <SwitchField
              label="Cho phép đăng nhập"
              checked={editDraft.is_active}
              onChange={(checked) => setEditDraft({ ...editDraft, is_active: checked })}
              hint="Khoá tài khoản người dùng, không xoá dữ liệu."
            />

            <SelectField
              label="Gói sử dụng"
              value={editDraft.plan_id}
              onChange={(value) => setEditDraft({ ...editDraft, plan_id: value })}
              options={options}
            />

            {selectedPlan ? (
              <div className="rounded-xl border border-line bg-elevated px-3 py-2.5">
                <p className="mb-1.5 text-xs font-medium text-ink">
                  Giới hạn của gói “{selectedPlan.name}”
                </p>
                <ul className="space-y-1">
                  {PLAN_PREVIEW_KEYS.map((key) => {
                    const value = selectedPlan.limits[key];
                    if (typeof value !== "number") return null;
                    return (
                      <li key={key} className="flex justify-between gap-2 text-[0.72rem]">
                        <span className="text-muted">{limitLabel(key)}</span>
                        <span className="font-mono tabular-nums text-ink">
                          {formatLimitValue(key, value)}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              </div>
            ) : null}

            <TextField
              label="Mật khẩu mới"
              type="password"
              value={editDraft.password}
              onChange={(value) => setEditDraft({ ...editDraft, password: value })}
              hint="Đặt lại mật khẩu — để trống nếu không đổi (tối thiểu 8 ký tự)."
            />

            <div className="space-y-3 rounded-xl border border-line p-3">
              <SectionTitle hint="Để trống: dùng theo gói / nền tảng.">Giới hạn riêng</SectionTitle>
              <NumberField
                label={limitLabel("max_sessions")}
                value={editDraft.quota.max_sessions}
                onChange={(value) => patchQuota({ max_sessions: value })}
                hint="Để trống: dùng theo gói / nền tảng"
              />
              <NumberField
                label={limitLabel("messages_per_hour")}
                value={editDraft.quota.messages_per_hour}
                onChange={(value) => patchQuota({ messages_per_hour: value })}
                hint="Để trống: dùng theo gói / nền tảng"
              />
              <NumberField
                label={limitLabel("monthly_tokens")}
                value={editDraft.quota.monthly_tokens}
                onChange={(value) => patchQuota({ monthly_tokens: value })}
                hint="Để trống: dùng theo gói / nền tảng"
              />
              <NumberField
                label={limitLabel("max_concurrent_sandboxes")}
                value={editDraft.quota.max_concurrent_sandboxes}
                onChange={(value) => patchQuota({ max_concurrent_sandboxes: value })}
                hint="Để trống: dùng theo gói / nền tảng"
              />
              <NumberField
                label={limitLabel("workspace_mb")}
                value={editDraft.quota.workspace_mb}
                onChange={(value) => patchQuota({ workspace_mb: value })}
                unit="MB"
                hint="Để trống: dùng theo gói / nền tảng"
              />
            </div>
          </>
        ) : null}
      </FormDrawer>

      <FormDrawer
        open={creating}
        title="Thêm người dùng"
        onClose={() => setCreating(false)}
        onSave={() => void saveCreate()}
        saving={savingCreate}
        saveLabel="Tạo người dùng"
        footer={createError ? <InlineMessage kind="error">{createError}</InlineMessage> : null}
      >
        <TextField
          label="Email"
          type="email"
          required
          value={createDraft.email}
          onChange={(value) => setCreateDraft({ ...createDraft, email: value })}
          placeholder="user@example.com"
        />
        <TextField
          label="Tên hiển thị"
          value={createDraft.name}
          onChange={(value) => setCreateDraft({ ...createDraft, name: value })}
          hint="Tuỳ chọn — hiển thị trong danh sách."
        />
        <TextField
          label="Mật khẩu"
          type="password"
          required
          value={createDraft.password}
          onChange={(value) => setCreateDraft({ ...createDraft, password: value })}
          hint="Tối thiểu 8 ký tự."
        />
        <SelectField
          label="Vai trò"
          value={createDraft.role}
          onChange={(value) => setCreateDraft({ ...createDraft, role: value as Role })}
          options={ROLE_OPTIONS}
        />
        <SelectField
          label="Gói sử dụng"
          value={createDraft.plan_id}
          onChange={(value) => setCreateDraft({ ...createDraft, plan_id: value })}
          options={options}
        />
      </FormDrawer>
    </div>
  );
}
