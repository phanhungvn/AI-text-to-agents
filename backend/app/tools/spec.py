"""Tool catalogue: JSON-schema-backed argument models and policy metadata.

Every tool the agent may call is declared here. A tool that is not in this
module cannot be executed, and its arguments are validated by Pydantic before
the policy engine ever sees them.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.security.paths import PathError, normalize


class ToolSpec(BaseModel):
    name: str
    group: Literal["documents", "files", "code"]
    description: str
    args_model: type[BaseModel]
    path_fields: tuple[str, ...] = ()
    output_fields: tuple[str, ...] = ("output", "target", "destination")
    writes: bool = False
    needs_sandbox: bool = True
    max_arg_bytes: int = 200_000


class FilenameOnly(BaseModel):
    filename: str = Field(min_length=1, max_length=160)

    @field_validator("filename")
    @classmethod
    def _safe_name(cls, v: str) -> str:
        # Accept both shapes a model produces — "Báo cáo.docx" and "outputs/Báo cáo.docx" —
        # and keep the validated base name.
        try:
            return normalize(v).name
        except PathError as exc:
            raise ValueError(str(exc)) from exc


class PathArg(BaseModel):
    path: str = Field(min_length=1, max_length=512)

    @field_validator("path")
    @classmethod
    def _valid(cls, v: str) -> str:
        try:
            return normalize(v).rel
        except PathError as exc:
            raise ValueError(str(exc)) from exc


# --------------------------------------------------------------------------- documents
class CreateWordArgs(FilenameOnly):
    title: str = Field(default="", max_length=300)
    content: str = Field(min_length=1, max_length=120_000)
    output: str = Field(default="outputs", max_length=512)


class EditWordArgs(BaseModel):
    path: str = Field(min_length=1, max_length=512)
    replace: list[dict[str, str]] = Field(default_factory=list, max_length=50)
    append_paragraphs: list[str] = Field(default_factory=list, max_length=200)
    output: str = Field(default="", max_length=512)

    @field_validator("path")
    @classmethod
    def _valid(cls, v: str) -> str:
        return normalize(v, require_known_root=True).rel

    @field_validator("replace")
    @classmethod
    def _valid_pairs(cls, v: list[dict[str, str]]) -> list[dict[str, str]]:
        for item in v:
            if set(item) != {"find", "with"}:
                raise ValueError('each replace item needs exactly "find" and "with"')
            if len(item["find"]) > 5_000 or len(item["with"]) > 5_000:
                raise ValueError("replacement text too long")
        return v


class CreatePdfArgs(FilenameOnly):
    title: str = Field(default="", max_length=300)
    content: str = Field(min_length=1, max_length=120_000)
    output: str = Field(default="outputs", max_length=512)
    language: Literal["vi", "en"] = "vi"


class ConvertWordToPdfArgs(BaseModel):
    path: str
    output: str = Field(default="", max_length=512)

    @field_validator("path")
    @classmethod
    def _valid(cls, v: str) -> str:
        return normalize(v).rel


class ExcelSheet(BaseModel):
    name: str = Field(default="Sheet1", min_length=1, max_length=31)
    headers: list[str] = Field(default_factory=list, max_length=200)
    rows: list[list[Any]] = Field(default_factory=list, max_length=5_000)


class CreateExcelArgs(FilenameOnly):
    sheets: list[ExcelSheet] = Field(min_length=1, max_length=20)


class EditExcelArgs(BaseModel):
    path: str
    sheet: str = Field(default="", max_length=31)
    operation: Literal["append_rows", "update_cell", "delete_rows", "add_sheet"]
    rows: list[list[Any]] = Field(default_factory=list, max_length=5_000)
    cell: str = Field(default="", max_length=8)
    value: Any = None
    row_from: int = Field(default=0, ge=0, le=1_000_000)
    row_to: int = Field(default=0, ge=0, le=1_000_000)

    @field_validator("path")
    @classmethod
    def _valid(cls, v: str) -> str:
        return normalize(v).rel


class SlideSpec(BaseModel):
    title: str = Field(default="", max_length=200)
    bullets: list[str] = Field(default_factory=list, max_length=30)
    notes: str = Field(default="", max_length=2_000)


class CreatePowerpointArgs(FilenameOnly):
    title: str = Field(default="", max_length=200)
    subtitle: str = Field(default="", max_length=200)
    slides: list[SlideSpec] = Field(min_length=1, max_length=60)


class CreateTextFileArgs(BaseModel):
    path: str
    content: str = Field(default="", max_length=200_000)
    append: bool = False

    @field_validator("path")
    @classmethod
    def _valid(cls, v: str) -> str:
        return normalize(v).rel


class ReadDocumentArgs(BaseModel):
    path: str
    max_chars: int = Field(default=20_000, ge=200, le=100_000)

    @field_validator("path")
    @classmethod
    def _valid(cls, v: str) -> str:
        return normalize(v).rel


class ExtractPdfTextArgs(BaseModel):
    path: str
    pages: list[int] = Field(default_factory=list, max_length=50)
    max_chars: int = Field(default=20_000, ge=200, le=100_000)

    @field_validator("path")
    @classmethod
    def _valid(cls, v: str) -> str:
        return normalize(v).rel


class SummarizeDocumentArgs(BaseModel):
    path: str
    max_chars: int = Field(default=8_000, ge=500, le=50_000)

    @field_validator("path")
    @classmethod
    def _valid(cls, v: str) -> str:
        return normalize(v).rel


# --------------------------------------------------------------------------- files
class ListFilesArgs(BaseModel):
    path: str = Field(default="outputs", max_length=512)
    recursive: bool = False
    max_entries: int = Field(default=200, ge=1, le=2_000)

    @field_validator("path")
    @classmethod
    def _valid(cls, v: str) -> str:
        return normalize(v).rel


class ReadFileArgs(BaseModel):
    path: str
    max_bytes: int = Field(default=64_000, ge=100, le=500_000)

    @field_validator("path")
    @classmethod
    def _valid(cls, v: str) -> str:
        return normalize(v).rel


class WriteFileArgs(BaseModel):
    path: str
    content: str = Field(default="", max_length=200_000)
    append: bool = False

    @field_validator("path")
    @classmethod
    def _valid(cls, v: str) -> str:
        return normalize(v).rel


class RenameFileArgs(BaseModel):
    source: str
    target: str

    @field_validator("source", "target")
    @classmethod
    def _valid(cls, v: str) -> str:
        return normalize(v).rel


class DeleteFileArgs(BaseModel):
    path: str
    recursive: bool = False

    @field_validator("path")
    @classmethod
    def _valid(cls, v: str) -> str:
        return normalize(v).rel


class CreateFolderArgs(BaseModel):
    path: str

    @field_validator("path")
    @classmethod
    def _valid(cls, v: str) -> str:
        return normalize(v).rel


class CreateZipArgs(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=200)
    target: str

    @field_validator("paths")
    @classmethod
    def _valid_sources(cls, v: list[str]) -> list[str]:
        return [normalize(item).rel for item in v]

    @field_validator("target")
    @classmethod
    def _valid_target(cls, v: str) -> str:
        return normalize(v).rel


class ExtractZipArgs(BaseModel):
    path: str
    destination: str = Field(default="temp", max_length=512)
    max_entries: int = Field(default=2_000, ge=1, le=10_000)
    max_total_bytes: int = Field(default=100_000_000, ge=1_000, le=300_000_000)

    @field_validator("path", "destination")
    @classmethod
    def _valid(cls, v: str) -> str:
        return normalize(v).rel


class SearchFilesArgs(BaseModel):
    pattern: str = Field(min_length=1, max_length=200)
    path: str = Field(default="outputs", max_length=512)
    glob: str = Field(default="*", max_length=120)
    max_results: int = Field(default=100, ge=1, le=1_000)

    @field_validator("path")
    @classmethod
    def _valid(cls, v: str) -> str:
        return normalize(v).rel


class GetFileInfoArgs(BaseModel):
    path: str

    @field_validator("path")
    @classmethod
    def _valid(cls, v: str) -> str:
        return normalize(v).rel


# --------------------------------------------------------------------------- code
class CreatePythonScriptArgs(FilenameOnly):
    content: str = Field(min_length=1, max_length=200_000)


class RunPythonArgs(BaseModel):
    path: str = Field(default="", max_length=512)
    code: str = Field(default="", max_length=100_000)
    args: list[str] = Field(default_factory=list, max_length=32)
    timeout_s: int = Field(default=60, ge=1, le=300)

    @field_validator("path")
    @classmethod
    def _valid(cls, v: str) -> str:
        return normalize(v).rel if v else v

    @field_validator("args")
    @classmethod
    def _valid_args(cls, v: list[str]) -> list[str]:
        for item in v:
            if len(item) > 512 or "\x00" in item:
                raise ValueError("invalid argument")
        return v

    @field_validator("timeout_s")
    @classmethod
    def _cap(cls, v: int) -> int:
        return v


class RunJavascriptArgs(RunPythonArgs):
    pass


class RunTestsArgs(BaseModel):
    path: str
    timeout_s: int = Field(default=120, ge=1, le=300)

    @field_validator("path")
    @classmethod
    def _valid(cls, v: str) -> str:
        return normalize(v).rel


class InspectExecutionOutputArgs(BaseModel):
    stream: Literal["stdout", "stderr", "both"] = "both"
    max_chars: int = Field(default=8_000, ge=200, le=50_000)
    run_id: str = Field(default="", max_length=64)


def _spec(name: str, group: str, description: str, model: type[BaseModel], **kw: Any) -> ToolSpec:
    return ToolSpec(name=name, group=group, description=description, args_model=model, **kw)


TOOL_SPECS: dict[str, ToolSpec] = {
    spec.name: spec
    for spec in [
        _spec("create_word", "documents",
              "Tạo file Word .docx từ nội dung văn bản (tiếng Việt, Markdown đơn giản, "
              "công thức LaTeX trong $...$ tự render thành ảnh công thức).",
              CreateWordArgs, path_fields=("output",), writes=True),
        _spec("edit_word", "documents",
              "Sửa file .docx có sẵn: thay thế chuỗi hoặc thêm đoạn.",
              EditWordArgs, path_fields=("path", "output"), writes=True),
        _spec("create_pdf", "documents",
              "Tạo PDF với font tiếng Việt từ nội dung văn bản; công thức LaTeX trong $...$ "
              "tự render thành ảnh công thức.",
              CreatePdfArgs, path_fields=("output",), writes=True),
        _spec("convert_word_to_pdf", "documents",
              "Chuyển .docx sang .pdf.",
              ConvertWordToPdfArgs, path_fields=("path", "output"), writes=True),
        _spec("create_excel", "documents",
              "Tạo file .xlsx gồm nhiều sheet với dữ liệu dạng bảng.",
              CreateExcelArgs, path_fields=("filename",), writes=True),
        _spec("edit_excel", "documents",
              "Sửa .xlsx: thêm dòng, cập nhật ô, xoá dòng, thêm sheet.",
              EditExcelArgs, path_fields=("path",), writes=True),
        _spec("create_powerpoint", "documents",
              "Tạo slide .pptx.",
              CreatePowerpointArgs, path_fields=("filename",), writes=True),
        _spec("create_text_file", "documents",
              "Tạo hoặc ghi file văn bản thuần .txt/.md/.csv/.json.",
              CreateTextFileArgs, path_fields=("path",), writes=True),
        _spec("read_document", "documents",
              "Trích văn bản từ docx/pdf/xlsx/pptx/txt/md.",
              ReadDocumentArgs),
        _spec("extract_pdf_text", "documents",
              "Trích văn bản từ PDF, có thể chọn trang.",
              ExtractPdfTextArgs),
        _spec("summarize_document", "documents",
              "Đọc tài liệu và trả nội dung để bạn tóm tắt.",
              SummarizeDocumentArgs),
        _spec("list_files", "files", "Liệt kê file trong workspace.", ListFilesArgs,
              path_fields=("path",)),
        _spec("read_file", "files", "Đọc nội dung file văn bản trong workspace.", ReadFileArgs,
              path_fields=("path",)),
        _spec("write_file", "files", "Ghi file văn bản vào workspace.", WriteFileArgs,
              path_fields=("path",), writes=True),
        _spec("rename_file", "files", "Đổi tên hoặc di chuyển file trong workspace.",
              RenameFileArgs, path_fields=("source", "target"), writes=True),
        _spec("delete_file", "files", "Xoá file/thư mục trong workspace.", DeleteFileArgs,
              path_fields=("path",), writes=True),
        _spec("create_folder", "files", "Tạo thư mục trong workspace.", CreateFolderArgs,
              path_fields=("path",), writes=True),
        _spec("create_zip", "files", "Nén các file thành .zip.", CreateZipArgs,
              path_fields=("paths", "target"), writes=True),
        _spec("extract_zip", "files", "Giải nén .zip vào workspace (chống Zip Slip/Zip Bomb).",
              ExtractZipArgs, path_fields=("path", "destination"), writes=True),
        _spec("search_files", "files", "Tìm file theo tên hoặc nội dung.", SearchFilesArgs,
              path_fields=("path",)),
        _spec("get_file_info", "files", "Thông tin một file: kích thước, loại, ngày sửa.",
              GetFileInfoArgs, path_fields=("path",)),
        _spec("create_python_script", "code", "Lưu một file .py vào scripts/.",
              CreatePythonScriptArgs, path_fields=("filename",), writes=True),
        _spec("run_python", "code", "Chạy Python trong sandbox cách ly.", RunPythonArgs,
              path_fields=("path",), writes=True),
        _spec("create_javascript_file", "code", "Lưu một file .js vào scripts/.",
              CreatePythonScriptArgs, path_fields=("filename",), writes=True),
        _spec("run_javascript", "code", "Chạy JavaScript (Node.js) trong sandbox cách ly.",
              RunJavascriptArgs, path_fields=("path",), writes=True),
        _spec("run_tests", "code", "Chạy bộ test pytest cho file/thư mục test.", RunTestsArgs,
              path_fields=("path",), writes=True),
        _spec("inspect_execution_output", "code",
              "Xem lại output của lần chạy gần nhất.", InspectExecutionOutputArgs),
    ]
}

ALL_TOOL_NAMES = tuple(sorted(TOOL_SPECS))
