"""Tests for keepalived/scripts/check_pihole_service.sh using stubbed commands."""

import os
import stat
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "keepalived" / "scripts" / "check_pihole_service.sh"

pytestmark = pytest.mark.unit


def _stub(directory: Path, name: str, body: str) -> None:
    path = directory / name
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _run(tmp_path: Path, ftl_active: bool, dhcp_active: str, port_67_bound: bool) -> int:
    _stub(tmp_path, "systemctl", "exit 0" if ftl_active else "exit 3")
    _stub(tmp_path, "dig", "echo 127.0.0.1")
    _stub(tmp_path, "pihole-FTL", f"echo {dhcp_active}")
    _stub(tmp_path, "ss", "echo 'UNCONN 0 0 0.0.0.0:67'" if port_67_bound else "true")
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}")
    return subprocess.run(["bash", str(SCRIPT)], env=env, check=False).returncode


def test_healthy_when_dhcp_disabled(tmp_path):
    """DNS-only node: DHCP off and port 67 free is healthy."""
    assert _run(tmp_path, ftl_active=True, dhcp_active="false", port_67_bound=False) == 0


def test_unhealthy_when_dhcp_active_but_port_unbound(tmp_path):
    assert _run(tmp_path, ftl_active=True, dhcp_active="true", port_67_bound=False) == 1


def test_healthy_when_dhcp_active_and_port_bound(tmp_path):
    assert _run(tmp_path, ftl_active=True, dhcp_active="true", port_67_bound=True) == 0


def test_unhealthy_when_ftl_inactive(tmp_path):
    assert _run(tmp_path, ftl_active=False, dhcp_active="false", port_67_bound=False) == 1


def test_reads_dhcp_state_via_ftl():
    """Regression: a [dhcp] sed range on pihole.toml matched 'active = true' of later tables."""
    text = SCRIPT.read_text()
    assert "sed -n" not in text
    assert "pihole-FTL --config dhcp.active" in text
