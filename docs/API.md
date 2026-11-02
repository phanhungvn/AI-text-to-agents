# Agent Studio — API contract (v1)

Tất cả endpoint ở cùng origin, frontend proxy `/api/*` sang backend.
Mọi response là JSON trừ khi ghi khác. Lỗi: `{ "error": { "code": "...", "message": "..." } }` với HTTP status tương ứng.

## Auth model

- Cookie `studio_session` (httpOnly, SameSite=Lax, path=/) chứa JWT HS256: `{sub: user_id, role, exp}`.
- Cookie `studio_csrf` (không httpOnly) chứa token CSRF. Mọi request mutating (POST/PUT/PATCH/DELETE) phải gửi header `X-CSRF-Token` khớp cookie → sai/thiếu = 403 `csrf_failed`.
- Vai trò: `user`, `admin`.

## Public

### GET /api/health
`{ "status": "ok", "version": "1.0.0", "sandbox_runtime": "runsc", "time": "ISO8601" }`

### POST /api/auth/login
Request `{ "email": "...", "password": "..." }`
200 → `{ "user": { "id", "email", "name", "role" } }`, set 2 cookie.
401 `invalid_credentials` · 429 `rate_limited` `{ "retry_after": seconds }` · 403 `account_disabled`

### POST /api/auth/logout → `{ "ok": true }`, xoá cookie.

### GET /api/auth/me
200 → `{ "user": { "id", "email", "name", "role" }, "csrf_token": "...", "limits": { ... } }`
401 `unauthenticated`

## Sessions

### GET /api/sessions
200 → `{ "sessions": [ { "id", "title", "status": "ACTIVE|CLOSING|EXPIRED|DELETED", "created_at", "expires_at", "remaining_seconds", "last_used_at", "sandbox_state": "none|running|stopped", "message_count" } ] }`
Sắp xếp mới nhất trước. Chỉ session của chính user.

### POST /api/sessions
Request `{ "title"?: string }` (max 120 ký tự)
201 → `{ "session": { ...như trên } }`

### GET /api/sessions/{id}
200 → `{ "session": {...}, "messages": [ { "id", "role": "user|assistant|system", "content", "created_at", "meta": {...} } ], "sandbox": { "state", "limits", "stats" }, "remaining_seconds": int }`
404 `not_found` · 410 `session_expired`

### DELETE /api/sessions/{id} → `{ "ok": true, "closed": true }` (huỷ ngay: sandbox + file + lịch sử).

### POST /api/sessions/{id}/messages — **SSE**
Request `{ "content": string }` (max 32000 ký tự).
Response `text/event-stream`, mỗi event là một dòng `data: {json}\n\n`. Các loại event:

```
{ "type": "run_started", "run_id": "..." }
{ "type": "status", "message": "Đang phân tích yêu cầu..." }
{ "type": "assistant_delta", "text": "..." }
{ "type": "tool_call", "call_id": "...", "tool": "create_word", "arguments": { ... }, "step": 1 }
{ "type": "tool_result", "call_id": "...", "tool": "create_word", "status": "ok|error|denied",
  "exit_code": 0, "stdout": "512 ký tự cuối", "stderr": "...", "duration_ms": 120,
  "artifacts": [ { "rel_path": "outputs/report.docx", "size": 20480, "mime": "..." } ],
  "policy": { "decision": "allow|deny", "reason": "..." } }
{ "type": "sandbox", "state": "running", "stats": { "cpu_pct": 12.5, "mem_mb": 180, "disk_kb": 4096 } }
{ "type": "final", "message_id": "...", "text": "Nội dung trả lời cuối", "artifacts": [ ... ], "steps": 3 }
{ "type": "error", "code": "ai_unavailable|policy_denied|max_steps|...", "message": "..." }
{ "type": "done", "stop_reason": "final|max_steps|cancelled|error" }
```

### POST /api/sessions/{id}/stop → `{ "ok": true }` (dừng agent + kill lệnh đang chạy).

## Files

### POST /api/sessions/{id}/files  (multipart/form-data, field `file`, optional form field `rel_path`)
201 → `{ "file": { "rel_path": "inputs/name.ext", "size": 123, "mime": "..." } }`
413 `too_large` (>25MB) · 415 `unsupported_type` · 409 `workspace_full`

### GET /api/sessions/{id}/files
200 → `{ "files": [ { "rel_path", "size", "mtime", "type": "file|dir" } ], "used_kb": int, "quota_kb": int }`

### GET /api/sessions/{id}/files/content?path=outputs/report.docx
Response là binary + `Content-Disposition: attachment`. 403 `path_not_allowed` · 404 `not_found` · 410 `session_expired`

### GET /api/sessions/{id}/download-token?path=... → `{ "url": "/api/dl/{token}", "expires_at": "..." }`
### GET /api/dl/{token} → binary (token ký, hết hạn theo session).

## Sandbox

### GET /api/sessions/{id}/sandbox
200 → `{ "state": "none|running|stopped|destroyed", "limits": { "memory_mb", "cpu", "pids", "workspace_mb", "command_timeout_s", "max_agent_steps", "max_concurrent_sandboxes", "max_upload_mb", "session_ttl_hours" }, "stats": { "cpu_pct", "mem_mb", "disk_kb" }, "created_at", "expires_at", "remaining_seconds" }`
Không trả `sandbox_id`, uid hay đường dẫn host: người dùng chỉ cần trạng thái và định mức.

## Admin (chỉ role admin)

### GET /api/admin/overview
```
{ "users_total", "sessions_active", "sessions_expired", "sandboxes_running",
  "messages_today", "error_rate", "tool_calls_total", "denied_calls_total",
  "host": { "cpu_pct", "mem_used_mb", "mem_total_mb", "disk_used_gb", "disk_total_gb" },
  "services": [ { "name", "status" } ],
  "security_events": [ { "id", "kind", "user_email", "detail", "created_at" } ],
  "cleanup_runs": [ { "id", "sessions_closed", "sandboxes_destroyed", "bytes_freed", "created_at" } ],
  "ai": { ... xem GET /api/admin/ai } }
```

### GET /api/admin/users · PATCH /api/admin/users/{id} `{ "is_active"?: bool, "role"?: "user|admin", "quota"?: { "max_concurrent_sandboxes", "workspace_mb", "messages_per_hour" } }`
### GET /api/admin/sessions?status=ACTIVE · POST /api/admin/sessions/{id}/close
### GET /api/admin/limits · PUT /api/admin/limits `{ "memory_mb", "cpu", "pids", "workspace_mb", "command_timeout_s", "max_agent_steps", "max_concurrent_sandboxes", "max_upload_mb", "session_ttl_hours" }`
### GET /api/admin/audit?limit=100&kind=...

### GET /api/admin/ai
```
{ "ai": { "base_url", "model", "max_tokens", "temperature", "json_mode",
          "configured", "key_present", "key_source",
          "env_base_url", "env_model", "overridden", "updated_at" } }
```
`key_source` là `"database"` hay `"environment"`. Endpoint không bao giờ trả `api_key`, kể cả với admin.

### PUT /api/admin/ai `{ "ai_base_url"?, "ai_model"?, "ai_max_tokens"?, "ai_temperature"?, "ai_json_mode"?, "api_key"? }`
Gửi trường nào đổi trường nào; các trường còn lại giữ nguyên. Giá trị không hợp lệ trả 400 `bad_ai_value` kèm lý do tiếng Việt:
- `ai_base_url`: phải là http/https, không userinfo (`user:pass@`), không query/fragment, không chặn các địa chỉ metadata (`169.254.169.254`, `metadata.google.internal`) để chống SSRF.
- `ai_max_tokens` 256–32000, `ai_temperature` 0–2, `ai_model` không rỗng và ≤160 ký tự.
- `api_key` chỉ ghi một chiều: gửi chuỗi mới để thay, gửi `""` để xoá và quay lại dùng biến môi trường.

### POST /api/admin/ai/test
Gửi một completion ngắn tới đúng cấu hình đang lưu (kèm `api_key` nếu có) để kiểm tra kết nối.
200 → `{ "ok": true, "latency_ms", "reply" }` hoặc `{ "ok": false, "message" }`. Kết quả được ghi audit `admin_ai_tested`, nội dung ghi nhớ không chứa khoá.

## Quy ước lỗi

| code | HTTP |
|---|---|
| `unauthenticated` | 401 |
| `forbidden` | 403 |
| `csrf_failed` | 403 |
| `not_found` | 404 |
| `session_expired` | 410 |
| `too_large` | 413 |
| `unsupported_type` | 415 |
| `path_not_allowed` | 403 |
| `policy_denied` | 400 |
| `rate_limited` | 429 |
| `capacity_full` | 503 |
| `ai_unavailable` | 502 |

## Ràng buộc UI phải thể hiện

- Countdown thời gian còn lại của session (từ `remaining_seconds`), cập nhật mỗi giây.
- Khi session hết hạn: ẩn ô nhập, hiện đúng dòng "Phiên làm việc đã kết thúc sau 24 giờ. Môi trường tạm thời và các file của phiên đã được xóa." + nút tạo phiên mới.
- Tool card hiển thị tên tool, tham số rút gọn, trạng thái (đang chạy/thành công/lỗi/bị từ chối), stdout/stderr cuộn được, nút tải file cho từng artifact.
- Nút Stop agent luôn hiện khi run đang chạy.
- Không hiển thị sandbox id thật, đường dẫn host, env, hay bất kỳ secret nào.
