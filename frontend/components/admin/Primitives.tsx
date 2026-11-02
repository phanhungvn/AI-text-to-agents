"use client";

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import { IconRefresh, IconTrash } from "@/components/Icons";
import { Drawer } from "@/components/ui/Drawer";
import { Skeleton } from "@/components/ui/Skeleton";
import { cn } from "@/lib/utils";

/* ------------------------------------------------------------------ layout */

export function SectionTitle({
  children,
  action,
  hint,
}: {
  children: ReactNode;
  action?: ReactNode;
  hint?: string;
}) {
  return (
    <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
      <div className="space-y-0.5">
        <h2 className="panel-title">{children}</h2>
        {hint ? <p className="text-xs text-muted">{hint}</p> : null}
      </div>
      {action}
    </div>
  );
}

export function Panel({
  title,
  hint,
  action,
  children,
  className,
  bodyClassName,
}: {
  title?: ReactNode;
  hint?: string;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
  bodyClassName?: string;
}) {
  return (
    <section className={cn("card p-4", className)}>
      {title ? (
        <SectionTitle action={action} hint={hint}>
          {title}
        </SectionTitle>
      ) : null}
      <div className={bodyClassName}>{children}</div>
    </section>
  );
}

export function StatCard({
  label,
  value,
  hint,
  tone = "neutral",
  icon,
}: {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
  tone?: "neutral" | "success" | "warning" | "danger" | "accent";
  icon?: ReactNode;
}) {
  const valueColor =
    tone === "danger"
      ? "text-danger"
      : tone === "warning"
        ? "text-warning"
        : tone === "success"
          ? "text-success"
          : tone === "accent"
            ? "text-accent"
            : "text-ink";
  return (
    <div className="card space-y-1.5 p-4">
      <div className="flex items-center justify-between gap-2">
        <p className="panel-title truncate">{label}</p>
        {icon ? <span className="shrink-0 text-faint">{icon}</span> : null}
      </div>
      <p className={cn("font-mono text-xl font-semibold tabular-nums", valueColor)}>{value}</p>
      {hint ? <p className="text-[0.7rem] leading-4 text-faint">{hint}</p> : null}
    </div>
  );
}

export function StatCardSkeleton() {
  return (
    <div className="card space-y-2 p-4">
      <Skeleton className="h-3 w-24" />
      <Skeleton className="h-6 w-16" />
    </div>
  );
}

/* ------------------------------------------------------------------ data table
   One row definition, two shapes: a labelled card on a phone, a real table row
   from the chosen breakpoint up. The grid template is a CSS variable so `md:[...]`
   stays a static class.
------------------------------------------------------------------- */

/** Every class a table shape needs, written out so Tailwind keeps them in the build. */
const TABLE_GRID = {
  md: {
    head: "md:grid",
    row: "md:grid-cols-[var(--cols)] md:items-center md:gap-3 md:px-4 md:py-2.5",
    cell: "md:block",
    cellEnd: "md:text-right",
    cellText: "md:text-[0.82rem]",
    labelHidden: "md:hidden",
  },
  lg: {
    head: "lg:grid",
    row: "lg:grid-cols-[var(--cols)] lg:items-center lg:gap-3 lg:px-4 lg:py-2.5",
    cell: "lg:block",
    cellEnd: "lg:text-right",
    cellText: "lg:text-[0.82rem]",
    labelHidden: "lg:hidden",
  },
  xl: {
    head: "xl:grid",
    row: "xl:grid-cols-[var(--cols)] xl:items-center xl:gap-3 xl:px-4 xl:py-2.5",
    cell: "xl:block",
    cellEnd: "xl:text-right",
    cellText: "xl:text-[0.82rem]",
    labelHidden: "xl:hidden",
  },
} as const;

export interface Column<T> {
  key: string;
  label: string;
  render: (row: T) => ReactNode;
  /** Header/row alignment; pass "end" for the actions column. */
  align?: "start" | "end";
  className?: string;
}

export function DataTable<T>({
  columns,
  rows,
  getKey,
  template,
  onRowClick,
  breakpoint = "md",
}: {
  columns: Array<Column<T>>;
  rows: T[];
  getKey: (row: T) => string;
  /** CSS grid-template-columns for the desktop shape. */
  template: string;
  onRowClick?: (row: T) => void;
  /** Where the row stops being a card; wide tables need "xl". */
  breakpoint?: "md" | "lg" | "xl";
}) {
  const style = { ["--cols"]: template } as React.CSSProperties;
  const grid = TABLE_GRID[breakpoint];
  return (
    <div className="space-y-2">
      <div
        style={style}
        className={cn(
          "hidden gap-3 px-4 text-[0.7rem] font-semibold uppercase tracking-[0.1em] text-faint",
          grid.head,
        )}
      >
        {columns.map((column) => (
          <span key={column.key} className={column.align === "end" ? "text-right" : undefined}>
            {column.label}
          </span>
        ))}
      </div>
      {rows.map((row) => (
        <div
          key={getKey(row)}
          style={style}
          onClick={onRowClick ? () => onRowClick(row) : undefined}
          className={cn(
            "card grid gap-2.5 p-3",
            grid.row,
            onRowClick ? "cursor-pointer transition-colors hover:border-accent/40" : undefined,
          )}
        >
          {columns.map((column) => (
            <div
              key={column.key}
              className={cn(
                "flex min-w-0 items-center justify-between gap-3",
                grid.cell,
                column.align === "end" ? grid.cellEnd : undefined,
                column.className,
              )}
            >
              <span
                className={cn(
                  "shrink-0 text-[0.7rem] uppercase tracking-[0.08em] text-faint",
                  grid.labelHidden,
                )}
              >
                {column.label}
              </span>
              <div className={cn("min-w-0 text-sm", grid.cellText)}>{column.render(row)}</div>
            </div>
          ))}
        </div>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ fields */

export function TextField({
  label,
  value,
  onChange,
  placeholder,
  hint,
  error,
  type = "text",
  disabled,
  maxLength,
  required,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  hint?: ReactNode;
  error?: string | null;
  type?: "text" | "email" | "password" | "url";
  disabled?: boolean;
  maxLength?: number;
  required?: boolean;
}) {
  return (
    <label className="block space-y-1">
      <span className="field-label">
        {label}
        {required ? <span className="text-danger"> *</span> : null}
      </span>
      <input
        type={type}
        value={value}
        disabled={disabled}
        maxLength={maxLength}
        placeholder={placeholder}
        required={required}
        onChange={(event) => onChange(event.target.value)}
        className="w-full rounded-xl border border-line bg-panel px-3.5 py-2.5 text-sm text-ink placeholder:text-faint transition-colors focus:border-accent/60 disabled:cursor-not-allowed disabled:opacity-60"
      />
      {error ? (
        <span className="block text-xs font-medium text-danger">{error}</span>
      ) : hint ? (
        <span className="block text-xs text-muted">{hint}</span>
      ) : null}
    </label>
  );
}

export function TextareaField({
  label,
  value,
  onChange,
  rows = 3,
  maxLength,
  hint,
  placeholder,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  rows?: number;
  maxLength?: number;
  hint?: ReactNode;
  placeholder?: string;
}) {
  return (
    <label className="block space-y-1">
      <span className="field-label">{label}</span>
      <textarea
        value={value}
        rows={rows}
        maxLength={maxLength}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
        className="w-full resize-y rounded-xl border border-line bg-panel px-3.5 py-2.5 text-sm leading-relaxed text-ink placeholder:text-faint focus:border-accent/60"
      />
      {hint ? <span className="block text-xs text-muted">{hint}</span> : null}
    </label>
  );
}

/** A number the backend validates by range — so the range is shown while typing. */
export function NumberField({
  label,
  value,
  onChange,
  min,
  max,
  step,
  unit,
  hint,
  disabled,
}: {
  label: string;
  value: number | "";
  onChange: (value: number | "") => void;
  min?: number;
  max?: number;
  step?: number;
  unit?: string;
  hint?: ReactNode;
  disabled?: boolean;
}) {
  const [text, setText] = useState(value === "" ? "" : String(value));
  // Re-sync when the stored value changes underneath the form (reload, save).
  const stamp = `${label}:${value}`;
  const [lastStamp, setLastStamp] = useState(stamp);
  if (stamp !== lastStamp) {
    setLastStamp(stamp);
    setText(value === "" ? "" : String(value));
  }

  return (
    <label className="block space-y-1">
      <span className="field-label">{label}</span>
      <div className="relative">
        <input
          type="number"
          inputMode="decimal"
          value={text}
          min={min}
          max={max}
          step={step}
          disabled={disabled}
          onChange={(event) => {
            const raw = event.target.value;
            setText(raw);
            if (raw === "") onChange("");
            else {
              const parsed = Number(raw);
              onChange(Number.isFinite(parsed) ? parsed : "");
            }
          }}
          onBlur={() => {
            if (text === "") return;
            const parsed = Number(text);
            if (!Number.isFinite(parsed)) return;
            // The server drops out-of-range keys rather than clamping them, so a value
            // typed past the limit has to be pulled back before it is submitted.
            const clamped = Math.min(Math.max(parsed, min ?? -Infinity), max ?? Infinity);
            if (clamped !== parsed) {
              setText(String(clamped));
              onChange(clamped);
            }
          }}
          className="w-full rounded-xl border border-line bg-panel px-3.5 py-2.5 font-mono text-sm text-ink tabular-nums focus:border-accent/60 disabled:cursor-not-allowed disabled:opacity-60"
        />
        {unit ? (
          <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-xs text-faint">
            {unit}
          </span>
        ) : null}
      </div>
      {hint ? (
        <span className="block text-xs text-muted">{hint}</span>
      ) : min !== undefined && max !== undefined ? (
        <span className="block text-xs text-faint">
          Từ {min} đến {max}
          {unit ? ` ${unit}` : ""}
        </span>
      ) : null}
    </label>
  );
}

export interface Option {
  value: string;
  label: string;
}

export function SelectField({
  label,
  value,
  onChange,
  options,
  hint,
  disabled,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: Option[];
  hint?: ReactNode;
  disabled?: boolean;
}) {
  return (
    <label className="block space-y-1">
      <span className="field-label">{label}</span>
      <select
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
        className="w-full appearance-none rounded-xl border border-line bg-panel px-3.5 py-2.5 text-sm text-ink focus:border-accent/60 disabled:cursor-not-allowed disabled:opacity-60"
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
      {hint ? <span className="block text-xs text-muted">{hint}</span> : null}
    </label>
  );
}

export function SwitchField({
  label,
  checked,
  onChange,
  hint,
  disabled,
}: {
  label: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
  hint?: ReactNode;
  disabled?: boolean;
}) {
  return (
    <div className="flex items-start justify-between gap-3 rounded-xl border border-line bg-elevated px-3 py-2.5">
      <div className="min-w-0 space-y-0.5">
        <p className="text-sm text-ink">{label}</p>
        {hint ? <p className="text-xs text-muted">{hint}</p> : null}
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label={label}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={cn(
          "relative h-6 w-11 shrink-0 rounded-full border transition-colors disabled:opacity-50",
          checked ? "border-accent bg-accent" : "border-line bg-panel",
        )}
      >
        <span
          className={cn("absolute top-0.5 rounded-full bg-white shadow-card transition-[left]")}
          style={{ height: "1.125rem", width: "1.125rem", left: checked ? "1.4rem" : "0.15rem" }}
        />
      </button>
    </div>
  );
}

/* ------------------------------------------------------------------ actions */

const smallButton =
  "inline-flex items-center gap-1.5 rounded-xl border border-line bg-panel px-2.5 py-1.5 text-xs font-medium text-muted transition-colors hover:bg-elevated hover:text-ink disabled:cursor-not-allowed disabled:opacity-50";

export function ToolbarButton({
  children,
  onClick,
  disabled,
  busy,
  tone = "neutral",
  title,
}: {
  children: ReactNode;
  onClick: () => void;
  disabled?: boolean;
  busy?: boolean;
  tone?: "neutral" | "accent" | "danger";
  title?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled || busy}
      title={title}
      className={cn(
        smallButton,
        tone === "accent" && "border-accent/40 bg-accent-soft text-accent-ink hover:bg-accent-soft",
        tone === "danger" && "border-danger/40 text-danger hover:bg-danger/10",
      )}
    >
      {children}
    </button>
  );
}

/** Two-step delete: a dashboard should not destroy a plan or a code with one click. */
export function DeleteButton({
  onConfirm,
  label = "Xoá",
  busy,
}: {
  onConfirm: () => void;
  label?: string;
  busy?: boolean;
}) {
  const [armed, setArmed] = useState(false);

  useEffect(() => {
    if (!armed) return;
    const id = window.setTimeout(() => setArmed(false), 4000);
    return () => window.clearTimeout(id);
  }, [armed]);

  return (
    <button
      type="button"
      disabled={busy}
      onClick={() => {
        if (armed) {
          setArmed(false);
          onConfirm();
        } else setArmed(true);
      }}
      className={cn(
        smallButton,
        armed ? "border-danger/50 bg-danger/10 text-danger" : "hover:border-danger/40 hover:text-danger",
      )}
    >
      <IconTrash size={13} />
      {armed ? "Xác nhận xoá" : label}
    </button>
  );
}

export function ReloadButton({ onClick, busy }: { onClick: () => void; busy?: boolean }) {
  return (
    <ToolbarButton onClick={onClick} disabled={busy} title="Tải lại">
      <IconRefresh size={13} className={busy ? "animate-spin" : undefined} />
      Tải lại
    </ToolbarButton>
  );
}

export function FormDrawer({
  open,
  title,
  onClose,
  onSave,
  saving,
  saveLabel = "Lưu",
  children,
  footer,
  width = "w-[min(30rem,94vw)]",
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  onSave: () => void;
  saving?: boolean;
  saveLabel?: string;
  children: ReactNode;
  footer?: ReactNode;
  width?: string;
}) {
  return (
    <Drawer open={open} onClose={onClose} title={title} width={width}>
      <form
        className="flex h-full flex-col"
        onSubmit={(event) => {
          event.preventDefault();
          onSave();
        }}
      >
        <div className="scroll-slim flex-1 space-y-3.5 overflow-y-auto p-4">{children}</div>
        <div className="space-y-2 border-t border-line p-4">
          {footer}
          <div className="flex gap-2">
            <button
              type="submit"
              disabled={saving}
              className="inline-flex h-10 flex-1 items-center justify-center gap-2 rounded-xl bg-accent px-4 text-sm font-medium text-white hover:bg-accent-ink/90 disabled:opacity-50"
            >
              {saving ? <span aria-hidden="true" className="spinner" /> : null}
              {saveLabel}
            </button>
            <button
              type="button"
              onClick={onClose}
              className="h-10 rounded-xl border border-line px-4 text-sm text-muted hover:bg-elevated hover:text-ink"
            >
              Huỷ
            </button>
          </div>
        </div>
      </form>
    </Drawer>
  );
}

export function InlineMessage({
  kind,
  children,
}: {
  kind: "error" | "success" | "info";
  children: ReactNode;
}) {
  return (
    <p
      role={kind === "error" ? "alert" : "status"}
      className={cn(
        "rounded-xl border px-3 py-2 text-xs",
        kind === "error"
          ? "border-danger/30 bg-danger/5 text-danger"
          : kind === "success"
            ? "border-success/30 bg-success/5 text-success"
            : "border-line bg-elevated text-muted",
      )}
    >
      {children}
    </p>
  );
}

/* ------------------------------------------------------------------ hook */

/** Load once, reload on demand, and let a tab patch its own cached rows after a save. */
export function useAsync<T>(loader: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const load = useCallback(async () => {
    try {
      const value = await loader();
      if (!alive.current) return;
      setData(value);
      setError(null);
    } catch (err) {
      if (alive.current) setError(err instanceof Error ? err.message : "Không tải được dữ liệu.");
    } finally {
      if (alive.current) setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  useEffect(() => {
    void load();
  }, [load]);

  return { data, error, loading, reload: load, setData };
}
