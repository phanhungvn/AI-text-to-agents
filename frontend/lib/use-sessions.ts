"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import {
  createSession,
  deleteSession,
  listSessions,
  type SessionInfo,
} from "./api";
import { describeError } from "./format";

function placeholderId(): string {
  return `pending-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
}

export interface SessionListState {
  sessions: SessionInfo[];
  /** When `remaining_seconds` was read; rows subtract elapsed time from here. */
  anchorAt: number;
  loading: boolean;
  error: string | null;
  refresh: () => Promise<void>;
  /** Optimistic "New Chat": shows the row immediately, then reconciles. */
  createOptimistic: (title?: string) => Promise<SessionInfo>;
  remove: (id: string) => Promise<void>;
}

export function useSessionList(pollMs = 30_000): SessionListState {
  const [sessions, setSessions] = useState<SessionInfo[]>([]);
  const [anchorAt, setAnchorAt] = useState(() => Date.now());
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const pending = useRef<Set<string>>(new Set());

  const refresh = useCallback(async () => {
    try {
      const list = await listSessions();
      setSessions((previous) => {
        // Keep optimistic rows that the server has not confirmed yet.
        const kept = previous.filter(
          (item) => pending.current.has(item.id) && !list.some((row) => row.id === item.id),
        );
        return [...kept, ...list];
      });
      setAnchorAt(Date.now());
      setError(null);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    const run = () => {
      if (!cancelled && document.visibilityState === "visible") void refresh();
    };
    run();
    const id = window.setInterval(run, pollMs);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [pollMs, refresh]);

  const createOptimistic = useCallback(async (title?: string) => {
    const id = placeholderId();
    const now = Date.now();
    pending.current.add(id);
    const placeholder: SessionInfo = {
      id,
      title: title?.trim() || "Cuộc trò chuyện mới",
      status: "ACTIVE",
      created_at: new Date(now).toISOString(),
      expires_at: new Date(now + 24 * 3600 * 1000).toISOString(),
      remaining_seconds: 24 * 3600,
      last_used_at: new Date(now).toISOString(),
      sandbox_state: "none",
      message_count: 0,
    };
    setSessions((previous) => [placeholder, ...previous]);
    try {
      const created = await createSession(title);
      pending.current.delete(id);
      setSessions((previous) => {
        const index = previous.findIndex((item) => item.id === id);
        if (index === -1) return [created, ...previous];
        const next = [...previous];
        next[index] = created;
        return next;
      });
      return created;
    } catch (err) {
      pending.current.delete(id);
      setSessions((previous) => previous.filter((item) => item.id !== id));
      throw err;
    }
  }, []);

  const remove = useCallback(async (id: string) => {
    pending.current.delete(id);
    setSessions((previous) => previous.filter((item) => item.id !== id));
    try {
      await deleteSession(id);
    } catch (err) {
      setError(describeError(err));
      void refresh();
    }
  }, [refresh]);

  return { sessions, anchorAt, loading, error, refresh, createOptimistic, remove };
}
