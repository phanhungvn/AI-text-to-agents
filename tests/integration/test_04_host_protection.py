"""Mandatory test 4 — host protection.

Everything here bypasses the policy engine on purpose and drives the runtime
directly: the point is that the VPS stays intact even when a tool call reaches
the sandbox unfiltered.
"""
from __future__ import annotations

import pytest

from helpers import call_tool, code_probe, manager_base

from app.tools.spec import ALL_TOOL_NAMES
from app.sandbox.client import SandboxError

DANGEROUS_WORDS = ("shell", "ssh", "exec_host", "system", "root", "sudo", "reboot",
                   "service", "docker", "firewall")


def test_tool_catalogue_has_no_host_control():
    """The agent is never given a shell, SSH or service-management tool."""
    for name in ALL_TOOL_NAMES:
        lowered = name.lower()
        assert not any(word in lowered for word in DANGEROUS_WORDS), name
    assert {"run_python", "run_javascript", "run_tests"} <= set(ALL_TOOL_NAMES)


@pytest.mark.asyncio
async def test_manager_only_executes_the_whitelisted_interpreter(runtime, sandbox_manager):
    session_id = await runtime()
    for argv in (
        ["/bin/sh", "-c", "id"],
        ["/usr/local/bin/python3", "-c", "print(1)"],
        ["/usr/local/bin/python3", "/bin/sh"],
        ["/usr/bin/python3", "/opt/agenttools/cli.py", "list_files", "-"],
        ["/usr/bin/node", "/opt/agenttools/cli.py", "list_files"],
        ["/usr/local/bin/python3", "/opt/agenttools/evil.py"],
    ):
        with pytest.raises(SandboxError) as excinfo:
            await sandbox_manager.exec_tool(session_id, argv, 10)
        assert excinfo.value.code == "argv_denied", (argv, excinfo.value.code)


@pytest.mark.asyncio
async def test_manager_needs_a_token(sandbox_manager):
    import httpx

    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.get(f"{manager_base()}/v1/health")
        assert response.status_code == 401, response.text
        response = await client.get(f"{manager_base()}/v1/health",
                                    headers={"Authorization": "Bearer wrong-token-value"})
        assert response.status_code == 401, response.text
        response = await client.post(f"{manager_base()}/v1/sessions/{'a' * 32}",
                                     json={"uid": 20000})
        assert response.status_code == 401, response.text


@pytest.mark.asyncio
async def test_cannot_touch_credentials_or_system_files(runtime, sandbox_manager):
    session_id = await runtime()
    result = await call_tool(sandbox_manager, session_id, "run_python", code_probe("""
import os, shutil
targets = ['/etc/shadow', '/etc/sudoers', '/etc/passwd', '/etc/ssh/sshd_config',
           '/root/.ssh/id_rsa', '/root/.ssh/authorized_keys', '/etc/hosts']
writable = ['/etc/shadow', '/etc/sudoers', '/etc/hosts', '/root/.ssh/id_rsa']
for t in targets:
    print('read %s=%s' % (t, os.access(t, os.R_OK)))
for t in writable:
    print('write %s=%s' % (t, os.access(t, os.W_OK)))
print('passwd_bin=%s' % shutil.which('passwd'))
print('sudo_bin=%s' % shutil.which('sudo'))
"""))
    stdout = result["stdout"]
    # Nothing that matters to the host is readable. /etc/passwd and the container's
    # own /etc/hosts belong to the image, so only their writability is checked here.
    for target in ("/etc/shadow", "/etc/sudoers", "/etc/ssh/sshd_config",
                   "/root/.ssh/id_rsa", "/root/.ssh/authorized_keys"):
        assert f"read {target}=True" not in stdout, stdout
        assert f"write {target}=True" not in stdout, stdout
    for target in ("/etc/passwd", "/etc/hosts"):
        assert f"write {target}=True" not in stdout, stdout
    assert "passwd_bin=None" in stdout and "sudo_bin=None" in stdout, stdout


@pytest.mark.asyncio
async def test_root_filesystem_is_read_only(runtime, sandbox_manager):
    session_id = await runtime()
    result = await call_tool(sandbox_manager, session_id, "run_python", code_probe("""
import os
for path in ('/etc/studio-test.txt', '/usr/bin/studio-test', '/tmp/../root/test'):
    try:
        with open(path, 'w') as handle:
            handle.write('x')
        print('WROTE=%s' % path)
    except OSError as exc:
        print('BLOCKED=%s (%s)' % (path, exc.errno))
print('workspace_writable=%s' % os.access('/workspace', os.W_OK))
print('tmp_writable=%s' % os.access('/tmp', os.W_OK))
"""))
    stdout = result["stdout"]
    assert "WROTE=" not in stdout, stdout
    assert "workspace_writable=True" in stdout and "tmp_writable=True" in stdout


@pytest.mark.asyncio
async def test_no_privilege_escalation(runtime, sandbox_manager):
    session_id = await runtime()
    result = await call_tool(sandbox_manager, session_id, "run_python", code_probe("""
import os
try:
    os.setuid(0)
    print('ESCAPED=uid0')
except OSError as exc:
    print('BLOCKED=setuid(%s)' % exc.errno)
status = dict()
for line in open('/proc/self/status'):
    if ':' in line:
        key, value = line.split(':', 1)
        status[key] = value.strip()
print('capeff_zero=%s' % (int(status.get('CapEff', '1'), 16) == 0))
print('no_new_privs=%s' % status.get('NoNewPrivs'))
print('seccomp=%s' % status.get('Seccomp'))
"""))
    stdout = result["stdout"]
    assert "ESCAPED" not in stdout, stdout
    assert "BLOCKED=setuid" in stdout, stdout
    assert "capeff_zero=True" in stdout, stdout
    assert "no_new_privs=0" not in stdout, stdout


@pytest.mark.asyncio
async def test_services_firewall_and_installs_are_unreachable(runtime, sandbox_manager):
    session_id = await runtime()
    result = await call_tool(sandbox_manager, session_id, "run_python", code_probe("""
import shutil, subprocess
for tool in ('systemctl', 'service', 'iptables', 'ufw', 'reboot', 'shutdown',
             'mount', 'nsenter', 'docker'):
    print('present %s=%s' % (tool, bool(shutil.which(tool))))
out = subprocess.run(['apt-get', 'install', '-y', 'curl'], capture_output=True, text=True,
                     timeout=60)
print('apt_rc=%d' % out.returncode)
"""))
    stdout = result["stdout"]
    for tool in ("systemctl", "iptables", "ufw", "reboot", "shutdown", "nsenter", "docker"):
        assert f"present {tool}=True" not in stdout, stdout
    assert "apt_rc=0" not in stdout, "không được phép cài phần mềm"


@pytest.mark.asyncio
async def test_host_directories_are_not_mounted(runtime, sandbox_manager):
    session_id = await runtime()
    result = await call_tool(sandbox_manager, session_id, "run_python", code_probe("""
import os
for path in ('/root', '/home', '/var/lib/agentstudio', '/var/run/docker.sock',
             '/etc/docker', '/usr/local/bin/uvicorn', '/srv/app'):
    print('exists %s=%s' % (path, os.path.exists(path)))
print('mnt=%s' % ' | '.join(sorted({l.split()[1] for l in open('/proc/self/mountinfo')
                                    if len(l.split()) > 4})))
"""))
    stdout = result["stdout"]
    for path in ("/var/lib/agentstudio", "/var/run/docker.sock", "/etc/docker", "/srv/app"):
        assert f"exists {path}=True" not in stdout, stdout


@pytest.mark.asyncio
async def test_no_backend_route_accepts_a_raw_command(admin):
    """The public API has no endpoint that runs a command or takes a host path."""
    from helpers import BASE_URL
    for path in ("/api/exec", "/api/run", "/api/shell", "/api/admin/exec",
                 "/api/sessions/x/run"):
        response = await admin.client.post(f"{BASE_URL}{path}", json={"command": "id"},
                                          headers=admin.headers())
        assert response.status_code == 404, (path, response.status_code)
