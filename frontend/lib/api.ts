/**
 * Typed client for the Agent Studio API contract (docs/API.md, v1).
 *
 * Every request is same-origin (`/api/*` is rewritten to the internal FastAPI
 * service by next.config.ts) and sends `credentials: "same-origin"` so the
 * httpOnly `studio_session` cookie works. All mutating requests carry
 * `X-CSRF-Token`.
 */

/* ------------------------------------------------------------------ types */

export type Role = "user" | "admin";
export type SessionStatus = "ACTIVE" | "CLOSING" | "EXPIRED" | "DELETED";
export type SandboxState = "none" | "running" | "stopped" | "destroyed";
export type ToolStatus = "ok" | "error" | "denied";
export type StopReason = "final" | "max_steps" | "cancelled" | "error";

export interface User {
  id: string;
  email: string;
  name: string;
  role: Role;
}

/** Sandbox + platform limits. `/auth/me` and `/admin/limits` share this shape. */
export interface Limits {
  memory_mb?: number;
  cpu?: number;
  pids?: number;
  workspace_mb?: number;
  command_timeout_s?: number;
  max_agent_steps?: number;
  max_concurrent_sandboxes?: number;
  max_upload_mb?: number;
  session_ttl_hours?: number;
  [key: string]: number | string | boolean | null | undefined;
}

export interface QuotaPatch {
  max_concurrent_sandboxes?: number;
  workspace_mb?: number;
  messages_per_hour?: number;
}

export interface SessionInfo {
  id: string;
  title: string;
  status: SessionStatus;
  created_at: string;
  expires_at: string;
  remaining_seconds: number;
  last_used_at?: string | null;
  sandbox_state?: SandboxState;
  message_count?: number;
}

export interface Artifact {
  rel_path: string;
  size?: number;
  mime?: string;
}

export interface PolicyDecision {
  decision: "allow" | "deny";
  reason?: string;
}

export interface SandboxStats {
  cpu_pct?: number;
  mem_mb?: number;
  disk_kb?: number;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  created_at: string;
  meta?: MessageMeta;
}

export interface MessageMeta {
  artifacts?: Artifact[];
  steps?: number;
  tool_calls?: PersistedToolCall[];
  error?: { code?: string; message?: string };
  [key: string]: unknown;
}

export interface PersistedToolCall {
  call_id?: string;
  step?: number;
  tool: string;
  arguments?: Record<string, unknown>;
  status?: ToolStatus;
  exit_code?: number;
  stdout?: string;
  stderr?: string;
  duration_ms?: number;
  artifacts?: Artifact[];
  policy?: PolicyDecision;
}

export interface SandboxInfo {
  state: SandboxState;
  limits?: Limits;
  stats?: SandboxStats;
  created_at?: string;
}

export interface SessionDetail {
  session: SessionInfo;
  messages: ChatMessage[];
  sandbox: SandboxInfo;
  remaining_seconds: number;
}

export interface FileEntry {
  rel_path: string;
  size: number;
  mtime?: string;
  type: "file" | "dir";
}

export interface FileList {
  files: FileEntry[];
  used_kb: number;
  quota_kb: number;
}

export interface DownloadToken {
  url: string;
  expires_at: string;
}

export interface MeResponse {
  user: User;
  csrf_token: string;
  limits: Limits;
}

export interface HealthResponse {
  status: string;
  version: string;
  sandbox_runtime: string;
  time: string;
}

export interface UploadedFile {
  rel_path: string;
  size: number;
  mime?: string;
}

/* SSE event variants -------------------------------------------------- */

export interface RunStartedEvent {
  type: "run_started";
  run_id: string;
}
export interface StatusEvent {
  type: "status";
  message: string;
}
export interface AssistantDeltaEvent {
  type: "assistant_delta";
  text: string;
}
export interface ToolCallEvent {
  type: "tool_call";
  call_id: string;
  tool: string;
  arguments?: Record<string, unknown>;
  step?: number;
}
export interface ToolResultEvent {
  type: "tool_result";
  call_id: string;
  tool?: string;
  status: ToolStatus;
  exit_code?: number;
  stdout?: string;
  stderr?: string;
  duration_ms?: number;
  artifacts?: Artifact[];
  policy?: PolicyDecision;
}
export interface SandboxEvent {
  type: "sandbox";
  state: SandboxState;
  stats?: SandboxStats;
}
export interface FinalEvent {
  type: "final";
  message_id: string;
  text: string;
  artifacts?: Artifact[];
  steps?: number;
}
export interface StreamErrorEvent {
  type: "error";
  code: string;
  message: string;
}
export interface DoneEvent {
  type: "done";
  stop_reason: StopReason;
}

export type StreamEvent =
  | RunStartedEvent
  | StatusEvent
  | AssistantDeltaEvent
  | ToolCallEvent
  | ToolResultEvent
  | SandboxEvent
  | FinalEvent
  | StreamErrorEvent
  | DoneEvent;

export type StreamEventType = StreamEvent["type"];

/* Admin --------------------------------------------------------------- */

export interface ServiceStatus {
  name: string;
  status: string;
}

export interface SecurityEvent {
  id: string;
  kind: string;
  user_email?: string;
  detail?: string;
  created_at?: string;
}

export interface CleanupRun {
  id: string;
  sessions_closed?: number;
  sandboxes_destroyed?: number;
  bytes_freed?: number;
  created_at?: string;
}

export interface AdminOverview {
  users_total: number;
  sessions_active: number;
  sessions_expired: number;
  sandboxes_running: number;
  messages_today: number;
  error_rate: number;
  tool_calls_total: number;
  denied_calls_total: number;
  host: {
    cpu_pct?: number;
    mem_used_mb?: number;
    mem_total_mb?: number;
    disk_used_gb?: number;
    disk_total_gb?: number;
  };
  services: ServiceStatus[];
  security_events: SecurityEvent[];
  cleanup_runs: CleanupRun[];
}

export interface AdminUser {
  id: string;
  email: string;
  name?: string;
  role?: Role;
  is_active?: boolean;
  created_at?: string;
  last_used_at?: string | null;
  sessions_active?: number;
  quota?: QuotaPatch;
  [key: string]: unknown;
}

export interface AdminSessionRow extends SessionInfo {
  user_email?: string;
}

export interface AuditEvent {
  id: string;
  kind: string;
  user_email?: string;
  detail?: string;
  created_at?: string;
  [key: string]: unknown;
}

/* ------------------------------------------------------------------ errors */

export type ErrorCode =
  | "unauthenticated"
  | "forbidden"
  | "csrf_failed"
  | "not_found"
  | "session_expired"
  | "too_large"
  | "unsupported_type"
  | "path_not_allowed"
  | "policy_denied"
  | "rate_limited"
  | "capacity_full"
  | "ai_unavailable"
  | "network_error"
  | "invalid_response"
  | "aborted"
  | "unknown";

export class ApiError extends Error {
  readonly code: ErrorCode;
  readonly status: number;
  readonly retryAfter?: number;

  constructor(code: ErrorCode, message: string, status = 0, retryAfter?: number) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

export const SESSION_EXPIRED_MESSAGE =
  "Phiên làm việc đã kết thúc sau 24 giờ. Môi trường tạm thời và các file của phiên đã được xóa.";

export function isApiError(err: unknown): err is ApiError {
  return err instanceof ApiError;
}

export function isSessionExpired(err: unknown): boolean {
  if (!isApiError(err)) return false;
  return err.status === 410 || err.code === "session_expired";
}

/* ------------------------------------------------------------------ csrf */

const CSRF_COOKIE = "studio_csrf";

let cachedCsrf: string | null = null;

/** Called by the auth provider right after `GET /api/auth/me`. */
export function setCsrfToken(token: string | null): void {
  cachedCsrf = token && token.length > 0 ? token : null;
}

/** Fallback read of the non-httpOnly `studio_csrf` cookie. */
export function readCsrfCookie(): string | null {
  if (typeof document === "undefined") return null;
  for (const part of document.cookie.split(";")) {
    const [rawKey, ...rest] = part.trim().split("=");
    if (rawKey === CSRF_COOKIE) {
      const value = rest.join("=");
      try {
        return decodeURIComponent(value);
      } catch {
        return value;
      }
    }
  }
  return null;
}

function csrfHeaderValue(): string | null {
  return cachedCsrf ?? readCsrfCookie();
}

/* ------------------------------------------------------------------ fetch */

type Json = Record<string, unknown>;

function isJsonObject(value: unknown): value is Json {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function errorFromPayload(status: number, payload: unknown): ApiError {
  const errObj = isJsonObject(payload) && isJsonObject(payload.error) ? payload.error : undefined;
  const code = typeof errObj?.code === "string" ? (errObj.code as ErrorCode) : "unknown";
  const message =
    typeof errObj?.message === "string"
      ? (errObj.message as string)
      : typeof payload === "object" && payload !== null && typeof (payload as Json).detail === "string"
        ? ((payload as Json).detail as string)
        : `Yêu cầu thất bại (HTTP ${status}).`;
  const retryAfter =
    typeof payload === "object" && payload !== null ? (payload as Json).retry_after : undefined;
  return new ApiError(
    code,
    message,
    status,
    typeof retryAfter === "number" ? retryAfter : undefined,
  );
}

interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: BodyInit | null;
  headers?: Record<string, string>;
  signal?: AbortSignal;
  /** Set for multipart uploads so the browser can add the boundary. */
  rawBody?: boolean;
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? "GET";
  const mutating = method !== "GET";
  const headers: Record<string, string> = { Accept: "application/json", ...options.headers };

  if (mutating) {
    const token = csrfHeaderValue();
    if (token) headers["X-CSRF-Token"] = token;
  }
  if (options.body != null && !options.rawBody && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }

  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: options.body ?? null,
      credentials: "same-origin",
      signal: options.signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new ApiError("aborted", "Yêu cầu đã bị hủy.", 0);
    }
    throw new ApiError("network_error", "Không thể kết nối tới máy chủ. Vui lòng thử lại.", 0);
  }

  if (response.status === 204) return undefined as T;

  const text = await response.text();
  let payload: unknown = null;
  if (text.length > 0) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
  }

  if (!response.ok) {
    throw errorFromPayload(response.status, payload ?? { raw: text.slice(0, 200) });
  }
  if (payload === null && text.length > 0) {
    throw new ApiError("invalid_response", "Phản hồi không hợp lệ.", response.status);
  }
  return payload as T;
}

/* ------------------------------------------------------------------ helpers */

function toQuery(params: Record<string, string | number | boolean | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === "") continue;
    search.set(key, String(value));
  }
  const qs = search.toString();
  return qs ? `?${qs}` : "";
}

/** Contract is loose about list wrappers; normalise several plausible keys. */
function pickList<T>(body: unknown, keys: string[]): T[] {
  if (Array.isArray(body)) return body as T[];
  if (isJsonObject(body)) {
    for (const key of keys) {
      const value = body[key];
      if (Array.isArray(value)) return value as T[];
    }
  }
  return [];
}

function pickObject(body: unknown, key: string): Json {
  if (isJsonObject(body) && isJsonObject(body[key])) return body[key] as Json;
  return isJsonObject(body) ? body : {};
}

/* ------------------------------------------------------------------ public */

export function getHealth(): Promise<HealthResponse> {
  return request<HealthResponse>("/api/health");
}

/* auth */

export function login(email: string, password: string): Promise<MeResponse | { user: User }> {
  return request("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

export function logout(): Promise<{ ok: boolean }> {
  return request("/api/auth/logout", { method: "POST", body: JSON.stringify({}) });
}

export function getMe(): Promise<MeResponse> {
  return request<MeResponse>("/api/auth/me");
}

/* sessions */

export interface SessionListResponse {
  sessions: SessionInfo[];
}

export async function listSessions(): Promise<SessionInfo[]> {
  const body = await request<unknown>("/api/sessions");
  return pickList<SessionInfo>(body, ["sessions", "items"]);
}

export async function createSession(title?: string): Promise<SessionInfo> {
  const body = await request<unknown>("/api/sessions", {
    method: "POST",
    body: JSON.stringify(title ? { title: title.slice(0, 120) } : {}),
  });
  return pickObject(body, "session") as unknown as SessionInfo;
}

export function getSession(id: string): Promise<SessionDetail> {
  return request<SessionDetail>(`/api/sessions/${encodeURIComponent(id)}`);
}

export function deleteSession(id: string): Promise<{ ok: boolean; closed: boolean }> {
  return request(`/api/sessions/${encodeURIComponent(id)}`, { method: "DELETE" });
}

export function stopSession(id: string): Promise<{ ok: boolean }> {
  return request(`/api/sessions/${encodeURIComponent(id)}/stop`, {
    method: "POST",
    body: JSON.stringify({}),
  });
}

/* files */

export async function listFiles(id: string): Promise<FileList> {
  const body = await request<unknown>(`/api/sessions/${encodeURIComponent(id)}/files`);
  const obj = isJsonObject(body) ? body : {};
  return {
    files: pickList<FileEntry>(obj, ["files", "items"]),
    used_kb: typeof obj.used_kb === "number" ? obj.used_kb : 0,
    quota_kb: typeof obj.quota_kb === "number" ? obj.quota_kb : 0,
  };
}

export function uploadFile(
  id: string,
  file: File,
  relPath?: string,
  signal?: AbortSignal,
): Promise<UploadedFile> {
  const form = new FormData();
  form.append("file", file);
  if (relPath) form.append("rel_path", relPath);
  return request<unknown>(`/api/sessions/${encodeURIComponent(id)}/files`, {
    method: "POST",
    body: form,
    rawBody: true,
    signal,
  }).then((body) => pickObject(body, "file") as unknown as UploadedFile);
}

/** Direct (cookie-authenticated) binary download URL. */
export function fileContentUrl(id: string, path: string): string {
  return `/api/sessions/${encodeURIComponent(id)}/files/content${toQuery({ path })}`;
}

export function getDownloadToken(id: string, path: string): Promise<DownloadToken> {
  return request<DownloadToken>(
    `/api/sessions/${encodeURIComponent(id)}/download-token${toQuery({ path })}`,
  );
}

/**
 * Prefer the short-lived signed download token; fall back to the cookie-auth
 * content endpoint when the token endpoint is unavailable.
 */
export async function resolveDownloadUrl(id: string, path: string): Promise<string> {
  try {
    const token = await getDownloadToken(id, path);
    if (token && typeof token.url === "string" && token.url.length > 0) return token.url;
  } catch {
    /* handled by fallback below */
  }
  return fileContentUrl(id, path);
}

/* sandbox */

export function getSnapshotSandbox(id: string): Promise<SandboxInfo> {
  return request<SandboxInfo>(`/api/sessions/${encodeURIComponent(id)}/sandbox`);
}

/* admin */

export function getAdminOverview(): Promise<AdminOverview> {
  return request<AdminOverview>("/api/admin/overview");
}

export async function listAdminUsers(): Promise<AdminUser[]> {
  const body = await request<unknown>("/api/admin/users");
  return pickList<AdminUser>(body, ["users", "items"]);
}

export async function patchAdminUser(
  id: string,
  patch: { is_active?: boolean; role?: Role; quota?: QuotaPatch },
): Promise<AdminUser> {
  const body = await request<unknown>(`/api/admin/users/${encodeURIComponent(id)}`, {
    method: "PATCH",
    body: JSON.stringify(patch),
  });
  return pickObject(body, "user") as unknown as AdminUser;
}

export async function listAdminSessions(status?: SessionStatus): Promise<AdminSessionRow[]> {
  const body = await request<unknown>(
    `/api/admin/sessions${toQuery({ status: status ?? undefined })}`,
  );
  return pickList<AdminSessionRow>(body, ["sessions", "items"]);
}

export function closeAdminSession(id: string): Promise<{ ok: boolean }> {
  return request(`/api/admin/sessions/${encodeURIComponent(id)}/close`, {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export async function getAdminLimits(): Promise<Limits> {
  const body = await request<unknown>("/api/admin/limits");
  return pickObject(body, "limits") as unknown as Limits;
}

export async function putAdminLimits(limits: Limits): Promise<Limits> {
  const body = await request<unknown>("/api/admin/limits", {
    method: "PUT",
    body: JSON.stringify(limits),
  });
  return pickObject(body, "limits") as unknown as Limits;
}

/** AI provider settings. The API key is write-only — the server never returns it. */
export interface AdminAi {
  base_url: string;
  model: string;
  max_tokens: number;
  temperature: number;
  json_mode: boolean;
  configured: boolean;
  key_present: boolean;
  key_source: string;
  env_base_url: string;
  env_model: string;
  overridden: string[];
  updated_at: string;
}

export interface AiPatch {
  ai_base_url?: string;
  ai_model?: string;
  ai_max_tokens?: number;
  ai_temperature?: number;
  ai_json_mode?: boolean;
  api_key?: string;
}

export interface AiTestResult {
  ok: boolean;
  latency_ms?: number;
  reply?: string;
  message?: string;
}

export async function getAdminAi(): Promise<AdminAi> {
  const body = await request<unknown>("/api/admin/ai");
  return pickObject(body, "ai") as unknown as AdminAi;
}

export async function putAdminAi(patch: AiPatch): Promise<AdminAi> {
  const body = await request<unknown>("/api/admin/ai", { method: "PUT", body: JSON.stringify(patch) });
  return pickObject(body, "ai") as unknown as AdminAi;
}

export function testAdminAi(): Promise<AiTestResult> {
  return request<AiTestResult>("/api/admin/ai/test", { method: "POST", body: JSON.stringify({}) });
}

export async function getAdminAudit(params: {  limit?: number;
  kind?: string;
}): Promise<AuditEvent[]> {
  const body = await request<unknown>(`/api/admin/audit${toQuery(params)}`);
  return pickList<AuditEvent>(body, ["events", "audit", "items"]);
}

/* ------------------------------------------------------------------ SSE */

export interface StreamHandlers {
  onEvent: (event: StreamEvent) => void;
}

/**
 * Send a user message and stream the agent run over SSE.
 *
 * The endpoint is POST, so EventSource cannot be used: we read
 * `response.body` as a ReadableStream, split frames on `\n\n` and parse the
 * `data: {json}` payload of each frame.
 */
export async function streamMessage(
  sessionId: string,
  content: string,
  handlers: StreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const token = csrfHeaderValue();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    Accept: "text/event-stream",
  };
  if (token) headers["X-CSRF-Token"] = token;

  let response: Response;
  try {
    response = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}/messages`, {
      method: "POST",
      headers,
      body: JSON.stringify({ content }),
      credentials: "same-origin",
      signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new ApiError("aborted", "Yêu cầu đã bị hủy.", 0);
    }
    throw new ApiError(
      "network_error",
      "Không thể kết nối tới máy chủ. Vui lòng thử lại.",
      0,
    );
  }

  if (!response.ok) {
    const text = await response.text().catch(() => "");
    let payload: unknown = null;
    if (text) {
      try {
        payload = JSON.parse(text);
      } catch {
        payload = null;
      }
    }
    throw errorFromPayload(response.status, payload ?? { raw: text.slice(0, 200) });
  }

  if (!response.body) {
    throw new ApiError("invalid_response", "Máy chủ không gửi luồng dữ liệu.", response.status);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  const dispatch = (raw: string): void => {
    // A frame may carry several `data:` lines; the payload is one JSON object.
    const lines = raw.split("\n");
    const dataParts: string[] = [];
    for (const line of lines) {
      const trimmed = line.replace(/\r$/, "");
      if (trimmed.startsWith("data:")) {
        dataParts.push(trimmed.slice(5).replace(/^ /, ""));
      }
      // `event:`, `id:`, `retry:` and comment lines (`: ...`) are ignored:
      // the contract carries the discriminator inside the JSON payload.
    }
    if (dataParts.length === 0) return;
    const payload = dataParts.join("\n");
    if (payload === "[DONE]") return;
    let parsed: unknown;
    try {
      parsed = JSON.parse(payload);
    } catch {
      return; // ignore malformed frames rather than killing the run
    }
    if (isJsonObject(parsed) && typeof parsed.type === "string") {
      handlers.onEvent(parsed as unknown as StreamEvent);
    }
  };

  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let index = buffer.indexOf("\n\n");
      while (index !== -1) {
        const frame = buffer.slice(0, index);
        buffer = buffer.slice(index + 2);
        if (frame.trim().length > 0) dispatch(frame);
        index = buffer.indexOf("\n\n");
      }
    }
    buffer += decoder.decode();
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new ApiError("aborted", "Luồng phản hồi đã bị dừng.", response.status);
    }
    throw new ApiError("network_error", "Kết nối tới agent bị gián đoạn.", 0);
  }

  const tail = buffer.replace(/\r$/, "");
  if (tail.trim().length > 0) dispatch(tail);
}
