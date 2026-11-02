"""Workspace path algebra. Every path a tool touches passes through here.

The virtual root is ``/workspace`` inside the sandbox. Callers only ever handle
*relative* paths; conversion to an absolute host path never happens in this
process, so a compromised request cannot name a host file.
"""
from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass

WORKSPACE_ROOT = "/workspace"
WORKSPACE_SUBDIRS = ("inputs", "outputs", "temp", "scripts", "logs")

_MAX_LEN = 512
_SEGMENT_RE = re.compile(r"^[^/\x00-\x1f<>:\"|?*\\]{1,160}$")
_WINDOWS_RESERVED = {"con", "prn", "aux", "nul"}


class PathError(ValueError):
    """Raised for any path that cannot be proven to stay inside the workspace."""


@dataclass(frozen=True)
class WorkspacePath:
    rel: str

    @property
    def sandbox_path(self) -> str:
        return posixpath.join(WORKSPACE_ROOT, self.rel)

    @property
    def name(self) -> str:
        return posixpath.basename(self.rel)

    @property
    def top(self) -> str:
        return self.rel.split("/", 1)[0]

    def within(self, other: "WorkspacePath") -> bool:
        return self.rel == other.rel or self.rel.startswith(other.rel + "/")


def normalize(raw: object, *, require_known_root: bool = True) -> WorkspacePath:
    """Validate and canonicalise a caller-supplied path."""
    if not isinstance(raw, str):
        raise PathError("Đường dẫn phải là chuỗi.")
    candidate = raw.strip().replace("\\", "/")
    if not candidate or len(candidate) > _MAX_LEN:
        raise PathError("Đường dẫn rỗng hoặc quá dài.")
    if "\x00" in candidate or any(ord(c) < 32 for c in candidate):
        raise PathError("Đường dẫn chứa ký tự không hợp lệ.")
    if candidate.startswith("/") or candidate.startswith("~"):
        raise PathError("Chỉ cho phép đường dẫn tương đối trong workspace.")
    if re.search(r"[a-zA-Z]:", candidate[:3]):
        raise PathError("Đường dẫn tuyệt đối không được phép.")

    parts: list[str] = []
    for segment in candidate.split("/"):
        if segment in ("", "."):
            continue
        if segment == "..":
            raise PathError("Không cho phép traversal ra ngoài workspace.")
        if not _SEGMENT_RE.match(segment):
            raise PathError(f"Tên file hoặc thư mục không hợp lệ: {segment[:40]}")
        if segment.split(".", 1)[0].lower() in _WINDOWS_RESERVED:
            raise PathError("Tên hệ thống dành riêng không được phép.")
        parts.append(segment)

    if not parts:
        raise PathError("Đường dẫn không trỏ tới mục nào.")

    if require_known_root and parts[0] not in WORKSPACE_SUBDIRS:
        if len(parts) > 1:
            raise PathError(
                "Đường dẫn phải nằm trong một trong: " + ", ".join(WORKSPACE_SUBDIRS) + "."
            )
        # A bare file name ("Báo cáo.docx") is the shape a model reaches for first, and
        # every tool writes into the workspace anyway. Default it to outputs/ rather than
        # denying: the path stays validated and inside the workspace.
        parts.insert(0, "outputs")

    normalized = posixpath.normpath("/".join(parts))
    if normalized.startswith("..") or normalized == ".":
        raise PathError("Không cho phép traversal ra ngoài workspace.")
    return WorkspacePath(rel=normalized)


def require_under(path: WorkspacePath, subdir: str) -> WorkspacePath:
    if path.top != subdir:
        raise PathError(f"Thao tác này chỉ được phép trong {subdir}/.")
    return path


def has_extension(path: WorkspacePath, extensions: tuple[str, ...]) -> bool:
    lowered = path.rel.lower()
    return any(lowered.endswith(ext) for ext in extensions)


DOCX_EXT = (".docx",)
PDF_EXT = (".pdf",)
XLSX_EXT = (".xlsx",)
PPTX_EXT = (".pptx",)
TEXT_EXT = (".txt", ".md", ".csv", ".json", ".log")
CODE_EXT = (".py", ".js", ".mjs", ".cjs", ".ts")
ARCHIVE_EXT = (".zip",)

# Native binaries are inert inside the sandbox but have no legitimate use as chat
# input, so uploads reject them. Script files stay allowed: they are only ever
# executed inside the sandbox, never by the host.
UPLOAD_BLOCKED_EXT = (
    ".exe", ".dll", ".so", ".dylib", ".msi", ".scr", ".apk", ".deb", ".rpm",
    ".jar", ".class", ".pyc", ".o", ".a", ".ko",
)
