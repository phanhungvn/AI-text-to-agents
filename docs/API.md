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
  "messages_today", "error_rate", "tool_calls_total", "denied_calls_total", "tokens_today",
  "plans_active", "models_active",
  "sandbox": { "runtime", "runtime_available", "cap" },
  "host": { "cpu_count", "mem_used_mb", "mem_total_mb", "mem_available_mb",
            "disk_used_gb", "disk_total_gb", "disk_free_gb" },
  "services": [ { "name", "status" } ],
  "security_events": [ { "id", "kind", "user_id", "session_id", "detail", "created_at" } ],
  "cleanup_runs": [ { "id", "sessions_closed", "sandboxes_destroyed", "bytes_freed", "error", "created_at" } ],
  "limits": { ... định mức đang áp dụng cho nền tảng },
  "ai": { ... xem GET /api/admin/ai } }
```
`detail` là một object JSON, không phải chuỗi: giao diện tự flattening trước khi hiển thị.

### GET /api/admin/users · POST /api/admin/users · PATCH /api/admin/users/{id}
`POST` tạo tài khoản (không có đăng ký mở): `{ "email", "password", "role"?, "name"?, "plan_id"? }`.
`PATCH` nhận `{ "is_active"?, "role"?, "quota"?, "plan_id"?, "password"? }`; mỗi trường bỏ trống giữ nguyên giá trị cũ, riêng `plan_id: ""` là xoá gói và `quota` là thay toàn bộ object (gửi `{}` để xoá mọi ghi đè của tài khoản).
Không cho tự hạ quyền, tự khoá hoặc tự đổi mật khẩu chính mình: 400 `self_demotion`, `self_disable`, `self_password`.

### GET /api/admin/sessions?status=ACTIVE · POST /api/admin/sessions/{id}/close
### GET /api/admin/limits · PUT /api/admin/limits
`GET` trả `{ "limits": định mức hiệu dụng, "platform": giá trị lưu trên hàng nền tảng, "schema": [{ "key", "label", "min", "max", "unit", "sandbox" }] }`.
`PUT` đổi `{ "memory_mb", "cpu", "pids", "workspace_mb", "command_timeout_s", "max_agent_steps", "max_concurrent_sandboxes", "max_upload_mb", "session_ttl_hours", "max_sessions", "messages_per_hour", "monthly_tokens" }`: gửi trường nào đổi trường đó, các trường còn lại giữ nguyên; ngoài khoảng cho phép trả 400 `bad_limit` kèm nhãn tiếng Việt, không tự kẹp giá trị.

### GET /api/admin/stats?days=14
Chuỗi ngày cho biểu đồ trang chủ: `{ "days", "since", "series": [{ "day", "sessions", "messages", "user_messages", "tool_calls", "denials", "errors", "tokens" }], "totals": { ... }, "top_tools": [{ "tool", "calls", "denied" }], "top_users": [{ "user_id", "email", "tokens" }] }`.
`days` được kẹp 2–90; những ngày không có hoạt động vẫn có trong `series` để biểu đồ không tự cắt điểm.

### GET /api/admin/metrics
Số liệu host cho cuối terminal log: `{ "ok", "cpu": { "percent", "cores", "load_1m" }, "memory": { "total_mb", "available_mb", "used_mb", "percent" }, "disk", "sandboxes": { "running", "total", "cap", "runtime", "runtime_available" }, "services": [...] }`.
Backend không có `/proc` và không có docker socket: mọi con số lấy từ Sandbox Manager, nên trang quản trị không cần shell trên host.

### GET /api/admin/logs?limit=200&level=ERROR
300 dòng mới nhất (trả về theo thứ tự cũ → mới) `{ "lines": [{ "t", "lv", "proc", "src", "msg" }] }`; `level` phải là `DEBUG|INFO|WARNING|ERROR`, sai trả 400 `bad_level`.

### GET /api/admin/logs/stream
Luồng SSE: phát lại bộ đệm rồi đẩy dòng mới. Route này xác thực bằng cookie phiên (EventSource không gửi được header) và chỉ đọc nên không cần CSRF.

### GET /api/admin/audit?limit=100&kind=...

## Gói, mã giảm giá, giao diện và model

Tất cả các route sau chỉ admin; thân lỗi có `code` để giao diện rẽ nhánh mà không cần đọc chuỗi.

### GET /api/admin/plans
`{ "plans": [{ ...plan, "users": số tài khoản đang dùng gói }], "periods": [{ "value", "label" }], "limit_schema": [{ "key", "label", "min", "max", "unit", "sandbox" }] }`.
Plan chỉ được đặt các giới hạn nền tảng đã biết cách áp dụng; key lạ hoặc ngoài khoảng trả 400 `bad_plan_value`.

### POST /api/admin/plans · PUT /api/admin/plans/{id} · DELETE /api/admin/plans/{id}
`POST` `{ "code", "name"?, "description"?, "period", "price", "limits"?, "is_active"? }` (code được lưu chữ thường). Trùng code trả 409 `plan_exists`.
`DELETE` từ chối 409 `plan_in_use` kèm số `users` khi còn tài khoản dùng gói — phải chuyển họ đi trước, không xoá âm thầm.

### GET /api/admin/coupons
`{ "coupons": [{ ...coupon, "plan_code": mã gói áp dụng }], "plans": [...], "kinds": ["percent", "amount"] }`.

### POST /api/admin/coupons · PUT /api/admin/coupons/{id} · DELETE /api/admin/coupons/{id}
`{ "code", "kind", "value", "plan_id"?, "min_amount"?, "max_uses"?, "starts_at"?, "ends_at"?, "is_active"?, "note"? }`. Code lưu in hoa, 3–64 ký tự. Ngày giờ chấp nhận `YYYY-MM-DD`, `...T%H:%M`, `...T%H:%M:%S`.
`PUT` là cập nhật một phần: bỏ trống hoặc `null` thì giữ nguyên, riêng `""` ở `plan_id`, `starts_at`, `ends_at` là xoá ràng buộc. Sai trả 400 `bad_coupon_value`, gói không tồn tại trả 404 `plan_not_found`.

### POST /api/admin/coupons/quote `{ "plan_code", "coupon_code"? }`
`{ "plan", "coupon", "discount", "final_price", "reason" }` — giá của một gói khi áp một mã, để admin báo giá cho khách.
Mã không dùng được trả 400 kèm `coupon_inactive`, `coupon_not_started`, `coupon_expired`, `coupon_used_up`, `coupon_plan_mismatch` hoặc `coupon_min_amount`; giảm tiền không bao giờ kéo giá xuống dưới 0.

### GET /api/admin/site · PUT /api/admin/site
`{ "site_title", "site_tagline", "announcement_enabled", "announcement_text", "announcement_level", "announcement_dismiss_hours", "footer_text", "footer_links", "support_email", "theme_default" }`.
`announcement_dismiss_hours` 1–720; bật thông báo mà để trống nội dung thì hệ thống tự tắt. Liên kết chân trang chỉ nhận `/…` nội bộ, `https://` và `mailto:`; `//host`, `/\host`, `javascript:` và `http://` bị từ chối 400 `bad_site_value`.

### GET /api/site (không cần đăng nhập)
Khách xem trước header, footer và banner thông báo trước khi đăng nhập; đây là dữ liệu công khai nên không bao giờ chứa secret.

### GET /api/admin/models · POST · PUT /models/{id} · DELETE /models/{id} · POST /models/{id}/test
`GET` trả `{ "models": [...], "tiers": [{ "value", "label" }], "global": cấu hình AI chung }`. Model có `name`, `model`, `base_url`, `tier` (`tiet-kiem|can-bang|manh-nhat`), `max_tokens`, `temperature`, `json_mode`, `is_default`, `is_active`, `note`.
`api_key` chỉ ghi một chiều: response có `key_present` (bool) chứ không có khoá, kể cả với admin; `""` là xoá để quay lại cấu hình chung. Trùng tên trả 409 `model_exists`; tier sai trả 400 `bad_model_value`.
`is_default` luôn có đúng một hàng; đánh dấu hàng thứ hai sẽ tắt hàng cũ.

### GET /api/models (người dùng đã đăng nhập)
Danh sách chọn model trong chat: chỉ `{ "id", "name", "tier", "tier_label", "is_default", "note" }` của các hàng đang bật. Trình duyệt không bao giờ gửi base URL hay API key — backend tự tra hàng theo `model_id`.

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
| `invalid_request` (thân request không khớp model) | 400 |
| `bad_ai_value` · `bad_site_value` · `bad_model_value` · `bad_plan_value` · `bad_coupon_value` · `bad_quota` · `bad_limit` · `bad_level` · `bad_email` · `bad_role` | 400 |
| `weak_password` · `self_demotion` · `self_disable` · `self_password` | 400 |
| `coupon_inactive` · `coupon_not_started` · `coupon_expired` · `coupon_used_up` · `coupon_plan_mismatch` · `coupon_min_amount` | 400 |
| `plan_exists` · `coupon_exists` · `model_exists` · `email_exists` · `plan_in_use` | 409 |
| `plan_not_found` · `coupon_not_found` | 404 |

## Ràng buộc UI phải thể hiện

- Countdown thời gian còn lại của session (từ `remaining_seconds`), cập nhật mỗi giây.
- Khi session hết hạn: ẩn ô nhập, hiện đúng dòng "Phiên làm việc đã kết thúc sau 24 giờ. Môi trường tạm thời và các file của phiên đã được xóa." + nút tạo phiên mới.
- Tool card hiển thị tên tool, tham số rút gọn, trạng thái (đang chạy/thành công/lỗi/bị từ chối), stdout/stderr cuộn được, nút tải file cho từng artifact.
- Nút Stop agent luôn hiện khi run đang chạy.
- Không hiển thị sandbox id thật, đường dẫn host, env, hay bất kỳ secret nào.
