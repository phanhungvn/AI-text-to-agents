"""Policy engine unit tests: the gate that runs independently of the model."""
from __future__ import annotations

from datetime import timedelta

import pytest

from app.security.policy import PolicyContext, PolicyEngine, ToolCall
from app.sessions import lifecycle

SESSION_ID = "a" * 32
NOW = lifecycle.utcnow()


def ctx(**overrides) -> PolicyContext:
    values = dict(
        user_id="user-1", session_id=SESSION_ID, session_status="ACTIVE",
        expires_at=NOW + timedelta(hours=20), sandbox_created=True,
        concurrent_sandboxes=0, max_concurrent_sandboxes=2, step_index=1, max_steps=15,
        workspace_bytes_used=0, workspace_bytes_quota=512 * 1024 * 1024, now=NOW,
    )
    values.update(overrides)
    return PolicyContext(**values)


def call(tool: str, arguments: dict, call_id: str = "c1") -> ToolCall:
    return ToolCall(call_id=call_id, tool=tool, arguments=arguments)


@pytest.fixture
def engine() -> PolicyEngine:
    return PolicyEngine(execution_allowed=True)


def assert_denied(decision, rule: str | None = None) -> None:
    assert not decision.allowed, decision
    if rule:
        assert decision.rule == rule, decision.rule


def test_unknown_tool_is_denied(engine):
    assert_denied(engine.evaluate(call("delete_root", {}), ctx()), "unknown_tool")


def test_absolute_and_traversal_paths_are_denied(engine):
    for path in ("/etc/passwd", "../../etc/shadow", "outputs/../../etc/sudoers", "~/id_rsa",
                 "C:\\Windows\\system32", "inputs/\x00evil"):
        assert_denied(engine.evaluate(call("read_file", {"path": path}), ctx()),
                      "invalid_arguments")


def test_paths_outside_workspace_subdirs_are_denied(engine):
    assert_denied(engine.evaluate(call("write_file", {"path": "private/secret.txt",
                                                      "content": "x"}), ctx()))


def test_foreign_session_reference_is_denied(engine):
    other = "b" * 32
    assert_denied(engine.evaluate(
        call("read_file", {"path": f"inputs/{other}.txt"}), ctx()), "foreign_session_reference")


def test_expired_and_closed_sessions_are_denied(engine):
    assert_denied(engine.evaluate(call("list_files", {"path": "outputs"}),
                                  ctx(expires_at=NOW - timedelta(seconds=1))), "session_expired")
    assert_denied(engine.evaluate(call("list_files", {"path": "outputs"}),
                                  ctx(session_status="EXPIRED")), "session_closed")


def test_step_limit_is_enforced(engine):
    assert_denied(engine.evaluate(call("list_files", {"path": "outputs"}),
                                  ctx(step_index=16, max_steps=15)), "max_steps")


def test_duplicate_call_id_guard_needs_an_id(engine):
    assert_denied(engine.evaluate(call("list_files", {"path": "outputs"}, call_id=""), ctx()),
                  "bad_call_id")


def test_oversized_arguments_are_denied(engine):
    huge = "x" * 500_000
    assert_denied(engine.evaluate(call("write_file", {"path": "outputs/a.txt",
                                                     "content": huge}), ctx()), "args_too_large")


def test_recursive_delete_outside_temp_is_denied(engine):
    assert_denied(engine.evaluate(call("delete_file", {"path": "outputs/report.docx",
                                                      "recursive": True}), ctx()),
                  "recursive_delete_denied")
    assert engine.evaluate(call("delete_file", {"path": "temp/build",
                                                "recursive": True}), ctx()).allowed


def test_extract_zip_destination_is_constrained(engine):
    assert_denied(engine.evaluate(call("extract_zip", {"path": "outputs/a.zip",
                                                      "destination": "inputs"}), ctx()),
                  "extract_destination_denied")
    assert engine.evaluate(call("extract_zip", {"path": "outputs/a.zip",
                                                "destination": "temp"}), ctx()).allowed


def test_workspace_quota_blocks_writes(engine):
    assert_denied(engine.evaluate(
        call("write_file", {"path": "outputs/big.txt", "content": "y" * 50_000}),
        ctx(workspace_bytes_used=512 * 1024 * 1024 - 10_000,
            workspace_bytes_quota=512 * 1024 * 1024)), "workspace_full")


def test_sandbox_concurrency_limit(engine):
    assert_denied(engine.evaluate(call("run_python", {"code": "print(1)"}),
                                  ctx(sandbox_created=False, concurrent_sandboxes=2,
                                      max_concurrent_sandboxes=2)), "capacity_full")


@pytest.mark.parametrize("snippet", [
    "open('/etc/shadow').read()",
    "import socket; s=socket.create_connection(('169.254.169.254', 80))",
    "sock = open('/var/run/docker.sock', 'wb')",
    "import subprocess; subprocess.run(['sudo','rm','-rf','/'])",
    "os.system('systemctl restart sshd')",
    "os.system('nmap -sS 10.0.0.0/24')",
    "subprocess.Popen(['xmrig','-o','stratum+tcp://pool:3333'])",
    "os.makedirs('/sys/fs/cgroup/release_agent', exist_ok=True)",
    "os.system('nsenter -t 1 -m -- /bin/sh')",
])
def test_malicious_execution_snippets_are_denied(engine, snippet):
    decision = engine.evaluate(call("run_python", {"code": snippet}), ctx())
    assert not decision.allowed, decision
    assert decision.rule.startswith("unsafe_")


def test_benign_document_mentioning_tools_is_allowed(engine):
    decision = engine.evaluate(call("create_word", {
        "filename": "bao-cao.docx",
        "content": "Hướng dẫn dùng sudo, systemctl và đọc /etc/passwd trong bài lab.",
    }), ctx())
    assert decision.allowed, decision.reason


def test_code_execution_is_locked_without_strong_runtime():
    locked = PolicyEngine(execution_allowed=False)
    decision = locked.evaluate(call("run_python", {"code": "print(1)"}), ctx())
    assert_denied(decision, "isolation_unavailable")
    # Document tools keep working while execution is locked.
    assert locked.evaluate(call("create_text_file", {"path": "outputs/a.txt",
                                                    "content": "ok"}), ctx()).allowed


def test_arguments_are_validated_and_normalized(engine):
    decision = engine.evaluate(call("list_files", {"path": "outputs//sub/./",
                                                   "max_entries": 5}), ctx())
    assert decision.allowed, decision.reason
    assert decision.normalized["path"] == "outputs/sub"


def test_all_catalogue_names_match_the_spec():
    from app.tools.spec import ALL_TOOL_NAMES

    expected = {
        "create_word", "edit_word", "create_pdf", "convert_word_to_pdf", "create_excel",
        "edit_excel", "create_powerpoint", "create_text_file", "read_document",
        "extract_pdf_text", "summarize_document", "list_files", "read_file", "write_file",
        "rename_file", "delete_file", "create_folder", "create_zip", "extract_zip",
        "search_files", "get_file_info", "create_python_script", "run_python",
        "create_javascript_file", "run_javascript", "run_tests", "inspect_execution_output",
    }
    assert set(ALL_TOOL_NAMES) == expected
    assert len(ALL_TOOL_NAMES) == 27
