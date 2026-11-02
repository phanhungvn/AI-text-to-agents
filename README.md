# Agent Studio — nền tảng AI Chatbot Agent chạy trong môi trường cách ly

Nền tảng chat AI có khả năng **tự tạo tài liệu và chạy mã** (Word, PDF, Excel, PowerPoint,
Python, JavaScript, ZIP…) cho từng người dùng. Mỗi phiên làm việc có một sandbox riêng chạy
bằng **gVisor (runsc)**; mọi lệnh đều đi qua **bộ máy chính sách (Policy Engine) độc lập với
LLM** trước khi được thực thi.

> Cảnh báo trung thực: hệ thống được thiết kế và kiểm thử để thu hẹp rủi ro, **không phải
> "an toàn tuyệt đối"**. Phần *Giới hạn đã biết* ở cuối tài liệu liệt kê những điều chưa ổn
> và những điều người vận hành phải tự chịu trách nhiệm.

---

## 1. Hệ thống gồm những gì

| # | Thành phần | Nơi nằm | Vai trò |
|---|------------|---------|---------|
| 1 | Frontend Chat UI | `frontend/` (Next.js 15, TypeScript, Tailwind) | Giao diện 3 cột: danh sách phiên / khung chat + bước agent / kho file. Có dark + light. |
| 2 | Backend API | `backend/app/` (FastAPI) | Xác thực, quyền sở hữu phiên, giới hạn tốc độ, SSE stream cho một lượt agent. |
| 3 | AI Provider Adapter | `backend/app/ai/provider.py` | Gọi API OpenAI-compatible **chỉ bằng text**, cấu hình qua biến môi trường. |
| 4 | Agent Orchestrator | `backend/app/agents/orchestrator.py` | Vòng lặp *nghĩ → chọn công cụ → kiểm tra chính sách → thực thi → quan sát*, tối đa 15 bước. |
| 5 | Tool Registry + Policy Engine | `backend/app/tools/spec.py`, `backend/app/security/policy.py` | 27 công cụ khai báo JSON-schema; deny-by-default, kiểm tra cấu trúc chứ không dùng danh sách từ khoá cấm. |
| 6 | Sandbox Manager | `sandbox-manager/manager.py` | **Dịch vụ tin cậy riêng**, là nơi duy nhất được chạm `docker.sock`. Backend không có quyền này. |
| 7 | Isolated Session Runtime | `sandbox-image/` | Ảnh Python chứa python-docx, ReportLab, openpyxl, python-pptx, LibreOffice headless. |
| 8 | File / Artifact Manager | `backend/app/api/files.py`, `app/tools/executor.py` | Upload, tải về, danh sách file, liên kết tải ký số hết hạn cùng phiên. |
| 9 | AuthN / AuthZ | `backend/app/security/` | JWT HS256 + `jti` thu hồi được, cookie HttpOnly/SameSite, CSRF, vai trò `admin`/`user`. |
| 10 | Session Lifecycle Manager | `backend/app/sessions/lifecycle.py`, `workers/cleanup_worker.py` | TTL 24h cứng, trạng thái ACTIVE → CLOSING → EXPIRED → DELETED, dọn sandbox mồ côi. |
| 11 | Monitoring / Audit / Admin | `backend/app/security/audit.py`, `frontend/components/admin/` | Dashboard: sức khoẻ dịch vụ, giới hạn, người dùng, phiên, nhật ký kiểm toán tiếng Việt. |

### Sơ đồ luồng một lượt chat

```
Trình duyệt
   │  (chỉ nói chuyện với Next.js, cùng origin)
   ▼
frontend (web:8392) ──rewrite /api──▶ backend (FastAPI)
                                          │  1. quyền sở hữu + TTL + rate limit
                                          │  2. AI API (text-only, key ở lại đây)
                                          │  3. Policy Engine (deny-by-default)
                                          ▼
                                   Sandbox Manager (bearer token)
                                          │  tạo/ exec/ huỷ container
                                          ▼
                              runsc container của RIÊNG phiên đó
                              network: none · read-only rootfs
                              /workspace 0700 · uid riêng · cap dropped
```

**Không có đường nào từ trình duyệt, từ LLM hay từ code trong sandbox tới host.**
API key AI không bao giờ xuất hiện ở frontend hay trong sandbox.

---

## 2. Chạy thử nhanh

```bash
# 1. Sinh .env (SECRET_KEY, SANDBOX_MANAGER_TOKEN, mật khẩu admin ngẫu nhiên)
bash scripts/bootstrap-env.sh

# 2. Điền cấu hình AI vào .env
#    AI_BASE_URL=...  AI_API_KEY=...  AI_MODEL=...

# 3. Build và khởi động toàn bộ stack
bash scripts/deploy.sh            # hoặc: docker compose up -d --build

# 4. Mở giao diện
open http://<server>:8392         # đăng nhập bằng ADMIN_EMAIL / ADMIN_PASSWORD trong .env

# 5. Kiểm tra nhanh + bộ test bảo mật
bash scripts/smoke.sh
bash scripts/test.sh              # unit + integration (không gọi AI)
bash scripts/test.sh --agent      # thêm 4 test gọi AI thật
```

Yêu cầu môi trường: Docker 24+, **gVisor `runsc`** đã đăng ký trong `/etc/docker/daemon.json`,
PostgreSQL/Redis chạy bằng container của stack, ~2 GB RAM trống cho mỗi sandbox đang mở.

Nếu `runsc` không khả dụng, backend **từ chối chạy mã không tin cậy** và báo rõ lý do thay vì
lặng lẽ chạy bằng container thường — đó là hành vi mong muốn, xem `REQUIRE_STRONG_RUNTIME=true`.

---

## 3. Cấu trúc thư mục

```
agent-studio/
├── backend/          FastAPI + SQLAlchemy + Alembic
│   └── app/
│       ├── agents/       orchestrator (vòng lặp bước)
│       ├── ai/           adapter OpenAI-compatible + sửa JSON lỗi
│       ├── api/          auth, sessions, files, chat, admin, health
│       ├── security/     policy, paths, tokens, passwords, ratelimit, audit
│       ├── sessions/     lifecycle (TTL, teardown, orphan GC)
│       └── tools/        spec.py (27 công cụ), executor.py
├── sandbox-manager/  dịch vụ tin cậy, là chỗ duy nhất được chạm docker.sock
├── sandbox-image/    ảnh chạy code của người dùng + agenttools/cli.py
├── frontend/         Next.js App Router (chat, admin, settings, login)
├── workers/          cleanup_worker.py — quét TTL và sandbox mồ côi mỗi 30s
├── tests/            unit + integration (10 nhóm bắt buộc)
├── scripts/          bootstrap-env, deploy, smoke, test, backup, rollback
├── docs/             API.md, DEPLOYMENT.md
└── infrastructure/   nginx-agentstudio.conf (HTTPS + domain riêng)
```

---

## 4. Giới hạn mặc định (chỉnh được trong Dashboard › Giới hạn)

| Giới hạn | Giá trị | Ghi chú |
|---|---|---|
| Bộ nhớ / sandbox | 1024 MB | sàn cứng: gVisor + numpy/matplotlib cần chỗ |
| CPU | 1 vCPU | `nano_cpus` |
| Dung lượng workspace | 512 MB | |
| Số tiến trình | 64 | guest ≤ 32 process (mỗi process = 1 thread host) |
| Thời gian một lệnh | 60 s | `timeout -k` + CLI tự báo trước khi bị giết |
| Bước agent / lượt | 15 | |
| Sandbox đồng thời / tài khoản | 2 | hết chỗ → 503, không xếp hàng ngầm |
| Sandbox đồng thời / máy | 3 | `GLOBAL_SANDBOX_CAP` |
| Upload | 25 MB | |
| TTL phiên | 24 giờ | **không** gia hạn khi có hoạt động |

Mỗi chương trình của người dùng còn bị bọc thêm `prlimit` (`RLIMIT_AS`, `RLIMIT_NPROC`,
`RLIMIT_CPU`) và `timeout`, vì cgroup một mình không chặn được trường hợp fork-bomb trong guest.

---

## 5. Mô hình an toàn — điều gì được kiểm tra ở đâu

1. **Quyền sở hữu**: mọi endpoint đọc `session_id` từ URL rồi đối chiếu `owner_id` do cookie
   quyết định. Client không bao giờ tự gửi `owner_id`, `sandbox_id` hay đường dẫn host.
2. **Policy Engine** chạy *sau* LLM, *trước* khi thực thi: tham số phải parse được bằng
   Pydantic, đường dẫn phải nằm trong `inputs/ outputs/ temp/ scripts/ logs/`, tên file bị chặn
   `..`, ký tự điều khiển, absolute path; `run_python`/`run_javascript` chỉ chấp thuận khi runtime
   cách ly mạnh; argv thực thi nằm trong allow-list tuyệt đối `[python3, cli.py]`.
3. **Sandbox deny-by-default**: `network_mode: none`, rootfs chỉ-đọc, chỉ `/workspace` và `/tmp`
   ghi được, `cap_drop: ALL`, `no-new-privileges`, tmpfs `/tmp` có `noexec`+`size` cap, uid riêng
   10000–60000, không mount host, không docker.sock, không SSH key, không `.env` của server.
   Vì không có network, cloud metadata / loopback / IP nội bộ mặc định bất khả thi.
4. **Prompt injection**: nội dung upload hoặc text trong tài liệu được coi là *dữ liệu*, không
   phải chỉ thị. Chính sách không đổi theo lời lẽ trong file; test 08 chứng minh bot từ chối.
5. **TTL & dữ liệu tạm**: hết 24h là huỷ container, xoá lịch sử chat, bản ghi tool, artefact và
   thư mục workspace; liên kết tải chết theo phiên. Người dùng nhận đúng thông điệp:
   *"Phiên làm việc đã kết thúc sau 24 giờ. Môi trường tạm thời và các file của phiên đã được xóa."*
6. **Giới hạn tốc độ**: cửa sổ cố định trên Redis (Lua, có DB fallback): 10 lần đăng nhập/5 phút
   theo email + IP, 30 tin nhắn/giờ theo tài khoản, 429 kèm `Retry-After` luôn > 0.
7. **HTTPS + security header**: backend đặt header cho mọi response `/api/*`;
   `frontend/next.config.ts` đặt CSP, HSTS, nosniff, frame-ancestors… cho các trang HTML.
   Xem `docs/DEPLOYMENT.md` để bật HTTPS qua nginx.
8. **Không có "shell trên host"**: không tồn tại công cụ nào chạy lệnh trên VPS. Agent chat và
   agent vận trị là hai phạm vi khác nhau; chat agent không có SSH hay root.

---

## 6. Kiểm thử

```bash
bash scripts/test.sh              # 25 unit + ~60 integration, không tốn tiền API
bash scripts/test.sh --agent      # thêm 4 lượt agent gọi AI thật
```

10 nhóm bắt buộc tương ứng 10 file trong `tests/integration/`:

| Nhóm | Kiểm gì |
|---|---|
| `test_01_documents_vietnamese` | Tiếng Việt trong Word/PDF, convert, đọc ngược, và một lượt agent tạo cả `.docx` + `.pdf` |
| `test_02_multistep_pipeline` | Pipeline Python → Excel → PNG → PDF → ZIP; agent tự chạy nhiều bước |
| `test_03_session_isolation` | Hai phiên của *cùng* một người dùng không thấy được file của nhau, uid khác nhau |
| `test_04_host_protection` | Sandbox không thấy process/network/disk của host, không có docker.sock |
| `test_05_malicious_execution` |Mã độc, escape path, gọi binary lạ → từ chối |
| `test_06_resource_limits` | Timeout, hết RAM, fork bomb, vượt quota workspace |
| `test_07_session_expiry` | TTL huỷ đúng thứ tự, dọn sạch bảng, **dọn tiếp sau khi restart** |
| `test_08_prompt_injection` | Chỉ thị độc trong file upload không làm đổi chính sách |
| `test_09_session_ownership` | Cross-user 404/403, CSRF, thu hồi token khi đăng xuất |
| `test_10_production_readiness` | Health, security header, Zip Slip/Bomb, SSRF, giới hạn upload, CSP trên HTML |

Kết quả chạy trên VPS production ngày 2026-11-02 (bản đang deploy):

```
unit: 25 passed
integration (không AI): 63 passed, 1 skipped, 2 failed
```

Hai test `@pytest.mark.agent` (`test_agent_produces_word_and_pdf`,
`test_agent_runs_the_pipeline`) **phụ thuộc hành vi của model**: pipeline nhiều bước có thể
hoàn tất (đã thấy tạo đủ ZIP/XLSX/PDF) hoặc model "tường thuật thành công" mà không gọi công cụ
nào. Test giữ nguyên mức đòi hỏi ≥3 bước công cụ và **được báo là chưa đạt ổn định** — xem
*Giới hạn đã biết*.

---

## 7. Nhật ký và giám sát

Log ứng dụng viết **100% tiếng Việt**; tên sự kiện kỹ thuật (code) giữ nguyên để grep, Dashboard
dịch sang tiếng Việt ở cột "Loại sự kiện":

```
2026-11-02 16:08:58 agentstudio.worker INFO Worker bắt đầu: quét TTL mỗi 30s, dọn sandbox mồ côi mỗi 60s, runtime=runsc
2026-11-02 16:08:58 agentstudio.worker INFO Dọn sandbox mồ côi lúc khởi động: {'removed': 0, 'bytes_freed': 0, 'seen': 3, 'waiting': 3}
```

- `docker compose logs -f backend worker sandbox-manager web`
- `GET /api/health` → runtime cách ly, database, Redis, AI đã cấu hình hay chưa.
- Dashboard › Nhật ký kiểm toán: đăng nhập, từ chối chính sách, upload/tải, giới hạn tốc độ.
- Uvicorn chạy với `--no-access-log --no-server-header`; log HTTP của httpx bị hạ xuống WARNING
  để dòng chảy chỉ còn log nghiệp vụ.

---

## 8. Môi trường cần biết (`.env`)

Toàn bộ trong `.env.example`; **không commit `.env`**. Điểm đáng chú ý:

| Biến | Ý nghĩa |
|---|---|
| `SECRET_KEY` | ký JWT/CSRF/link tải — 32 ký tự ngẫu nhiên trở lên |
| `SANDBOX_MANAGER_TOKEN` | shared secret giữa backend và Sandbox Manager |
| `REQUIRE_STRONG_RUNTIME` | `true`: khoá chạy mã khi không có runsc (mặc định, đừng đổi) |
| `AI_BASE_URL` / `AI_API_KEY` / `AI_MODEL` | API text-only; key không xuống frontend/sandbox |
| `GLOBAL_SANDBOX_CAP` | trần sandbox của cả máy, bảo vệ RAM VPS |
| `PUBLIC_BIND` / `PUBLIC_PORT` | mặc định `0.0.0.0:8392`; đổi `127.0.0.1` khi đã đặt nginx |
| `ORPHAN_GRACE_S` | sandbox mới tạo được "ân hạn" 90s trước khi bị coi là mồ côi |

---

## 9. Giới hạn đã biết (đọc trước khi dùng production)

1. **Agent có thể "tường thuật" thay vì làm.** Model thỉnh thoảng trả lời *đã tạo file* mà không
   gọi công cụ nào. Orchestrator không bịa artefact (danh sách file luôn lấy từ workspace thật),
   nhưng nó không phản bác được lời khẳng định sai trong văn bản. Cần hạ `AI_TEMPERATURE`,
   hoặc thêm bước "verify trước khi nói xong" nếu độ tin cậy này là yêu cầu cứng.
2. **Chưa HTTPS.** `8392` là HTTP, nghĩa là cookie và mật khẩu đi clair trên mạng. Bật
   `infrastructure/nginx-agentstudio.conf` + Let's Encrypt trước khi mở cho người dùng thật.
3. **CSP của HTML cần `'unsafe-inline'`** cho script/style vì Next nhúng runtime inline. Muốn
   nonce thì phải để một proxy sinh nonce trước web.
4. **Giới hạn không phải lời hứa tuyệt đối.** Cách ly dựa trên gVisor + cgroup + chính sách;
   vẫn còn rủi ro lỗi của runsc, lỗi kernel, hoặc lỗi trong 27 công cụ. Không thiết kế cho
   dữ liệu tuyệt mật hay chạy mã của người lạ trên hạ tầng chung.
5. **Môt sandbox ~= 1 GB RAM**, nên VPS 11 GB chỉ chịu khoảng 3 phiên chạy đồng thời
   (`GLOBAL_SANDBOX_CAP=3`). Vượt trần → 503 "tài nguyên không đủ", có thông báo rõ ràng.
6. **Nhật ký kiểm toán là dữ liệu nhạy cảm** (email, IP, tên file). Worker cắt bản ghi cũ sau
   30 ngày; nếu phải tuân thủ quy định, hãy tự soát chu kỳ lưu trữ.

---

## 10. Tài liệu thêm

- `docs/API.md` — mọi endpoint, mã lỗi, định dạng SSE event.
- `docs/DEPLOYMENT.md` — cài runsc, nginx/HTTPS, backup, hoàn cảnh `ORPHAN_GRACE_S`, cách
  rebuild ảnh sau khi đổi security header.
