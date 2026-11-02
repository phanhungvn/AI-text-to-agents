import type {
  Artifact,
  ChatMessage,
  PersistedToolCall,
  PolicyDecision,
  ToolStatus,
} from "./api";

/** Tool run as tracked live in the thread (matches an SSE `call_id`). */
export interface ToolItem {
  call_id: string;
  tool: string;
  step?: number;
  arguments?: Record<string, unknown>;
  status: ToolItemStatus;
  exit_code?: number;
  stdout?: string;
  stderr?: string;
  duration_ms?: number;
  artifacts?: Artifact[];
  policy?: PolicyDecision;
}

export type ToolItemStatus = ToolStatus | "running";

/**
 * Download chips need `rel_path`, `size` and `mime`. Messages written before the API
 * stored that shape only carry the path, so read both: an undefined `rel_path` reaches
 * `split("/")` and the chip silently stops downloading.
 */
export function artifactsOf(value: unknown): Artifact[] {
  if (!Array.isArray(value)) return [];
  return value
    .map((entry) => (typeof entry === "string" ? { rel_path: entry } : entry))
    .filter(
      (entry): entry is Artifact =>
        !!entry && typeof entry.rel_path === "string" && entry.rel_path.length > 0,
    );
}

export function toolItemFromPersisted(call: PersistedToolCall, index: number): ToolItem {
  return {
    call_id: call.call_id ?? `history-${index}`,
    tool: call.tool,
    step: call.step,
    arguments: call.arguments,
    status: call.status ?? "ok",
    exit_code: call.exit_code,
    stdout: call.stdout,
    stderr: call.stderr,
    duration_ms: call.duration_ms,
    artifacts: artifactsOf(call.artifacts),
    policy: call.policy,
  };
}

/** One entry of the rendered conversation thread. */
export type ThreadItem =
  | { kind: "message"; id: string; message: ChatMessage }
  | { kind: "tool"; id: string; tool: ToolItem }
  | { kind: "status"; id: string; text: string }
  | { kind: "stream"; id: string; text: string }
  | { kind: "error"; id: string; code: string; message: string };

export interface StepEntry {
  step: number;
  tool: string;
  status: ToolItemStatus;
  call_id: string;
}
