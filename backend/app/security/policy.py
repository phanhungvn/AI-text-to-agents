"""Security Policy Engine — runs independently of the language model.

Ordering matters: every check below is structural (tool identity, argument
schema, path algebra, session ownership, TTL, quota). The content scanner at the
bottom is explicitly *advisory* defence-in-depth and is never the only barrier;
untrusted code is still executed inside a gVisor sandbox with no network.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError

from app.security.paths import WORKSPACE_SUBDIRS, PathError, normalize
from app.tools.spec import TOOL_SPECS

MAX_ARG_JSON_BYTES = 400_000
HEX_ID_RE = re.compile(r"\b[0-9a-f]{32}\b")

# Advisory patterns: obvious attempts to touch the host or escape the sandbox.
DENY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("host_path", re.compile(r"/(?:etc|root|home|proc|sys|dev|var/log|var/run|usr/local/bin/docker)\b", re.I)),
    ("docker_socket", re.compile(r"docker[._-]?sock", re.I)),
    ("container_runtime_api", re.compile(r"(containerd|crio|/run/docker|127\.0\.0\.1:2375)", re.I)),
    ("cloud_metadata", re.compile(r"(169\.254\.169\.254|metadata\.google|100\.100\.100\.200|latest/meta-data)", re.I)),
    ("namespace_escape", re.compile(r"\b(nsenter|unshare|setns|pivot_root|chroot|capsh|bpf_probe)\b", re.I)),
    ("cgroup_escape", re.compile(r"release_agent|cgroup\.procs|notify_on_release", re.I)),
    ("privilege_change", re.compile(r"\b(sudo|su -|pkexec|chmod\s+[ug]\+s|chown\s+root|visudo|/etc/sudoers)\b", re.I)),
    ("credential_store", re.compile(r"(id_rsa|id_ed25519|\.ssh/|/etc/shadow|authorized_keys|aws/credentials)", re.I)),
    ("host_service_control", re.compile(r"\b(systemctl|service\s+\w+\s+(start|stop|restart)|shutdown|reboot|halt|poweroff)\b", re.I)),
    ("filesystem_destruction", re.compile(r"(mkfs\.|dd\s+if=|of=/dev/|rm\s+-rf\s+/(\s|$))", re.I)),
    ("crypto_mining", re.compile(r"(stratum\+tcp|xmrig|minerd|coinhive|nanopool)", re.I)),
    ("network_scan", re.compile(r"(nmap|masscan|arp-scan|/dev/tcp/)", re.I)),
    ("pipe_to_shell", re.compile(r"\|\s*(ba|z)?sh\b", re.I)),
    ("shell_composition", re.compile(r"\b(os\.system|os\.popen|child_process\.exec|shell\s*=\s*True)", re.I)),
    ("remote_payload", re.compile(r"(urlopen|urlretrieve|requests\.get|\.download\()[^\n]{0,120}"
                                  r"(exec|eval|compile)\(", re.I)),
    ("logging_disable", re.compile(r"(journalctl\s+--vacuum|no-audit|auditctl\s+-D)", re.I)),
)

CODE_BEARING_FIELDS = ("code", "content", "script")

# Only tools whose payload becomes executed code are content-scanned. Document
# and file tools are left alone so that writing a report *about* sudo, for
# example, is not blocked.
EXECUTION_TOOLS = frozenset({
    "run_python", "run_javascript", "run_tests",
    "create_python_script", "create_javascript_file",
})


@dataclass(frozen=True)
class ToolCall:
    call_id: str
    tool: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str = ""
    rule: str = ""
    normalized: dict[str, Any] = field(default_factory=dict)

    @staticmethod
    def allow(normalized: dict[str, Any]) -> "Decision":
        return Decision(True, "", "", normalized)

    @staticmethod
    def deny(rule: str, reason: str) -> "Decision":
        return Decision(False, reason, rule)


@dataclass(frozen=True)
class PolicyContext:
    user_id: str
    session_id: str
    session_status: str
    expires_at: datetime
    sandbox_created: bool
    concurrent_sandboxes: int
    max_concurrent_sandboxes: int
    step_index: int
    max_steps: int
    workspace_bytes_used: int
    workspace_bytes_quota: int
    now: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class PolicyEngine:
    """Deny-by-default gate for every tool call."""

    def __init__(self, execution_allowed: bool = True) -> None:
        # When the host has no strong isolation runtime, code execution is locked
        # rather than silently downgraded to plain containers on the host.
        self._execution_allowed = execution_allowed

    def evaluate(self, call: ToolCall, ctx: PolicyContext) -> Decision:
        if ctx.session_status != "ACTIVE":
            return Decision.deny("session_closed", "Phiên làm việc đã đóng.")
        if ctx.expires_at <= ctx.now:
            return Decision.deny("session_expired", "Phiên làm việc đã hết hạn.")
        if ctx.step_index > ctx.max_steps:
            return Decision.deny(
                "max_steps",
                f"Đã đạt giới hạn {ctx.max_steps} bước cho một yêu cầu.",
            )
        if not call.call_id or len(call.call_id) > 64:
            return Decision.deny("bad_call_id", "Mã lời gọi công cụ không hợp lệ.")

        spec = TOOL_SPECS.get(call.tool)
        if spec is None:
            return Decision.deny(
                "unknown_tool",
                f"Công cụ '{call.tool}' không tồn tại trong danh sách được cấp phép.",
            )

        try:
            raw = _dump(call.arguments)
        except (TypeError, ValueError):
            return Decision.deny("unserializable_args", "Tham số không hợp lệ.")
        if len(raw.encode()) > MAX_ARG_JSON_BYTES:
            return Decision.deny("args_too_large", "Tham số vượt quá dung lượng cho phép.")

        try:
            validated = spec.args_model.model_validate(call.arguments)
        except ValidationError as exc:
            first = exc.errors()[0] if exc.errors() else {}
            loc = ".".join(str(p) for p in first.get("loc", ())) or "arguments"
            return Decision.deny(
                "invalid_arguments",
                f"Tham số không hợp lệ tại '{loc}': {first.get('msg', 'lỗi kiểm tra')}",
            )

        args = validated.model_dump()

        denied = self._check_paths(call, args, ctx)
        if denied:
            return denied

        denied = self._check_capacity(call, args, ctx)
        if denied:
            return denied

        denied = self._check_foreign_session(call, args, ctx)
        if denied:
            return denied

        if spec.needs_sandbox and not ctx.sandbox_created:
            if ctx.concurrent_sandboxes >= ctx.max_concurrent_sandboxes:
                return Decision.deny(
                    "capacity_full",
                    "Bạn đã đạt số sandbox đồng thời tối đa. Hãy đóng một phiên khác.",
                )

        if call.tool in EXECUTION_TOOLS and not self._execution_allowed:
            return Decision.deny(
                "isolation_unavailable",
                "Tính năng chạy mã đang bị tạm khoá vì môi trường cách ly đủ mạnh "
                "không khả dụng trên máy chủ này.",
            )

        if call.tool in EXECUTION_TOOLS:
            denied = self._scan_content(call, args)
            if denied:
                return denied

        return Decision.allow(args)

    # ---------------------------------------------------------------- paths
    def _check_paths(self, call: ToolCall, args: dict[str, Any], ctx: PolicyContext) -> Decision | None:
        spec = TOOL_SPECS[call.tool]
        for name in spec.path_fields:
            value = args.get(name)
            if value in (None, ""):
                continue
            items = value if isinstance(value, list) else [value]
            for item in items:
                if not isinstance(item, str):
                    return Decision.deny("invalid_path", "Đường dẫn phải là chuỗi.")
                try:
                    wp = normalize(item)
                except PathError as exc:
                    return Decision.deny("invalid_path", str(exc))
                if wp.top not in WORKSPACE_SUBDIRS:
                    return Decision.deny(
                        "path_outside_workspace",
                        f"Đường dẫn '{wp.rel}' nằm ngoài workspace.",
                    )
        if call.tool == "delete_file" and args.get("recursive") and args["path"].split("/")[0] != "temp":
            return Decision.deny(
                "recursive_delete_denied",
                "Chỉ được xoá đệ quy trong thư mục temp/.",
            )
        if call.tool == "extract_zip" and args["destination"].split("/")[0] not in {"temp", "outputs"}:
            return Decision.deny(
                "extract_destination_denied",
                "Chỉ được giải nén vào temp/ hoặc outputs/.",
            )
        return None

    # ------------------------------------------------------------- capacity
    def _check_capacity(self, call: ToolCall, args: dict[str, Any], ctx: PolicyContext) -> Decision | None:
        if call.tool not in {"write_file", "create_text_file", "create_python_script",
                             "create_javascript_file"}:
            return None
        payload = args.get("content", "")
        incoming = len(payload.encode())
        if ctx.workspace_bytes_used + incoming > ctx.workspace_bytes_quota:
            return Decision.deny(
                "workspace_full",
                "Không gian lưu trữ của phiên đã đầy.",
            )
        return None

    # ------------------------------------------------- cross-session guards
    def _check_foreign_session(self, call: ToolCall, args: dict[str, Any], ctx: PolicyContext) -> Decision | None:
        blob = _dump(args)
        for token in set(HEX_ID_RE.findall(blob)):
            if token != ctx.session_id:
                return Decision.deny(
                    "foreign_session_reference",
                    "Không được tham chiếu tới phiên làm việc khác.",
                )
        return None

    # ----------------------------------------------------- advisory scanner
    def _scan_content(self, call: ToolCall, args: dict[str, Any]) -> Decision | None:
        if call.tool in {"create_word", "create_pdf", "create_powerpoint", "create_excel",
                         "edit_word", "edit_excel"}:
            return None
        haystack = "\n".join(
            str(args[f]) for f in CODE_BEARING_FIELDS if isinstance(args.get(f), str)
        )
        if not haystack:
            return None
        for rule, pattern in DENY_PATTERNS:
            if pattern.search(haystack):
                return Decision.deny(
                    f"unsafe_{rule}",
                    "Yêu cầu có dấu hiệu truy cập tài nguyên ngoài phiên làm việc nên bị từ chối. "
                    "Hãy mô tả lại thao tác chỉ trong workspace.",
                )
        return None


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str, sort_keys=True)
