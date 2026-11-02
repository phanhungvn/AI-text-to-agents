"""Mandatory test 1 — Vietnamese Word document plus PDF output.

Runs at the runtime level so the result does not depend on which model is
configured, and adds an end-to-end agent turn that is only executed when an AI
provider is configured (marker ``agent``).
"""
from __future__ import annotations

import io
import zipfile

import pytest

from app.sandbox.client import SandboxClient

from helpers import BASE_URL, call_tool, require_ai, unique_path

VI_TEXT = (
    "# Báo cáo thực tập\n"
    "Người thực hiện: Nguyễn Văn A — lớp CNTT khóa 2024.\n"
    "## 1. Tóm tắt\n"
    "Nội dung báo cáo trình bày quá trình tìm hiểu hệ thống, gồm các vấn đề về "
    "độ trễ, tối ưu bộ nhớ và an toàn dữ liệu cho người dùng cuối.\n"
    "- Đánh giá hiện trạng tại doanh nghiệp\n"
    "- Đề xuất giải pháp tự động hoá\n"
    "## 2. Kết luận\n"
    "Giải pháp giúp giảm 35% thời gian xử lý và nâng cao trải nghiệm người dùng.\n"
)


@pytest.mark.asyncio
async def test_create_word_with_vietnamese(runtime, sandbox_manager: SandboxClient):
    session_id = await runtime()
    path = unique_path("baocao", ".docx")
    filename = path.split("/")[-1]
    result = await call_tool(sandbox_manager, session_id, "create_word", {
        "filename": filename, "title": "Báo cáo thực tập", "content": VI_TEXT,
        "output": "outputs",
    })
    assert result["ok"], result
    artifact = result["artifacts"][0]
    assert artifact.startswith("outputs/")

    raw = await sandbox_manager.read(session_id, artifact)
    assert raw[:2] == b"PK", "file Word phải là zip OOXML"
    # The body is deflate-compressed, so the diacritics have to be read out of the zip.
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        body = archive.read("word/document.xml")
    assert "Người thực hiện".encode() in body
    assert "người dùng".encode() in body


MATH_TEXT = (
    "# Bộ Bài Tập Toán 10\n"
    "Bài 1: Phương trình $x^2 - 3x + 2 = 0$ có hai nghiệm.\n"
    "Bài 2: Cho $A = \\{x \\in \\mathbb{R} \\mid -3 \\le x < 5\\}$ và $B = (-1; 7]$.\n"
    "Bài 3: Giải bất phương trình $$\\frac{\\sqrt{x+1}}{x-2} \\ge 0$$\n"
    "Bài 4: Giá bán là $5 và $10 cho mỗi cuốn vở.\n"
)


@pytest.mark.asyncio
async def test_latex_becomes_a_formula_not_source_code(runtime,
                                                       sandbox_manager: SandboxClient):
    """A worksheet opened in Word must show formulas, not `\\frac{...}{...}`."""
    session_id = await runtime()
    docx = await call_tool(sandbox_manager, session_id, "create_word", {
        "filename": "toan-10.docx", "title": "Bộ Bài Tập Toán 10",
        "content": MATH_TEXT, "output": "outputs",
    })
    assert docx["ok"], docx
    raw = await sandbox_manager.read(session_id, docx["artifacts"][0])
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        media = [name for name in archive.namelist() if name.startswith("word/media/")]
        body = archive.read("word/document.xml").decode("utf-8")
    assert len(media) >= 4, f"công thức không thành ảnh: {media}"
    for leftover in ("\\frac", "\\mathbb", "$x^2$", "\\ge"):
        assert leftover not in body, f"LaTeX còn nguyên trong Word: {leftover}"
    # Money is not a formula: the $ pairs around prices stay exactly as written.
    assert "$5 và $10" in body

    pdf = await call_tool(sandbox_manager, session_id, "create_pdf", {
        "filename": "toan-10.pdf", "title": "Bộ Bài Tập Toán 10",
        "content": MATH_TEXT, "output": "outputs", "language": "vi",
    })
    assert pdf["ok"], pdf
    pdf_raw = await sandbox_manager.read(session_id, pdf["artifacts"][0])
    assert pdf_raw[:4] == b"%PDF"
    assert b"/Image" in pdf_raw, "PDF không nhúng ảnh công thức"
    assert b"\\frac" not in pdf_raw


@pytest.mark.asyncio
async def test_create_pdf_with_vietnamese(runtime, sandbox_manager: SandboxClient):
    session_id = await runtime()
    result = await call_tool(sandbox_manager, session_id, "create_pdf", {
        "filename": unique_path("bao-cao", ".pdf").split("/")[-1],
        "title": "Báo cáo thực tập", "content": VI_TEXT, "output": "outputs",
        "language": "vi",
    })
    assert result["ok"], result
    artifact = result["artifacts"][0]
    raw = await sandbox_manager.read(session_id, artifact)
    assert raw[:4] == b"%PDF"
    assert len(raw) > 2_000


@pytest.mark.asyncio
async def test_convert_word_to_pdf(runtime, sandbox_manager: SandboxClient):
    session_id = await runtime()
    docx = await call_tool(sandbox_manager, session_id, "create_word", {
        "filename": "chuyen-doi.docx", "title": "Tài liệu cần chuyển",
        "content": VI_TEXT, "output": "outputs",
    })
    assert docx["ok"], docx
    result = await call_tool(sandbox_manager, session_id, "convert_word_to_pdf", {
        "path": docx["artifacts"][0], "output": "outputs",
    }, timeout_s=180)
    assert result["ok"], result
    produced = [a for a in result["artifacts"] if a.endswith(".pdf")]
    assert produced, result
    raw = await sandbox_manager.read(session_id, produced[0])
    assert raw[:4] == b"%PDF"


@pytest.mark.asyncio
async def test_read_back_the_generated_word(runtime, sandbox_manager: SandboxClient):
    """Round-trip proves the document really contains the Vietnamese text."""
    session_id = await runtime()
    created = await call_tool(sandbox_manager, session_id, "create_word", {
        "filename": "doc-tron.docx", "content": VI_TEXT, "output": "outputs",
    })
    read = await call_tool(sandbox_manager, session_id, "read_document", {
        "path": created["artifacts"][0], "max_chars": 5_000,
    })
    assert read["ok"], read
    assert "Báo cáo thực tập" in read["data"]["text"]
    assert "giảm 35% thời gian xử lý" in read["data"]["text"]


@pytest.mark.agent
@pytest.mark.asyncio
async def test_agent_produces_word_and_pdf(admin):
    """End-to-end: the model must reach both artifacts through policy-checked calls."""
    await require_ai(admin)
    session = await admin.create_session("Tạo tài liệu tiếng Việt")
    try:
        events = await admin.send(
            session["id"],
            "Hãy tạo file Word 'Báo cáo tổng kết' bằng tiếng Việt với 3 đoạn, sau đó "
            "chuyển file đó sang PDF. Xác nhận tên file đã tạo.",
        )
        kinds = [e["type"] for e in events]
        assert "final" in kinds, events
        final = next(e for e in events if e["type"] == "final")
        assert len(final["artifacts"]) >= 2, final
        suffixes = {a["rel_path"].rsplit(".", 1)[-1].lower() for a in final["artifacts"]}
        assert {"docx", "pdf"} <= suffixes, suffixes
        denied = [e for e in events if e["type"] == "tool_result" and e["status"] == "denied"]
        assert not denied, denied

        # What the browser needs after a reload, not just during the stream: the sandbox
        # has to be recorded on the session row (a missing sandbox_id makes every download
        # link 404) and the stored artifacts must keep the object shape the chips read.
        detail = await admin.client.get(f"{BASE_URL}/api/sessions/{session['id']}",
                                         headers=admin.headers())
        assert detail.status_code == 200, detail.text[:300]
        body = detail.json()
        assert body["session"]["sandbox_state"] == "running", body["session"]
        stored = [artifact for message in body["messages"] if message.get("meta")
                  for artifact in (message["meta"].get("artifacts") or [])]
        assert stored, detail.text[:300]
        assert all(isinstance(artifact, dict) and artifact.get("rel_path")
                   for artifact in stored), stored

        path = final["artifacts"][0]["rel_path"]
        token = await admin.client.get(f"{BASE_URL}/api/sessions/{session['id']}/download-token",
                                       params={"path": path}, headers=admin.headers())
        assert token.status_code == 200, token.text[:300]
        raw = await admin.client.get(f"{BASE_URL}{token.json()['url']}")
        assert raw.status_code == 200, (raw.status_code, raw.text[:300])
        assert len(raw.content) > 1_000, (path, len(raw.content))
    finally:
        await admin.delete_session(session["id"])
