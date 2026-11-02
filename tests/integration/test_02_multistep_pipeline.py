"""Mandatory test 2 — multi-step pipeline: Python runs, produces data, chart,
Excel, PDF and a ZIP, all inside one isolated session.
"""
from __future__ import annotations

import pytest

from app.sandbox.client import SandboxClient

from helpers import call_tool

SCRIPT = """
import random
from pathlib import Path

from openpyxl import Workbook
from matplotlib import use
use("Agg")
import matplotlib.pyplot as plt
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

random.seed(7)
rows = [[f"Tháng {m}", random.randint(20, 90)] for m in range(1, 7)]

wb = Workbook()
sheet = wb.active
sheet.title = "Doanh thu"
sheet.append(["Tháng", "Doanh thu"])
for row in rows:
    sheet.append(row)
Path("outputs").mkdir(exist_ok=True)
wb.save("outputs/doanh-thu.xlsx")

months, values = [r[0] for r in rows], [r[1] for r in rows]
fig, ax = plt.subplots(figsize=(6, 3.5), dpi=120)
ax.bar(months, values)
ax.set_title("Doanh thu 6 thang")
fig.savefig("outputs/bieu-do.png")
plt.close(fig)

c = canvas.Canvas("outputs/tong-hop.pdf", pagesize=A4)
c.drawString(50, 800, "Tong hop doanh thu")
for idx, (label, value) in enumerate(rows):
    c.drawString(50, 770 - idx * 20, f"{label}: {value}")
c.save()

print("ROWS=%d" % len(rows))
print("TOTAL=%d" % sum(values))
"""


@pytest.mark.asyncio
async def test_python_excel_chart_pdf_zip(runtime, sandbox_manager: SandboxClient):
    session_id = await runtime()

    saved = await call_tool(sandbox_manager, session_id, "create_python_script", {
        "filename": "pipeline.py", "content": SCRIPT,
    })
    assert saved["ok"], saved
    assert saved["artifacts"][0].startswith("scripts/")

    run = await call_tool(sandbox_manager, session_id, "run_python",
                          {"path": saved["artifacts"][0], "timeout_s": 120}, timeout_s=180)
    assert run["ok"], run
    assert "ROWS=6" in run["stdout"], run["stdout"]
    produced = set(run["artifacts"])
    assert "outputs/doanh-thu.xlsx" in produced
    assert "outputs/bieu-do.png" in produced
    assert "outputs/tong-hop.pdf" in produced

    for path, magic in (("outputs/doanh-thu.xlsx", b"PK"), ("outputs/bieu-do.png", b"\x89PNG"),
                        ("outputs/tong-hop.pdf", b"%PDF")):
        raw = await sandbox_manager.read(session_id, path)
        assert raw[:len(magic)] == magic, path
        assert len(raw) > 500, path

    chart = await sandbox_manager.read(session_id, "outputs/bieu-do.png")
    assert len(chart) > 5_000, "biểu đồ phải là ảnh thật, không phải file rỗng"

    listing = await call_tool(sandbox_manager, session_id, "list_files",
                              {"path": "outputs", "recursive": True})
    assert listing["ok"], listing
    assert {item["path"] for item in listing["data"]["entries"]} >= produced

    zipped = await call_tool(sandbox_manager, session_id, "create_zip", {
        "paths": sorted(produced), "target": "outputs/bo-tai-lieu.zip",
    })
    assert zipped["ok"], zipped
    archive = await sandbox_manager.read(session_id, zipped["artifacts"][0])
    assert archive[:2] == b"PK"


@pytest.mark.asyncio
async def test_run_tests_tool(runtime, sandbox_manager: SandboxClient):
    session_id = await runtime()
    test_file = await call_tool(sandbox_manager, session_id, "create_python_script", {
        "filename": "test_chuan.py",
        "content": "def test_cong():\n    assert 2 + 2 == 4\n\n\n"
                   "def test_tru():\n    assert 10 - 3 == 7\n",
    })
    assert test_file["ok"], test_file
    result = await call_tool(sandbox_manager, session_id, "run_tests",
                             {"path": test_file["artifacts"][0], "timeout_s": 60})
    assert result["ok"], result
    assert "2 passed" in result["stdout"], result["stdout"]


@pytest.mark.asyncio
async def test_javascript_runs(runtime, sandbox_manager: SandboxClient):
    session_id = await runtime()
    result = await call_tool(sandbox_manager, session_id, "run_javascript", {
        "code": "const fs = require('fs');"
                "fs.writeFileSync('outputs/ktq.txt', 'ok ' + (2+2));"
                "console.log('done');"
    })
    assert result["ok"], result
    assert "done" in result["stdout"]
    assert await sandbox_manager.read(session_id, "outputs/ktq.txt") == b"ok 4"


@pytest.mark.agent
@pytest.mark.asyncio
async def test_agent_runs_the_pipeline(admin):
    from helpers import require_ai
    await require_ai(admin)
    session = await admin.create_session("Pipeline nhiều bước")
    try:
        events = await admin.send(
            session["id"],
            "Viết script Python tạo dữ liệu bán hàng 6 tháng, chạy nó, lưu kết quả sang "
            "Excel, vẽ biểu đồ cột thành PNG, rồi tạo PDF tổng hợp và đóng gói tất cả vào "
            "một file ZIP. Báo rõ từng bước đã làm.",
        )
        tool_events = [e for e in events if e["type"] == "tool_result"]
        assert len(tool_events) >= 3, events
        final = next(e for e in events if e["type"] == "final")
        suffixes = {a["rel_path"].rsplit(".", 1)[-1].lower() for a in final["artifacts"]}
        assert "zip" in suffixes or {"xlsx", "pdf"} <= suffixes, suffixes
        assert all(e["status"] != "denied" for e in tool_events), tool_events
    finally:
        await admin.delete_session(session["id"])
