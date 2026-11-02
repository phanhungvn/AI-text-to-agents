# Triển khai Agent Studio trên VPS

## Địa chỉ

- Giao diện + API: `http://<VPS>:8392` (Next.js `web` proxy `/api/*` → `backend:8000`).
- Chỉ cổng 8392 được mở ra ngoài. `db`, `redis`, `backend`, `worker`,
  `sandbox-manager` chỉ nghe trong mạng docker `agentstudio_internal`.
- Tài khoản admin: email trong `.env` (`ADMIN_EMAIL`), mật khẩu sinh một lần lúc
  migrate, in ra `/root/agentstudio/admin-credentials.txt` (chmod 600, không bao giờ
  nằm trong repo).

## Lệnh vận hành

```bash
cd /root/agentstudio
docker compose up -d                      # khởi động / cập nhật
docker compose ps                         # trạng thái 7 service
docker compose logs -f backend --tail 100
docker compose --profile test run --rm --no-deps tests \
    python -m pytest -c pytest.ini -p no:cacheprovider -q integration -k "not agent"
```

Sửa `.env` (khoá bí mật, AI provider) rồi `docker compose up -d`.
`ADMIN_PASSWORD` bị bỏ qua sau lần khởi tạo đầu tiên — đổi mật khẩu qua dashboard admin.

Mỗi service dùng `env_file: .env` chứ không phải `${VAR:-default}`, nên giá trị đặt trong
`.env` luôn thắng mã nguồn. Đổi mặc định trong `app/config.py` (ví dụ `AI_MAX_TOKENS`) mà
không sửa `.env` thì container vẫn chạy số cũ; kiểm tra bằng:

```bash
docker compose exec -T backend python3 -c "from app.config import settings; print(settings.ai_max_tokens)"
```

Cấu hình AI có hai tầng: biến môi trường trong `.env` là mặc định, bảng `ai_config`
một dòng trong PostgreSQL là lớp ghi đè mà admin chỉnh từ dashboard. Dòng đó trống thì
hệ thống dùng `.env`; trường nào đã lưu sẽ thắng và dashboard đánh dấu "đang ghi đè môi
trường". `AI_API_KEY` lưu trong DB ở dạng thường (chưa mã hoá vì dự án không có thư viện
mã hoá) — nó không bao giờ được API trả về, nhưng **sẽ xuất hiện trong `pg_dump`**, nên
file backup DB coi như chứa khoá.

Giới hạn cũng có nhiều tầng giống vậy (chi tiết trong README §4): mặc định `.env`
(`MEMORY_MB`, `MAX_SESSIONS`, `MESSAGES_PER_HOUR`, `MONTHLY_TOKENS`…) → gói sử dụng →
một dòng `limits` trong PostgreSQL mà admin sửa ở **Dashboard › Cấu hình đoạn chat** →
quota riêng của từng người dùng. Vì thế sau khi đổi mã nguồn mà khách vẫn nhận số cũ,
nguyên nhân thường là dòng `limits` đã lưu, không phải `.env`; xem `/api/admin/limits` để
biết giá trị nào đang ghi đè. Biến `MESSAGE_RATE_LIMIT` cũ đã bị xoá khỏi cấu hình: cửa sổ
chặn tin nhắn/giờ dùng `MESSAGES_PER_HOUR`, còn `LOGIN_RATE_LIMIT` vẫn chặn đăng nhập
(10 lần/5 phút theo email + IP).

## Cấu trúc

| Service | Vai trò | Cổng |
| --- | --- | --- |
| `web` | Frontend Next.js + reverse proxy `/api` | 8392 (public) |
| `backend` | FastAPI: auth, policy, API sessions/chat/files/admin | 8000 (internal) |
| `worker` | Cleanup scheduler: đóng phiên hết hạn, xoá orphan | internal |
| `sandbox-manager` | Dịch vụ tin cậy tạo/hủy sandbox, giữ `docker.sock` | 9000 (internal) |
| `db` | PostgreSQL 16 | 5432 (internal) |
| `redis` | Rate limit, thu hồi token, hàng đợi | 6379 (internal) |
| `migrate` | One-shot: tạo schema + tài khoản admin | — |

## sandbox-manager chạy root trên host

`docker.sock` cho phép tạo container đặc quyền nên `sandbox-manager` là dịch vụ tin
cậy duy nhất được giữ quyền root. Nó vẫn `read_only`, `no-new-privileges:true`,
`cap_drop: ALL` và chỉ `cap_add: CHOWN, FOWNER, DAC_OVERRIDE` (CapEff `0xb`, không có
`NET_ADMIN`/`SYS_ADMIN`) để sở hữu workspace của từng phiên. Vào ra bắt buộc mang
`Authorization: Bearer ${SANDBOX_MANAGER_TOKEN}`; đổi token trong `.env`.

Frontend, chatbot và mã trong sandbox không bao giờ chạm tới `docker.sock`.

## Giới hạn runtime cần biết

- `runsc` (gVisor) là runtime bắt buộc (`SANDBOX_RUNTIME=runsc`, `REQUIRE_STRONG_RUNTIME=true`).
  Nếu host mất runtime cách ly mạnh, backend **khóa** tính năng chạy mã và báo rõ
  giới hạn — hệ thống không âm thầm rơi về Docker thường hay thực thi trực tiếp trên host.
  Kiểm tra: `GET /api/health` → `sandbox_runtime`, `sandbox_isolation` và
  `GET /api/health/code-execution`.
- Bộ nhớ sandbox tối thiểu 1024 MB: gVisor cần chỗ cho tiến trình runtime và
  numpy/matplotlib chiếm gần 600 MB địa chỉ ảo. Đây cũng là sàn của
  `memory_mb` trong admin limits.
- Mỗi chương trình của người dùng được chạy qua `prlimit` với
  `RLIMIT_AS = 80%` bộ nhớ phiên, `RLIMIT_NPROC ≤ 32`, `RLIMIT_CPU = timeout + 10`.
  Trần 32 process là của gVisor: mỗi process trong guest là một thread trên host,
  nếu đẩy tới giới hạn pids cgroup thì sentry chết và cả sandbox sập thay vì trả
  `EAGAIN` cho chương trình.
- `run_python`/`run_javascript` chạy trong container `network_mode: none`;
  backend gọi AI API ở ngoài sandbox.

## HTTPS

`8392` hiện là HTTP. Để bật HTTPS, dùng cấu hình nginx mẫu
`infrastructure/nginx-agentstudio.conf` (đổi `server_name`, xin certificate Let's
Encrypt rồi `nginx -s reload`). Backend tự thêm `Strict-Transport-Security` khi
request đến qua `https`.

Security header được đặt ở cả hai tầng: middleware FastAPI cho mọi response `/api/*`
và `frontend/next.config.ts` cho các trang HTML (`/`, `/login`, `/chat`, `/admin`,
`/settings`). CSP cho HTML bắt buộc phải có `'unsafe-inline'` ở `script-src` và
`style-src` vì Next nhúng runtime script inline; khi đặt sau nginx, có thể siết lại
bằng nonce do proxy sinh ra. Vì header nằm trong ảnh `agentstudio-web`, đổi chính sách
này đòi `docker compose build web && docker compose up -d web`.

## Sao lưu & dọn dẹp

- Workspace phiên: `/var/lib/agentstudio/workspaces/<session_id>` — xóa theo TTL 24h,
  không cần backup (dữ liệu tạm, mặc định của sản phẩm).
- Database: `bash scripts/backup.sh` (pg_dump + gzip vào thư mục backup).
- Worker dọn phiên hết hạn và sandbox mồ côi mỗi phút; khởi động lại service không
  làm mất quy trình dọn dẹp (nó quét lại từ `chat_sessions` và nhãn container).
- Sandbox mồ côi chỉ bị xoá khi đã nghỉ quá `ORPHAN_GRACE_S` (mặc định 90s): quyền chọn
  này tránh xoá nhầm sandbox vừa được tạo mà phiên chưa kịp ghi xuống DB.
