"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import {
  getSession,
  isApiError,
  isSessionExpired,
  listChatModels,
  listFiles,
  getSnapshotSandbox,
  stopSession,
  streamMessage,
  type Artifact,
  type ChatMessage,
  type ChatModel,
  type FileList,
  type MessageMeta,
  type SandboxInfo,
  type SessionInfo,
  type StreamEvent,
  type ToolStatus,
} from "./api";
import { describeError } from "./format";
import { useCountdown } from "./hooks";
import {
  toolItemFromPersisted,
  type StepEntry,
  type ThreadItem,
  type ToolItem,
} from "./workspace-types";

const REFRESH_MS = 20_000;

/** Key the chosen model id is remembered under, so it survives reloads. */
const MODEL_STORAGE_KEY = "studio.model";

/* Module-level catalogue cache: fetch `/api/models` at most once per client
 * session and keep it out of the send/stream hot path. */
let modelsCache: ChatModel[] | null = null;
let modelsPromise: Promise<ChatModel[]> | null = null;

function loadChatModels(): Promise<ChatModel[]> {
  if (modelsCache) return Promise.resolve(modelsCache);
  if (!modelsPromise) {
    modelsPromise = listChatModels()
      .then((list) => {
        modelsCache = list;
        return list;
      })
      .catch(() => {
        // Empty catalogue is indistinguishable from "admin added no model yet":
        // drop the promise so a later mount can retry, but never throw.
        modelsPromise = null;
        return [] as ChatModel[];
      });
  }
  return modelsPromise;
}

/**
 * Validate a stored id against the catalogue. `""` is a real choice ("hệ thống"),
 * so it is kept; a stale/absent id falls back to the default model, else `""`.
 */
function resolveModelId(stored: string | null, models: ChatModel[]): string {
  if (stored !== null) {
    if (stored === "") return "";
    if (models.some((model) => model.id === stored)) return stored;
  }
  const fallback = models.find((model) => model.is_default);
  return fallback ? fallback.id : "";
}

function readStoredModelId(): string | null {
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage.getItem(MODEL_STORAGE_KEY);
  } catch {
    return null;
  }
}

function writeStoredModelId(id: string): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(MODEL_STORAGE_KEY, id);
  } catch {
    /* storage unavailable (private mode) — choice simply is not remembered */
  }
}

export interface WorkspaceState {
  session: SessionInfo | null;
  items: ThreadItem[];
  steps: StepEntry[];
  tasks: ToolItem[];
  sandbox: SandboxInfo | null;
  files: FileList | null;
  loading: boolean;
  loadError: string | null;
  running: boolean;
  expired: boolean;
  filesLoading: boolean;
  filesError: string | null;
  sandboxError: string | null;
  countdown: { remaining: number; label: string; expired: boolean };
  totalSeconds: number;
  models: ChatModel[];
  modelId: string;
  setModelId: (id: string) => void;
  send: (content: string) => void;
  stop: () => void;
  reload: () => void;
  refreshFiles: () => void;
  refreshSandbox: () => void;
}

export function useWorkspace(sessionId: string): WorkspaceState {
  const [session, setSession] = useState<SessionInfo | null>(null);
  const [items, setItems] = useState<ThreadItem[]>([]);
  const [steps, setSteps] = useState<StepEntry[]>([]);
  const [tasks, setTasks] = useState<ToolItem[]>([]);
  const [sandbox, setSandbox] = useState<SandboxInfo | null>(null);
  const [files, setFiles] = useState<FileList | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [expired, setExpired] = useState(false);
  const [filesLoading, setFilesLoading] = useState(false);
  const [filesError, setFilesError] = useState<string | null>(null);
  const [sandboxError, setSandboxError] = useState<string | null>(null);
  const [remainingSeconds, setRemainingSeconds] = useState<number | undefined>(undefined);
  const [models, setModels] = useState<ChatModel[]>(modelsCache ?? []);
  const [modelId, setModelIdState] = useState("");

  const idRef = useRef(0);
  const nextId = useCallback(() => {
    idRef.current += 1;
    return `item-${idRef.current}`;
  }, []);

  const controllerRef = useRef<AbortController | null>(null);
  const streamIdRef = useRef<string | null>(null);
  const statusIdRef = useRef<string | null>(null);
  const stopRequestedRef = useRef(false);
  const expiredRef = useRef(false);
  const runningRef = useRef(false);
  // Latest chosen model, read at send time so `send` stays stable and never
  // streams a stale id.
  const modelIdRef = useRef("");

  const countdown = useCountdown(remainingSeconds);

  useEffect(() => {
    expiredRef.current = expired;
  }, [expired]);

  useEffect(() => {
    runningRef.current = running;
  }, [running]);

  useEffect(() => {
    modelIdRef.current = modelId;
  }, [modelId]);

  // Fetch the model catalogue once per client session (module cache) and
  // resolve the remembered choice against it. Kept out of the send hot path.
  useEffect(() => {
    let active = true;
    void loadChatModels().then((list) => {
      if (!active) return;
      setModels(list);
      setModelIdState(resolveModelId(readStoredModelId(), list));
    });
    return () => {
      active = false;
    };
  }, []);

  const setModelId = useCallback((id: string) => {
    modelIdRef.current = id;
    setModelIdState(id);
    writeStoredModelId(id);
  }, []);

  const markExpired = useCallback(() => {
    if (expiredRef.current) return;
    expiredRef.current = true;
    setExpired(true);
    setRunning(false);
    // Never show stale environment data once the session is gone.
    setFiles(null);
    setFilesError(null);
    setSandbox({ state: "destroyed" });
    setItems((previous) => previous.filter((item) => item.kind !== "status"));
  }, []);

  const refreshFiles = useCallback(async () => {
    if (expiredRef.current) return;
    setFilesLoading(true);
    try {
      const data = await listFiles(sessionId);
      setFiles(data);
      setFilesError(null);
    } catch (err) {
      if (isSessionExpired(err)) markExpired();
      else setFilesError(describeError(err));
    } finally {
      setFilesLoading(false);
    }
  }, [markExpired, sessionId]);

  const refreshSandbox = useCallback(async () => {
    if (expiredRef.current) return;
    try {
      const data = await getSnapshotSandbox(sessionId);
      setSandbox((previous) => ({ ...previous, ...data }));
      setSandboxError(null);
    } catch (err) {
      if (isSessionExpired(err)) markExpired();
      else setSandboxError(describeError(err));
    }
  }, [markExpired, sessionId]);

  /** Re-reads session meta (remaining time, sandbox) without touching the thread. */
  const syncMeta = useCallback(async () => {
    try {
      const detail = await getSession(sessionId);
      setSession(detail.session);
      setRemainingSeconds(detail.remaining_seconds);
      if (detail.sandbox) setSandbox((previous) => ({ ...previous, ...detail.sandbox }));
      if (detail.session.status === "EXPIRED" || detail.session.status === "DELETED") {
        markExpired();
      }
    } catch (err) {
      if (isSessionExpired(err)) markExpired();
    }
  }, [markExpired, sessionId]);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const detail = await getSession(sessionId);
      const messages: ChatMessage[] = detail.messages ?? [];
      setSession(detail.session);
      setItems(
        messages.map((message) => ({
          kind: "message" as const,
          id: message.id,
          message,
        })),
      );
      const historyTasks = messages
        .filter((message) => message.meta?.tool_calls?.length)
        .flatMap((message) => (message.meta?.tool_calls ?? []).map(toolItemFromPersisted))
        .reverse();
      setTasks(historyTasks.slice(0, 30));
      setSandbox(detail.sandbox ?? null);
      setRemainingSeconds(detail.remaining_seconds);
      const done = detail.session.status === "EXPIRED" || detail.session.status === "DELETED";
      if (done) {
        markExpired();
      } else {
        setExpired(false);
        expiredRef.current = false;
        void refreshFiles();
      }
      setLoadError(null);
    } catch (err) {
      if (isSessionExpired(err)) {
        setItems([]);
        markExpired();
      } else if (isApiError(err) && err.status === 404) {
        setLoadError("Không tìm thấy phiên làm việc này.");
      } else {
        setLoadError(describeError(err));
      }
    } finally {
      setLoading(false);
    }
  }, [markExpired, refreshFiles, sessionId]);

  useEffect(() => {
    void load();
  }, [load]);

  // Periodic refresh of sandbox stats + file listing (cheap, keeps panel live).
  useEffect(() => {
    if (expired) return;
    const id = window.setInterval(() => {
      if (document.visibilityState !== "visible") return;
      void refreshFiles();
      if (!runningRef.current) void refreshSandbox();
      void syncMeta();
    }, REFRESH_MS);
    return () => window.clearInterval(id);
  }, [expired, refreshFiles, refreshSandbox, syncMeta]);

  const clearTransient = useCallback(() => {
    statusIdRef.current = null;
    streamIdRef.current = null;
    setItems((previous) => previous.filter((item) => item.kind !== "status"));
  }, []);

  const mergeFileArtifacts = useCallback(
    (artifacts: Artifact[] | undefined) => {
      if (!artifacts || artifacts.length === 0) return;
      void refreshFiles();
    },
    [refreshFiles],
  );

  const handleEvent = useCallback(
    (event: StreamEvent) => {
      switch (event.type) {
        case "run_started":
          break;

        case "status": {
          const previousId = statusIdRef.current;
          const id = previousId ?? nextId();
          statusIdRef.current = id;
          setItems((previous) => {
            const without = previous.filter((item) => item.id !== id);
            return [...without, { kind: "status", id, text: event.message }];
          });
          break;
        }

        case "assistant_delta": {
          const id = streamIdRef.current ?? nextId();
          streamIdRef.current = id;
          setItems((previous) => {
            const index = previous.findIndex((item) => item.id === id);
            if (index === -1) return [...previous, { kind: "stream", id, text: event.text }];
            const next = [...previous];
            const current = next[index];
            next[index] =
              current.kind === "stream"
                ? { ...current, text: current.text + event.text }
                : { kind: "stream", id, text: event.text };
            return next;
          });
          break;
        }

        case "tool_call": {
          streamIdRef.current = null;
          const tool: ToolItem = {
            call_id: event.call_id,
            tool: event.tool,
            step: event.step,
            arguments: event.arguments,
            status: "running",
          };
          const id = nextId();
          setItems((previous) => [...previous, { kind: "tool", id, tool }]);
          setSteps((previous) => {
            if (previous.some((entry) => entry.call_id === event.call_id)) return previous;
            return [
              ...previous,
              { step: event.step ?? previous.length + 1, tool: event.tool, status: "running", call_id: event.call_id },
            ];
          });
          setTasks((previous) => [tool, ...previous.filter((item) => item.call_id !== event.call_id)].slice(0, 30));
          break;
        }

        case "tool_result": {
          // Update the matching card in place (by call_id).
          setItems((previous) => {
            const index = previous.findIndex(
              (item) => item.kind === "tool" && item.tool.call_id === event.call_id,
            );
            if (index === -1) {
              const tool: ToolItem = {
                call_id: event.call_id,
                tool: event.tool ?? "tool",
                status: event.status,
                exit_code: event.exit_code,
                stdout: event.stdout,
                stderr: event.stderr,
                duration_ms: event.duration_ms,
                artifacts: event.artifacts,
                policy: event.policy,
              };
              return [...previous, { kind: "tool", id: nextId(), tool }];
            }
            const next = [...previous];
            const current = next[index];
            if (current.kind !== "tool") return previous;
            next[index] = {
              ...current,
              tool: {
                ...current.tool,
                status: event.status,
                exit_code: event.exit_code,
                stdout: event.stdout,
                stderr: event.stderr,
                duration_ms: event.duration_ms,
                artifacts: event.artifacts,
                policy: event.policy,
              },
            };
            return next;
          });

          setSteps((previous) =>
            previous.map((entry) =>
              entry.call_id === event.call_id
                ? { ...entry, status: event.status as ToolStatus }
                : entry,
            ),
          );

          setTasks((previous) => {
            const existing = previous.find((item) => item.call_id === event.call_id);
            const merged: ToolItem = {
              call_id: event.call_id,
              tool: event.tool ?? existing?.tool ?? "tool",
              step: existing?.step,
              arguments: existing?.arguments,
              status: event.status,
              exit_code: event.exit_code,
              stdout: event.stdout,
              stderr: event.stderr,
              duration_ms: event.duration_ms,
              artifacts: event.artifacts,
              policy: event.policy,
            };
            return [merged, ...previous.filter((item) => item.call_id !== event.call_id)].slice(0, 30);
          });

          mergeFileArtifacts(event.artifacts);
          break;
        }

        case "sandbox":
          setSandbox((previous) => ({
            ...previous,
            state: event.state,
            stats: { ...previous?.stats, ...event.stats },
          }));
          break;

        case "final": {
          const id = streamIdRef.current;
          const meta: MessageMeta = {};
          if (event.artifacts && event.artifacts.length > 0) meta.artifacts = event.artifacts;
          if (typeof event.steps === "number") meta.steps = event.steps;
          if (typeof event.model === "string" && event.model.length > 0) meta.model = event.model;
          if (typeof event.tokens === "number") meta.tokens = event.tokens;
          if (typeof event.tokens_estimated === "boolean") {
            meta.tokens_estimated = event.tokens_estimated;
          }
          const message: ChatMessage = {
            id: event.message_id,
            role: "assistant",
            content: event.text,
            created_at: new Date().toISOString(),
            meta: Object.keys(meta).length > 0 ? meta : undefined,
          };
          setItems((previous) => {
            const without =
              id === null
                ? previous
                : previous.filter((item) => !(item.kind === "stream" && item.id === id));
            return [...without, { kind: "message", id: `msg-${event.message_id}`, message }];
          });
          streamIdRef.current = null;
          setSession((previous) =>
            previous ? { ...previous, message_count: (previous.message_count ?? 0) + 1 } : previous,
          );
          mergeFileArtifacts(event.artifacts);
          break;
        }

        case "error":
          setItems((previous) => [
            ...previous,
            { kind: "error", id: nextId(), code: event.code, message: event.message },
          ]);
          break;

        case "done":
          clearTransient();
          void refreshFiles();
          void syncMeta();
          break;
      }
    },
    [clearTransient, mergeFileArtifacts, nextId, refreshFiles, syncMeta],
  );

  const send = useCallback(
    (content: string) => {
      if (runningRef.current || expiredRef.current) return;
      const trimmed = content.trim();
      if (trimmed.length === 0) return;

      const message: ChatMessage = {
        id: `local-${Date.now()}`,
        role: "user",
        content: trimmed,
        created_at: new Date().toISOString(),
      };
      setItems((previous) => [...previous, { kind: "message", id: nextId(), message }]);
      setSteps([]);
      setRunning(true);
      runningRef.current = true;
      stopRequestedRef.current = false;
      streamIdRef.current = null;

      const controller = new AbortController();
      controllerRef.current = controller;

      void (async () => {
        try {
          await streamMessage(
            sessionId,
            trimmed,
            { onEvent: handleEvent },
            controller.signal,
            modelIdRef.current,
          );
        } catch (err) {
          if (isSessionExpired(err)) {
            markExpired();
          } else if (isApiError(err) && err.code === "aborted") {
            if (!stopRequestedRef.current) {
              setItems((previous) => [
                ...previous,
                { kind: "error", id: nextId(), code: "aborted", message: describeError(err) },
              ]);
            }
          } else {
            setItems((previous) => [
              ...previous,
              {
                kind: "error",
                id: nextId(),
                code: isApiError(err) ? err.code : "unknown",
                message: describeError(err),
              },
            ]);
          }
          void syncMeta();
        } finally {
          controllerRef.current = null;
          clearTransient();
          setRunning(false);
          runningRef.current = false;
        }
      })();
    },
    [clearTransient, handleEvent, markExpired, nextId, sessionId, syncMeta],
  );

  const stop = useCallback(() => {
    stopRequestedRef.current = true;
    void stopSession(sessionId).catch((err) => {
      if (!isSessionExpired(err)) {
        setItems((previous) => [
          ...previous,
          { kind: "error", id: nextId(), code: isApiError(err) ? err.code : "unknown", message: describeError(err) },
        ]);
      }
    });
    controllerRef.current?.abort();
  }, [nextId, sessionId]);

  // Countdown reaching zero ends the session locally (no extra request).
  useEffect(() => {
    if (countdown.expired && !loading && session) markExpired();
  }, [countdown.expired, loading, markExpired, session]);

  const totalSeconds = (() => {
    if (!session) return countdown.remaining;
    const created = new Date(session.created_at).getTime();
    const expires = new Date(session.expires_at).getTime();
    if (Number.isFinite(created) && Number.isFinite(expires) && expires > created) {
      return Math.round((expires - created) / 1000);
    }
    return 24 * 3600;
  })();

  return {
    session,
    items,
    steps,
    tasks,
    sandbox,
    files,
    loading,
    loadError,
    running,
    expired,
    filesLoading,
    filesError,
    sandboxError,
    countdown: { remaining: countdown.remaining, label: countdown.label, expired: countdown.expired },
    totalSeconds,
    models,
    modelId,
    setModelId,
    send,
    stop,
    reload: () => void load(),
    refreshFiles: () => void refreshFiles(),
    refreshSandbox: () => void refreshSandbox(),
  };
}
