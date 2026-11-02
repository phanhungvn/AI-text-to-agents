"use client";

import { useCallback, useEffect, useState } from "react";

import { IconList, IconRefresh } from "@/components/Icons";
import { SectionTitle } from "@/components/admin/Primitives";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { EmptyState, ErrorState } from "@/components/ui/EmptyState";
import { SkeletonList } from "@/components/ui/Skeleton";
import { getAdminAudit, type AuditEvent } from "@/lib/api";
import {
  auditDetailText,
  auditKindLabel,
  describeError,
  formatDateTime,
  formatRelativeTime,
} from "@/lib/format";

/** Detail is a JSON object on the wire, so it has to be flattened before it is rendered. */
function AuditRow({ event }: { event: AuditEvent }) {
  const detail = auditDetailText(event.detail);
  return (
    <li className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-3.5 py-2.5 text-xs">
      <Badge tone="neutral" className="shrink-0" title={event.kind}>
        {auditKindLabel(event.kind)}
      </Badge>
      <span className="min-w-0 flex-1 truncate text-muted" title={detail}>
        {event.user_email ? `${event.user_email} · ` : ""}
        {detail}
      </span>
      <span
        className="shrink-0 font-mono text-[0.68rem] text-faint"
        title={formatDateTime(event.created_at)}
      >
        {formatRelativeTime(event.created_at)}
      </span>
    </li>
  );
}

export function AuditTab() {
  const [limit, setLimit] = useState(100);
  const [kind, setKind] = useState("");
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const list = await getAdminAudit({ limit, kind: kind.trim() || undefined });
      setEvents(list);
      setError(null);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, [kind, limit]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <section aria-label="Nhật ký kiểm toán" className="space-y-3">
      <SectionTitle
        action={
          <div className="flex flex-wrap items-center gap-2">
            <label className="inline-flex items-center gap-2 text-xs text-muted">
              Loại sự kiện
              <input
                value={kind}
                onChange={(event) => setKind(event.target.value)}
                placeholder="ví dụ: login_failed"
                className="rounded-xl border border-line bg-panel px-2.5 py-1.5 text-xs"
              />
            </label>
            <label className="inline-flex items-center gap-2 text-xs text-muted">
              Giới hạn
              <select
                value={String(limit)}
                onChange={(event) => setLimit(Number(event.target.value))}
                className="rounded-xl border border-line bg-panel px-2.5 py-1.5 text-xs"
              >
                {[50, 100, 200, 500].map((value) => (
                  <option key={value} value={value}>
                    {value}
                  </option>
                ))}
              </select>
            </label>
            <Button variant="ghost" size="sm" onClick={() => void load()} aria-label="Tải lại nhật ký">
              <IconRefresh size={14} />
              Tải lại
            </Button>
          </div>
        }
      >
        Nhật ký kiểm toán
      </SectionTitle>

      {error ? <ErrorState message={error} onRetry={() => void load()} /> : null}

      {loading ? (
        <SkeletonList rows={5} />
      ) : events.length === 0 ? (
        <EmptyState
          icon={<IconList size={18} />}
          title="Không có bản ghi nào"
          description="Nhật ký kiểm toán sẽ hiển thị các sự kiện đăng nhập, chính sách và vận hành."
        />
      ) : (
        <ul className="card divide-y divide-line">
          {events.map((event, index) => (
            <AuditRow key={`${event.id}-${index}`} event={event} />
          ))}
        </ul>
      )}
    </section>
  );
}
