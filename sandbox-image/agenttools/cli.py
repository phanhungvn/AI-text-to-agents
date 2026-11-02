#!/usr/bin/env python3
"""Agent Studio sandbox tool CLI.

Runs as the session's unprivileged user, inside a gVisor sandbox with a
read-only root filesystem and no network. Every path is resolved against
``/workspace`` and rejected if it escapes, so untrusted code and untrusted
arguments share exactly the same containment.

Usage: python3 /opt/agenttools/cli.py <tool> <json-arguments>
Prints one JSON object on stdout.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Any, Callable

ROOT = Path("/workspace")
SUBDIRS = ("inputs", "outputs", "temp", "scripts", "logs")
QUOTA_BYTES = int(os.environ.get("WORKSPACE_QUOTA_MB", "512")) * 1024 * 1024
MAX_ZIP_ENTRIES = 2000
MAX_ZIP_BYTES = 300 * 1024 * 1024
LOG_FILE = ROOT / "logs" / "last_run.json"
MAX_STDIN_BYTES = 2 * 1024 * 1024
DEJAVU = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
DEJAVU_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
PRLIMIT = "/usr/bin/prlimit"
SANDBOX_MEMORY_MB = int(os.environ.get("SANDBOX_MEMORY_MB", "0") or 0)
SANDBOX_PIDS = int(os.environ.get("SANDBOX_PIDS", "0") or 0)
MIN_ADDRESS_SPACE_MB = 600


class ToolError(Exception):
    pass


# --------------------------------------------------------------------- paths
def resolve(raw: Any, *, must_exist: bool = False) -> Path:
    if not isinstance(raw, str) or not raw.strip():
        raise ToolError("Đường dẫn không hợp lệ.")
    candidate = raw.strip().replace("\\", "/")
    parts: list[str] = []
    for segment in candidate.split("/"):
        if segment in ("", "."):
            continue
        if segment == "..":
            raise ToolError("Không cho phép traversal ra ngoài workspace.")
        if not re.match(r"^[^/\x00-\x1f<>:\"|?*]{1,160}$", segment):
            raise ToolError(f"Tên không hợp lệ: {segment[:40]}")
        parts.append(segment)
    if not parts or parts[0] not in SUBDIRS:
        raise ToolError("Đường dẫn phải nằm trong workspace.")
    target = ROOT.joinpath(*parts)
    if target.is_symlink():
        raise ToolError("Không cho phép symlink.")
    try:
        real = target.resolve(strict=False)
        real_root = ROOT.resolve()
    except OSError as exc:
        raise ToolError(f"Không phân giải được đường dẫn: {exc}") from exc
    if real != real_root and real_root not in real.parents:
        raise ToolError("Đường dẫn vượt ra ngoài workspace.")
    if must_exist and not target.exists():
        raise ToolError(f"Không tìm thấy: {candidate}")
    return target


def rel(path: Path) -> str:
    return str(path.resolve().relative_to(ROOT.resolve()))


def output_path(args: dict[str, Any], field: str = "output") -> Path:
    """Join the directory field with 'filename'.

    ``output`` is a directory, but the model frequently writes the whole destination
    there ("output": "outputs/bao-cao.docx"), which would create a directory named like
    a file. When the two agree on a file extension, the explicit path wins.
    """
    raw = str(args.get(field) or "").strip()
    name = str(args.get("filename") or "").strip()
    if not raw:
        raw = f"outputs/{name}" if name else "outputs"
    target = resolve(raw)
    if not name or target.name == name:
        return target
    if target.suffix.lower() == Path(name).suffix.lower():
        return target
    return resolve(f"{rel(target)}/{name}")


def ensure_quota(extra_bytes: int = 0) -> None:
    used = sum(f.stat().st_size for f in ROOT.rglob("*") if f.is_file() and not f.is_symlink())
    if used + extra_bytes > QUOTA_BYTES:
        raise ToolError("Không gian lưu trữ của phiên đã đầy.")


# ------------------------------------------------------------------ content
# ---------------------------------------------------------------- formulas
# A worksheet full of `\$x^2 - 3x + 2 = 0\$` reads as noise in Word. The document
# tools therefore render every LaTeX fragment to a cropped transparent PNG with
# matplotlib's mathtext and place it inline, so the file a teacher opens shows real
# fractions, roots and subscripts. mathtext has no environments, so what it refuses
# (a piecewise definition, a matrix) is re-read as plain unicode instead of being
# handed over as source code.
_MATH_PAT = re.compile(
    r"\$\$(?P<block1>[^$]+?)\$\$"
    r"|\\\[(?P<block2>.+?)\\\]"
    r"|\$(?P<inl1>[^$\n]+?)\$"
    r"|\\\((?P<inl2>[^()\n]+?)\\\)"
)
_MATH_DIR = Path(os.environ.get("MATH_CACHE_DIR", "/tmp/math-formulas"))
DPI = 300


def _looks_like_math(body: str) -> bool:
    """Accept a `$...$` pair only when it is written like a formula.

    The delimiter-adjacent whitespace rule is the one KaTeX and pandoc use, and it is
    what keeps "Giá $100 và $200" as money instead of turning " và " into an image.
    """
    return bool(body) and body == body.strip() and len(body) <= 200


def math_parts(text: str) -> list[tuple[str, str, bool]]:
    """Split one line into ("text", chunk, False) and ("math", latex, is_block) pieces."""
    parts: list[tuple[str, str, bool]] = []
    cursor = 0
    for match in _MATH_PAT.finditer(text):
        body = next((group for name in ("block1", "block2", "inl1", "inl2")
                     if (group := match.group(name)) is not None), "")
        is_block = match.group("block1") is not None or match.group("block2") is not None
        if not _looks_like_math(body):
            continue
        if match.start() > cursor:
            parts.append(("text", text[cursor:match.start()], False))
        parts.append(("math", body.strip(), is_block))
        cursor = match.end()
    if not parts:
        return [("text", text, False)] if text else []
    if cursor < len(text):
        parts.append(("text", text[cursor:], False))
    return parts


def _math_fixups(latex: str) -> str:
    """Spell the aliases LaTeX allows the way mathtext demands."""
    out = latex
    for short, full in (("le", "leq"), ("ge", "geq"), ("ne", "neq"), ("land", "wedge"),
                        ("lor", "vee"), ("rightarrow", "to"), ("gets", "leftarrow")):
        out = re.sub(rf"\\{short}(?![A-Za-z])", rf"\\{full}", out)
    return out


# mathtext has no environments, so a piecewise definition or a matrix cannot be drawn.
# Those still must not reach the teacher as raw LaTeX, so they are re-read as unicode.
_MATH_SYMBOLS = {
    "\\leq": "≤", "\\le": "≤", "\\geq": "≥", "\\ge": "≥", "\\neq": "≠", "\\ne": "≠",
    "\\in": "∈", "\\notin": "∉", "\\subset": "⊂", "\\subseteq": "⊆", "\\cup": "∪",
    "\\cap": "∩", "\\setminus": "\\", "\\emptyset": "∅", "\\varnothing": "∅",
    "\\wedge": "∧", "\\land": "∧", "\\vee": "∨", "\\lor": "∨", "\\neg": "¬",
    "\\forall": "∀", "\\exists": "∃", "\\Rightarrow": "⇒", "\\Leftrightarrow": "⇔",
    "\\to": "→", "\\rightarrow": "→", "\\cdot": "·", "\\times": "×", "\\div": "÷",
    "\\pm": "±", "\\approx": "≈", "\\equiv": "≡", "\\infty": "∞", "\\partial": "∂",
    "\\alpha": "α", "\\beta": "β", "\\gamma": "γ", "\\delta": "δ", "\\lambda": "λ",
    "\\mu": "μ", "\\pi": "π", "\\sigma": "σ", "\\tau": "τ", "\\theta": "θ",
    "\\omega": "ω", "\\phi": "φ", "\\circ": "°", "\\degree": "°", "\\%": "%",
    "\\mid": "|", "\\vert": "|", "\\perp": "⊥", "\\angle": "∠", "\\triangle": "△",
    "\\overrightarrow": "", "\\overline": "",
    "\\sqrt": "√", "\\sum": "Σ", "\\prod": "Π", "\\int": "∫", "\\lim": "lim",
    "\\mathbb{R}": "ℝ", "\\mathbb{N}": "ℕ", "\\mathbb{Z}": "ℤ", "\\mathbb{Q}": "ℚ",
    "\\mathbb{C}": "ℂ",
}
_SUPERSCRIPTS = {"0": "⁰", "1": "¹", "2": "²", "3": "³", "4": "⁴", "5": "⁵", "6": "⁶",
                 "7": "⁷", "8": "⁸", "9": "⁹", "-": "⁻", "+": "⁺", "n": "ⁿ"}
_SUBSCRIPTS = {"0": "₀", "1": "₁", "2": "₂", "3": "₃", "4": "₄", "5": "₅", "6": "₆",
               "7": "₇", "8": "₈", "9": "₉", "-": "₋", "+": "₊"}


def _math_braces(text: str) -> str:
    """Replace one `{...}` group after a command with the group itself."""
    return re.sub(r"\{([^{}]*)\}", r"\1", text)


def math_plain(latex: str) -> str:
    """Read an undrawable formula as plain unicode text, never as raw LaTeX."""
    out = latex.replace(r"\{", "\u0001").replace(r"\}", "\u0002")
    out = re.sub(r"\\(begin|end)\{[^{}]*\}", "", out)
    out = re.sub(r"\\(left|right|displaystyle|,|;|:|!)(?![A-Za-z])", "", out)
    for _ in range(3):  # three passes so \frac{\sqrt{a}}{b} unwraps inner first
        out = re.sub(r"\\sqrt\[([^\]]*)\]\{([^{}]*)\}", r"\1√(\2)", out)
        out = re.sub(r"\\sqrt\{([^{}]*)\}", r"√(\1)", out)
        out = re.sub(r"\\frac\{([^{}]*)\}\{([^{}]*)\}", r"(\1)/(\2)", out)
        out = re.sub(r"\\binom\{([^{}]*)\}\{([^{}]*)\}", r"C(\1, \2)", out)
        out = re.sub(r"\\(text|mathrm|mathbf|boldsymbol|mathit)\{([^{}]*)\}", r"\2", out)
    # Longest command first: `\in` would otherwise eat the head of `\infty`.
    for command in sorted(_MATH_SYMBOLS, key=len, reverse=True):
        out = out.replace(command, _MATH_SYMBOLS[command])
    out = _math_braces(out)
    out = out.replace("\\\\", "; ").replace("&", " | ").replace("$", "")
    out = out.replace("\u0001", "{").replace("\u0002", "}")

    def script(match: re.Match) -> str:
        table = _SUPERSCRIPTS if match.group(1) == "^" else _SUBSCRIPTS
        body = match.group(2) if match.group(2) is not None else match.group(3)
        return "".join(table.get(char, char) for char in (body or ""))

    out = re.sub(r"([\^_])(?:\{([^{}]*)\}|(\S))", script, out)
    return out.strip()


def math_render(latex: str, is_block: bool) -> tuple[Path | None, str | None]:
    """Return (image, plain text) — whichever of the two this formula can become."""
    import hashlib

    for candidate in (latex, _math_fixups(latex)):
        key = hashlib.sha1(f"{is_block}|{candidate}".encode("utf-8")).hexdigest()[:20]
        target = _MATH_DIR / f"{key}.png"
        if target.exists() and target.stat().st_size > 0:
            return target, None
        if _draw_math(candidate, target, is_block):
            return target, None
    return None, math_plain(latex)


def _draw_math(latex: str, target: Path, is_block: bool) -> bool:
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        _MATH_DIR.mkdir(parents=True, exist_ok=True)
        stale = sorted(_MATH_DIR.glob("*.png"), key=lambda path: path.stat().st_mtime)
        if len(stale) > 400:  # a long session must not fill /tmp with old formulas
            for old in stale[: len(stale) - 300]:
                old.unlink(missing_ok=True)
        fig = plt.figure(figsize=(0.1, 0.1))
        fig.text(0, 0, f"${latex}$", fontsize=20 if is_block else 16)
        fig.savefig(target, dpi=DPI, transparent=True, bbox_inches="tight",
                    pad_inches=0.03)
        plt.close(fig)
        return target.exists() and target.stat().st_size > 0
    except Exception:  # noqa: BLE001 - mathtext rejects what it cannot draw
        target.unlink(missing_ok=True)
        return False


def _math_size(path: Path, is_block: bool) -> tuple[float, float]:
    """Natural size of the rendered formula in inches, scaled to sit on a text line."""
    from PIL import Image

    with Image.open(path) as image:
        width_px, height_px = image.size
    scale = 1.0 if is_block else 0.8
    return width_px / DPI * scale, height_px / DPI * scale


_BOLD_PAT = re.compile(r"\*\*([^*\n]+?)\*\*")


def rich_parts(text: str) -> list[tuple[str, str, bool]]:
    """math_parts, then `**bold**` inside the plain pieces."""
    out: list[tuple[str, str, bool]] = []
    for kind, body, is_block in math_parts(text):
        if kind != "text":
            out.append((kind, body, is_block))
            continue
        cursor = 0
        for match in _BOLD_PAT.finditer(body):
            if match.start() > cursor:
                out.append(("text", body[cursor:match.start()], False))
            out.append(("bold", match.group(1), False))
            cursor = match.end()
        if cursor < len(body):
            out.append(("text", body[cursor:], False))
    return out


def _docx_rich(paragraph: Any, text: str, size_pt: float) -> None:
    from docx.shared import Inches, Pt

    for kind, body, is_block in rich_parts(text):
        if kind == "text":
            run = paragraph.add_run(body)
            run.font.size = Pt(size_pt)
            continue
        if kind == "bold":
            run = paragraph.add_run(body)
            run.bold = True
            run.font.size = Pt(size_pt)
            continue
        png, plain = math_render(body, is_block)
        if png is not None:
            width, height = _math_size(png, is_block)
            run = paragraph.add_run()
            if width > 6.2:  # a wide formula scales to the text column, not the page
                run.add_picture(str(png), width=Inches(6.2))
            else:
                run.add_picture(str(png), height=Inches(height))
        else:
            run = paragraph.add_run(plain or body)
            run.italic = True
            run.font.size = Pt(size_pt)


def _pdf_rich(text: str) -> str:
    """ReportLab markup: escaped words plus <img> for each rendered formula."""
    out: list[str] = []
    for kind, body, is_block in rich_parts(text):
        if kind == "text":
            out.append(_esc(body))
            continue
        if kind == "bold":
            out.append(f"<b>{_esc(body)}</b>")
            continue
        png, plain = math_render(body, is_block)
        if png is None:
            out.append(f"<i>{_esc(plain or body)}</i>")
            continue
        width, height = _math_size(png, is_block)
        points_w, points_h = width * 72, height * 72
        if points_w > 440:  # A4 text column at 2 cm margins
            points_h = points_h * 440 / points_w
            points_w = 440
        out.append(f'<img src="{png}" width="{points_w:.1f}" height="{points_h:.1f}"/>')
    return "".join(out)


def blocks(content: str) -> list[tuple[str, str]]:
    parsed: list[tuple[str, str]] = []
    for line in content.replace("\r\n", "\n").split("\n"):
        text = line.strip()
        if not text:
            continue
        if text.startswith("### "):
            parsed.append(("h3", text[4:].strip()))
        elif text.startswith("## "):
            parsed.append(("h2", text[3:].strip()))
        elif text.startswith("# "):
            parsed.append(("h1", text[2:].strip()))
        elif re.match(r"^[-*•] ", text):
            parsed.append(("bullet", text[2:].strip()))
        elif re.match(r"^\d+[.)] ", text):
            parsed.append(("number", re.sub(r"^\d+[.)] ", "", text)))
        else:
            parsed.append(("para", text))
    return parsed


def _unique_docx(path: Path) -> Path:
    if path.exists():
        raise ToolError(f"File đã tồn tại: {rel(path)}. Hãy dùng edit_word để sửa.")
    ensure_quota(64 * 1024)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


# ---------------------------------------------------------------- documents
def create_word(args: dict[str, Any]) -> dict[str, Any]:
    from docx import Document

    target = _unique_docx(output_path(args))
    if target.suffix.lower() != ".docx":
        target = target.with_suffix(".docx")
    doc = Document()
    if args.get("title"):
        doc.add_heading(args["title"], level=0)
    for kind, text in blocks(args["content"]):
        if kind in {"h1", "h2", "h3"}:
            heading = doc.add_heading("", level=int(kind[1]))
            _docx_rich(heading, text, 14)
        elif kind == "bullet":
            bullet = doc.add_paragraph(style="List Bullet")
            _docx_rich(bullet, text, 12)
        elif kind == "number":
            numbered = doc.add_paragraph(style="List Number")
            _docx_rich(numbered, text, 12)
        else:
            para = doc.add_paragraph()
            _docx_rich(para, text, 12)
    doc.save(target)
    return {"ok": True, "message": f"Đã tạo {rel(target)}.", "artifacts": [rel(target)]}


def edit_word(args: dict[str, Any]) -> dict[str, Any]:
    from docx import Document

    source = resolve(args["path"], must_exist=True)
    if source.suffix.lower() != ".docx":
        raise ToolError("edit_word chỉ áp dụng cho file .docx.")
    doc = Document(str(source))
    changed = 0
    for pair in args.get("replace") or []:
        find, with_text = pair["find"], pair["with"]
        for paragraph in doc.paragraphs:
            if find in paragraph.text:
                paragraph.text = paragraph.text.replace(find, with_text)
                changed += 1
        for table in doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    if find in cell.text:
                        cell.text = cell.text.replace(find, with_text)
                        changed += 1
    for text in args.get("append_paragraphs") or []:
        stripped = text.strip()
        if stripped.startswith("## "):
            para = doc.add_heading("", level=2)
            _docx_rich(para, stripped[3:], 14)
        elif stripped.startswith("# "):
            para = doc.add_heading("", level=1)
            _docx_rich(para, stripped[2:], 14)
        elif re.match(r"^[-*•] ", stripped):
            para = doc.add_paragraph(style="List Bullet")
            _docx_rich(para, stripped[2:], 12)
        else:
            para = doc.add_paragraph()
            _docx_rich(para, stripped, 12)
        changed += 1
    if changed == 0:
        raise ToolError("Không có nội dung nào khớp để sửa.")
    target = resolve(args["output"]) if args.get("output") else source
    doc.save(target)
    return {"ok": True, "message": f"Đã sửa {changed} vị trí trong {rel(target)}.",
            "artifacts": [rel(target)]}


def create_pdf(args: dict[str, Any]) -> dict[str, Any]:
    from reportlab.lib.enums import TA_JUSTIFY
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    target = _unique_docx(output_path(args))
    if target.suffix.lower() != ".pdf":
        target = target.with_suffix(".pdf")
    ensure_quota(64 * 1024)

    styles = getSampleStyleSheet()
    if os.path.exists(DEJAVU):
        pdfmetrics.registerFont(TTFont("DejaVu", DEJAVU))
        bold = "DejaVu"
        if os.path.exists(DEJAVU_BOLD):
            pdfmetrics.registerFont(TTFont("DejaVu-Bold", DEJAVU_BOLD))
            bold = "DejaVu-Bold"
        body = ParagraphStyle("vi", parent=styles["BodyText"], fontName="DejaVu", fontSize=11,
                              leading=16, alignment=TA_JUSTIFY)
        heading = ParagraphStyle("vih", parent=styles["Heading1"], fontName=bold, fontSize=15,
                                 leading=20, spaceBefore=10, spaceAfter=6)
        title_style = ParagraphStyle("vit", parent=styles["Title"], fontName=bold, fontSize=20,
                                     leading=26, spaceAfter=12)
        bullet_style = ParagraphStyle("vib", parent=body, leftIndent=14, bulletIndent=4)
    else:  # pragma: no cover - fonts ship in the image
        body = heading = title_style = bullet_style = styles["BodyText"]

    story: list[Any] = []
    if args.get("title"):
        story.append(Paragraph(_esc(args["title"]), title_style))
    for kind, text in blocks(args["content"]):
        safe = _pdf_rich(text)
        if kind in {"h1", "h2", "h3"}:
            story.append(Paragraph(safe, heading))
        elif kind == "bullet":
            story.append(Paragraph("• " + safe, bullet_style))
        elif kind == "number":
            story.append(Paragraph("– " + safe, body))
        else:
            story.append(Paragraph(safe, body))
            story.append(Spacer(1, 0.25 * cm))
    doc = SimpleDocTemplate(str(target), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm,
                            topMargin=2 * cm, bottomMargin=2 * cm,
                            title=args.get("title") or "Tài liệu")
    doc.build(story)
    return {"ok": True, "message": f"Đã tạo {rel(target)}.", "artifacts": [rel(target)]}


def _esc(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace("\n", "<br/>"))


def convert_word_to_pdf(args: dict[str, Any]) -> dict[str, Any]:
    source = resolve(args["path"], must_exist=True)
    if source.suffix.lower() != ".docx":
        raise ToolError("convert_word_to_pdf cần file .docx.")
    out_dir = resolve(args["output"]) if args.get("output") else source.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, HOME="/tmp", TMPDIR="/tmp")
    cmd = [
        "soffice", "--headless", "--norestore", "--invisible",
        "-env:UserInstallation=file:///tmp/lo_profile",
        "--convert-to", "pdf", "--outdir", str(out_dir), str(source),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, env=env,
                              stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as exc:
        raise ToolError("Chuyển đổi PDF quá thời gian cho phép.") from exc
    produced = out_dir / (source.stem + ".pdf")
    if not produced.exists():
        raise ToolError(f"Chuyển đổi thất bại: {(proc.stderr or proc.stdout)[:400]}")
    return {"ok": True, "message": f"Đã chuyển {rel(source)} thành {rel(produced)}.",
            "artifacts": [rel(produced)]}


def create_excel(args: dict[str, Any]) -> dict[str, Any]:
    from openpyxl import Workbook

    target = _unique_docx(output_path(args))
    if target.suffix.lower() != ".xlsx":
        target = target.with_suffix(".xlsx")
    book = Workbook()
    book.remove(book.active)
    for spec in args["sheets"]:
        sheet = book.create_sheet(title=(spec.get("name") or "Sheet")[:31])
        if spec.get("headers"):
            sheet.append(list(spec["headers"]))
        for row in spec.get("rows") or []:
            sheet.append(list(row))
    if not book.sheetnames:
        book.create_sheet("Sheet1")
    book.save(target)
    return {"ok": True, "message": f"Đã tạo {rel(target)}.", "artifacts": [rel(target)]}


def edit_excel(args: dict[str, Any]) -> dict[str, Any]:
    from openpyxl import load_workbook

    target = resolve(args["path"], must_exist=True)
    if target.suffix.lower() != ".xlsx":
        raise ToolError("edit_excel chỉ áp dụng cho file .xlsx.")
    book = load_workbook(target)
    sheet = book[args["sheet"]] if args.get("sheet") and args["sheet"] in book.sheetnames else book.active
    op = args["operation"]
    if op == "append_rows":
        for row in args.get("rows") or []:
            sheet.append(list(row))
    elif op == "update_cell":
        if not args.get("cell"):
            raise ToolError("Cần tham số 'cell' (ví dụ B2).")
        sheet[args["cell"]] = args.get("value")
    elif op == "delete_rows":
        start, end = args.get("row_from") or 0, args.get("row_to") or 0
        if not (1 <= start <= end <= 1_000_000):
            raise ToolError("row_from/row_to không hợp lệ.")
        sheet.delete_rows(start, end - start + 1)
    elif op == "add_sheet":
        name = (args.get("sheet") or "Sheet").strip()[:31] or "Sheet"
        if name in book.sheetnames:
            raise ToolError("Sheet đã tồn tại.")
        book.create_sheet(title=name)
    else:  # pragma: no cover - enum validated upstream
        raise ToolError("operation không được hỗ trợ.")
    book.save(target)
    return {"ok": True, "message": f"Đã cập nhật {rel(target)}.", "artifacts": [rel(target)]}


def create_powerpoint(args: dict[str, Any]) -> dict[str, Any]:
    from pptx import Presentation
    from pptx.util import Inches

    target = _unique_docx(output_path(args))
    if target.suffix.lower() != ".pptx":
        target = target.with_suffix(".pptx")
    prs = Presentation()
    cover = prs.slides.add_slide(prs.slide_layouts[0])
    cover.shapes.title.text = args.get("title") or "Trình bày"
    if len(cover.shapes) > 1 and args.get("subtitle"):
        cover.shapes[1].text = args["subtitle"]
    for spec in args["slides"]:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = spec.get("title") or ""
        body = slide.placeholders[1].text_frame
        bullets = spec.get("bullets") or []
        body.text = bullets[0] if bullets else ""
        for item in bullets[1:]:
            para = body.add_paragraph()
            para.text = item
            para.level = 0
        if spec.get("notes"):
            slide.notes_slide.notes_text_frame.text = spec["notes"]
    prs.save(target)
    _ = Inches  # layout constants reserved for future templates
    return {"ok": True, "message": f"Đã tạo {rel(target)} với {len(args['slides'])} slide.",
            "artifacts": [rel(target)]}


def _extract_text(path: Path, max_chars: int) -> str:
    suffix = path.suffix.lower()
    if suffix == ".docx":
        from docx import Document

        doc = Document(str(path))
        parts = [p.text for p in doc.paragraphs]
        for table in doc.tables:
            for row in table.rows:
                parts.append(" | ".join(cell.text for cell in row.cells))
        text = "\n".join(part for part in parts if part)
    elif suffix == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
    elif suffix == ".xlsx":
        from openpyxl import load_workbook

        book = load_workbook(path, read_only=True, data_only=True)
        lines: list[str] = []
        for name in book.sheetnames:
            lines.append(f"# {name}")
            for row in book[name].iter_rows(values_only=True):
                lines.append(" | ".join("" if c is None else str(c) for c in row))
        text = "\n".join(lines)
    elif suffix == ".pptx":
        from pptx import Presentation

        prs = Presentation(str(path))
        chunks = []
        for index, slide in enumerate(prs.slides, 1):
            items = [shape.text for shape in slide.shapes if getattr(shape, "has_text_frame", False)]
            chunks.append(f"--- Slide {index} ---\n" + "\n".join(t for t in items if t))
        text = "\n".join(chunks)
    elif suffix in {".txt", ".md", ".csv", ".json", ".log", ".py", ".js"}:
        text = path.read_text(encoding="utf-8", errors="replace")
    else:
        raise ToolError(f"Không đọc được định dạng {suffix or '(không có phần mở rộng)'}.")
    return text[:max_chars]


def read_document(args: dict[str, Any]) -> dict[str, Any]:
    path = resolve(args["path"], must_exist=True)
    text = _extract_text(path, args.get("max_chars", 20_000))
    if not text.strip():
        raise ToolError("Tài liệu không chứa văn bản trích xuất được.")
    return {"ok": True, "message": f"Đã đọc {rel(path)}.",
            "data": {"path": rel(path), "chars": len(text), "text": text}}


def extract_pdf_text(args: dict[str, Any]) -> dict[str, Any]:
    from pypdf import PdfReader

    path = resolve(args["path"], must_exist=True)
    if path.suffix.lower() != ".pdf":
        raise ToolError("extract_pdf_text chỉ áp dụng cho PDF.")
    reader = PdfReader(str(path))
    wanted = args.get("pages") or []
    total = len(reader.pages)
    pages = [p for p in wanted if 1 <= p <= total] or list(range(1, min(total, 50) + 1))
    chunks = []
    used = 0
    for number in pages:
        text = reader.pages[number - 1].extract_text() or ""
        chunks.append(f"--- Trang {number} ---\n{text}")
        used += len(text)
        if used >= args.get("max_chars", 20_000):
            break
    return {"ok": True, "message": f"Đã trích {len(pages)} trang từ {rel(path)}.",
            "data": {"path": rel(path), "pages": total, "text": "\n".join(chunks)[: args.get("max_chars", 20_000)]}}


def summarize_document(args: dict[str, Any]) -> dict[str, Any]:
    path = resolve(args["path"], must_exist=True)
    text = _extract_text(path, args.get("max_chars", 8_000))
    return {"ok": True, "message": f"Đã nạp nội dung {rel(path)} để tóm tắt.",
            "data": {"path": rel(path), "chars": len(text), "text": text}}


# -------------------------------------------------------------------- files
def write_text(args: dict[str, Any]) -> dict[str, Any]:
    path = resolve(args["path"])
    content = args.get("content", "")
    data = content.encode()
    if path.exists() and not args.get("append"):
        ensure_quota(max(0, len(data) - path.stat().st_size))
    elif not path.exists():
        ensure_quota(len(data))
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "ab" if args.get("append") else "wb") as handle:
        handle.write(data)
    return {"ok": True, "message": f"Đã ghi {rel(path)} ({len(data)} byte).", "artifacts": [rel(path)]}


def list_files(args: dict[str, Any]) -> dict[str, Any]:
    base = resolve(args.get("path") or "outputs")
    if not base.exists():
        raise ToolError(f"Không tìm thấy thư mục: {args.get('path')}")
    entries = []
    iterator = base.rglob("*") if args.get("recursive") else base.iterdir()
    for item in iterator:
        if item.is_symlink():
            continue
        entries.append({"path": rel(item), "type": "dir" if item.is_dir() else "file",
                        "size": item.stat().st_size if item.is_file() else 0})
        if len(entries) >= args.get("max_entries", 200):
            break
    return {"ok": True, "message": f"{len(entries)} mục trong {rel(base)}.",
            "data": {"entries": sorted(entries, key=lambda e: e["path"])}}


def read_file(args: dict[str, Any]) -> dict[str, Any]:
    path = resolve(args["path"], must_exist=True)
    if path.is_dir():
        raise ToolError("Đây là thư mục, hãy dùng list_files.")
    if path.stat().st_size > args.get("max_bytes", 64_000):
        raise ToolError("File lớn hơn giới hạn đọc; hãy dùng read_document hoặc chạy script.")
    text = path.read_text(encoding="utf-8", errors="replace")
    return {"ok": True, "message": f"Đã đọc {rel(path)}.", "data": {"path": rel(path), "text": text}}


def rename_file(args: dict[str, Any]) -> dict[str, Any]:
    source = resolve(args["source"], must_exist=True)
    target = resolve(args["target"])
    if target.exists():
        raise ToolError("Đích đã tồn tại.")
    ensure_quota(0)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(target))
    return {"ok": True, "message": f"Đã đổi tên thành {rel(target)}.", "artifacts": [rel(target)]}


def delete_file(args: dict[str, Any]) -> dict[str, Any]:
    path = resolve(args["path"], must_exist=True)
    if path == ROOT:
        raise ToolError("Không thể xoá workspace.")
    if path.is_dir():
        if not args.get("recursive"):
            raise ToolError("Thư mục không rỗng; cần recursive=true.")
        if path.relative_to(ROOT).parts[0] != "temp":
            raise ToolError("Chỉ được xoá đệ quy trong temp/.")
        shutil.rmtree(path)
    else:
        path.unlink()
    return {"ok": True, "message": f"Đã xoá {rel(path)}."}


def create_folder(args: dict[str, Any]) -> dict[str, Any]:
    path = resolve(args["path"])
    path.mkdir(parents=True, exist_ok=True)
    return {"ok": True, "message": f"Đã tạo thư mục {rel(path)}.", "artifacts": [rel(path)]}


def create_zip(args: dict[str, Any]) -> dict[str, Any]:
    target = resolve(args["target"])
    if target.suffix.lower() != ".zip":
        target = target.with_suffix(".zip")
    if target.exists():
        raise ToolError("File zip đã tồn tại, hãy đặt tên khác.")
    ensure_quota(1024)
    target.parent.mkdir(parents=True, exist_ok=True)
    added = 0
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for raw in args["paths"]:
            source = resolve(raw, must_exist=True)
            if source.is_dir():
                for item in source.rglob("*"):
                    if item.is_file() and not item.is_symlink():
                        archive.write(item, rel(item))
                        added += 1
            else:
                archive.write(source, rel(source))
                added += 1
    return {"ok": True, "message": f"Đã nén {added} file vào {rel(target)}.", "artifacts": [rel(target)]}


def extract_zip(args: dict[str, Any]) -> dict[str, Any]:
    source = resolve(args["path"], must_exist=True)
    destination = resolve(args.get("destination") or "temp")
    if source.suffix.lower() != ".zip":
        raise ToolError("extract_zip chỉ áp dụng cho .zip.")
    max_entries = int(args.get("max_entries", MAX_ZIP_ENTRIES))
    max_bytes = min(int(args.get("max_total_bytes", MAX_ZIP_BYTES)), MAX_ZIP_BYTES)
    destination.mkdir(parents=True, exist_ok=True)
    count = 0
    total = 0
    written: list[str] = []
    with zipfile.ZipFile(source) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            name = info.filename.replace("\\", "/")
            if name.startswith("/") or ".." in [p for p in name.split("/")]:
                raise ToolError("Zip chứa đường dẫn độc hại nên bị chặn (Zip Slip).")
            count += 1
            total += info.file_size
            if count > max_entries or total > max_bytes:
                raise ToolError("Zip vượt giới hạn số file hoặc dung lượng (Zip Bomb).")
            target = (destination / name).resolve()
            root = destination.resolve()
            if root != target and root not in target.parents:
                raise ToolError("Zip chứa đường dẫn vượt ra ngoài workspace.")
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as handle, open(target, "wb") as out:
                shutil.copyfileobj(handle, out, length=1024 * 256)
            written.append(str(target.relative_to(ROOT.resolve())))
            ensure_quota(info.file_size)
    return {"ok": True, "message": f"Đã giải nén {count} file vào {rel(destination)}.",
            "artifacts": written}


def search_files(args: dict[str, Any]) -> dict[str, Any]:
    base = resolve(args.get("path") or "outputs")
    pattern = args["pattern"]
    glob = args.get("glob") or "*"
    limit = int(args.get("max_results", 100))
    name_hits: list[dict[str, Any]] = []
    content_hits: list[dict[str, Any]] = []
    for item in base.rglob(glob):
        if item.is_symlink() or item.is_dir():
            continue
        if pattern.lower() in item.name.lower():
            name_hits.append({"path": rel(item), "match": "name"})
        elif item.suffix.lower() in {".txt", ".md", ".csv", ".json", ".py", ".js", ".log"}:
            try:
                text = item.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for index, line in enumerate(text.splitlines(), 1):
                if pattern in line:
                    content_hits.append({"path": rel(item), "line": index, "text": line[:200]})
                    break
        if len(name_hits) + len(content_hits) >= limit:
            break
    return {"ok": True, "message": f"Tìm thấy {len(name_hits) + len(content_hits)} kết quả.",
            "data": {"names": name_hits, "content": content_hits}}


def get_file_info(args: dict[str, Any]) -> dict[str, Any]:
    path = resolve(args["path"], must_exist=True)
    st = path.stat()
    return {"ok": True, "message": f"Thông tin {rel(path)}.",
            "data": {"path": rel(path), "size": st.st_size, "is_dir": path.is_dir(),
                     "modified": int(st.st_mtime), "suffix": path.suffix.lower()}}


# --------------------------------------------------------------------- code
def create_script(args: dict[str, Any], suffix: str) -> dict[str, Any]:
    name = args["filename"]
    if not name.lower().endswith(suffix):
        name += suffix
    target = resolve(f"scripts/{name}")
    if target.exists():
        raise ToolError(f"scripts/{name} đã tồn tại. Hãy đổi tên file.")
    data = args["content"].encode()
    ensure_quota(len(data))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return {"ok": True, "message": f"Đã lưu scripts/{target.name}.", "artifacts": [rel(target)]}


def _limits_prefix(argv: list[str], timeout_s: int) -> list[str]:
    """Per-process caps for one user program, prepended to its argv.

    The container's cgroup covers the whole session, so a program that grabs all of it
    is OOM-killed and the exec dies with it. These caps make the runaway fail inside
    itself instead: the allocation raises MemoryError and a fork bomb gets EAGAIN.
    gVisor rejects the fork path CPython takes for ``preexec_fn``, so this has to be an
    external binary, and it only enforces RLIMIT_AS of the limits that matter — RSS is
    ignored, which is what lets a runaway reach the cgroup.
    """
    if not os.path.exists(PRLIMIT):
        return []
    caps = [f"--cpu={timeout_s + 10}"]
    if SANDBOX_PIDS:
        # The guest limit binds first, well inside the host pids cgroup: gVisor turns each
        # guest task into a host thread, so a process cap at the cgroup boundary takes the
        # runtime down with it instead of returning EAGAIN to the program.
        caps.append(f"--nproc={min(SANDBOX_PIDS, 32)}")
    if SANDBOX_MEMORY_MB and "python" in Path(argv[0]).name:
        # gVisor counts reserved address space, and numpy/matplotlib alone reserve close
        # to 600 MB, so a smaller cap would break document tools rather than hogs.
        # V8 reserves even more without using it, so Node.js runs on the cgroup alone.
        caps.append(f"--as={max(int(SANDBOX_MEMORY_MB * 0.8), MIN_ADDRESS_SPACE_MB) * 1024 * 1024}")
    return [PRLIMIT, *caps, "--"]


def _run_interpreter(argv: list[str], timeout_s: int, label: str) -> dict[str, Any]:
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": "/tmp", "TMPDIR": "/tmp", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
        "MPLCONFIGDIR": "/tmp/mpl", "PYTHONDONTWRITEBYTECODE": "1",
        "MATPLOTLIBRC": "/dev/null", "OPENBLAS_NUM_THREADS": "1",
    }
    started = time.monotonic()
    timed_out = False
    # Memory, pid and file-size caps come from the container's cgroup and ulimits; the
    # prlimit prefix adds per-process limits, and this call adds the wall-clock bound
    # plus a kill of the whole process tree.
    proc = subprocess.Popen(
        _limits_prefix(argv, timeout_s) + argv,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
        cwd=str(ROOT), stdin=subprocess.DEVNULL, start_new_session=True,
    )
    try:
        stdout, stderr = proc.communicate(timeout=timeout_s)
        code = proc.returncode
    except subprocess.TimeoutExpired:
        timed_out = True
        code = 124
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()
        stdout, stderr = proc.communicate()
        stderr = (stderr or "") + f"\n{label} bị dừng sau {timeout_s} giây."
    except OSError as exc:
        raise ToolError(f"Không chạy được {label}: {exc}") from exc

    duration = int((time.monotonic() - started) * 1000)
    record = {"argv": argv, "exit_code": code, "stdout": stdout[-100_000:],
              "stderr": stderr[-50_000:], "duration_ms": duration, "timed_out": timed_out,
              "at": int(time.time())}
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    try:
        LOG_FILE.write_text(json.dumps(record, ensure_ascii=False))
    except OSError:
        pass
    produced = _new_outputs_since(started)
    return {"ok": code == 0, "message": f"{label} kết thúc với mã {code} sau {duration} ms.",
            "exit_code": code, "stdout": stdout[-20_000:], "stderr": stderr[-10_000:],
            "timed_out": timed_out, "artifacts": produced,
            "data": {"duration_ms": duration, "run_id": LOG_FILE.name}}


def _new_outputs_since(since: float) -> list[str]:
    found = []
    for item in (ROOT / "outputs").rglob("*") if (ROOT / "outputs").exists() else []:
        if item.is_file() and not item.is_symlink() and item.stat().st_mtime >= since - 0.5:
            found.append(rel(item))
    return sorted(found)[:50]


def _clamp_timeout(args: dict[str, Any], default: int = 60, ceiling: int = 300) -> int:
    """Tool timeout, bounded by the CLI ceiling and by the surrounding exec budget.

    Staying inside EXEC_TIMEOUT_S means the run that times out is reported by this CLI —
    with whatever the program managed to print — instead of the exec being killed and the
    caller receiving nothing.
    """
    requested = min(max(int(args.get("timeout_s", default) or default), 1), ceiling)
    budget = int(os.environ.get("EXEC_TIMEOUT_S", "0") or 0)
    if budget:
        requested = min(requested, max(budget - 6, 1))
    return requested


def run_python(args: dict[str, Any]) -> dict[str, Any]:
    timeout_s = _clamp_timeout(args)
    if args.get("code"):
        script = ROOT / "temp" / f"inline_{int(time.time() * 1000)}.py"
        ensure_quota(len(args["code"].encode()))
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text(args["code"], encoding="utf-8")
        argv = [sys.executable, str(script.relative_to(ROOT))] + list(args.get("args") or [])
    elif args.get("path"):
        script = resolve(args["path"], must_exist=True)
        argv = [sys.executable, str(script)] + list(args.get("args") or [])
    else:
        raise ToolError("Cần 'code' hoặc 'path' để chạy Python.")
    return _run_interpreter(argv, timeout_s, "Python")


def run_javascript(args: dict[str, Any]) -> dict[str, Any]:
    timeout_s = _clamp_timeout(args)
    if args.get("code"):
        script = ROOT / "temp" / f"inline_{int(time.time() * 1000)}.js"
        ensure_quota(len(args["code"].encode()))
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text(args["code"], encoding="utf-8")
        argv = ["/usr/bin/node", str(script.relative_to(ROOT))] + list(args.get("args") or [])
    elif args.get("path"):
        script = resolve(args["path"], must_exist=True)
        argv = ["/usr/bin/node", str(script)] + list(args.get("args") or [])
    else:
        raise ToolError("Cần 'code' hoặc 'path' để chạy JavaScript.")
    return _run_interpreter(argv, timeout_s, "Node.js")


def run_tests(args: dict[str, Any]) -> dict[str, Any]:
    target = resolve(args["path"], must_exist=True)
    if target.suffix.lower() == ".js":
        return _run_interpreter(["/usr/bin/node", "--test", str(target)],
                                _clamp_timeout(args, 120), "Node test")
    return _run_interpreter(
        [sys.executable, "-m", "pytest", "-q", "--no-header", "-p", "no:cacheprovider", str(target)],
        _clamp_timeout(args, 120), "pytest",
    )


def inspect_execution_output(args: dict[str, Any]) -> dict[str, Any]:
    if not LOG_FILE.exists():
        raise ToolError("Chưa có lần chạy nào trong phiên này.")
    record = json.loads(LOG_FILE.read_text())
    stream = args.get("stream", "both")
    limit = int(args.get("max_chars", 8_000))
    payload = {
        "exit_code": record.get("exit_code"),
        "timed_out": record.get("timed_out"),
        "duration_ms": record.get("duration_ms"),
    }
    if stream in {"stdout", "both"}:
        payload["stdout"] = (record.get("stdout") or "")[-limit:]
    if stream in {"stderr", "both"}:
        payload["stderr"] = (record.get("stderr") or "")[-limit:]
    return {"ok": True, "message": "Output của lần chạy gần nhất.", "data": payload}


TOOLS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "create_word": create_word,
    "edit_word": edit_word,
    "create_pdf": create_pdf,
    "convert_word_to_pdf": convert_word_to_pdf,
    "create_excel": create_excel,
    "edit_excel": edit_excel,
    "create_powerpoint": create_powerpoint,
    "create_text_file": write_text,
    "read_document": read_document,
    "extract_pdf_text": extract_pdf_text,
    "summarize_document": summarize_document,
    "list_files": list_files,
    "read_file": read_file,
    "write_file": write_text,
    "rename_file": rename_file,
    "delete_file": delete_file,
    "create_folder": create_folder,
    "create_zip": create_zip,
    "extract_zip": extract_zip,
    "search_files": search_files,
    "get_file_info": get_file_info,
    "create_python_script": lambda a: create_script(a, ".py"),
    "run_python": run_python,
    "create_javascript_file": lambda a: create_script(a, ".js"),
    "run_javascript": run_javascript,
    "run_tests": run_tests,
    "inspect_execution_output": inspect_execution_output,
}


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(json.dumps({"ok": False, "error": "usage: cli.py <tool> <json|->"}))
        return 2
    tool, payload = argv[1], argv[2]
    handler = TOOLS.get(tool)
    if handler is None:
        print(json.dumps({"ok": False, "error": f"tool not available in sandbox: {tool}"}))
        return 2
    try:
        if payload == "-":
            payload = sys.stdin.buffer.read(MAX_STDIN_BYTES + 1).decode("utf-8", "replace")
            if len(payload.encode()) > MAX_STDIN_BYTES:
                raise ToolError("Payload vượt quá giới hạn.")
        args = json.loads(payload)
        if not isinstance(args, dict):
            raise ToolError("arguments must be a JSON object")
        result = handler(args)
    except ToolError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    except Exception as exc:  # noqa: BLE001 - report, never leak a traceback to the model
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"[:600]},
                         ensure_ascii=False))
        return 1
    print(json.dumps({"ok": True, **result}, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
