"""Tests for the virtual IP DNS option that dhcp_control.sh keeps in misc.dnsmasq_lines."""

import json
import os
import stat
import subprocess
from pathlib import Path

import pytest

import install

REPO_ROOT = Path(__file__).parent.parent
SCRIPT = REPO_ROOT / "keepalived" / "scripts" / "dhcp_control.sh"
MARKER = "# pihole-sentinel: hand out the virtual IP as DNS server"

pytestmark = pytest.mark.unit

# Fake pihole-FTL: "--config KEY" prints the stored value, "--config KEY VALUE"
# stores it and logs the write, like the real CLI does for misc.dnsmasq_lines.
FAKE_FTL = """#!/bin/bash
[ "$1" = "--config" ] || exit 2
if [ "$#" -eq 2 ]; then cat "$FTL_STATE"; exit 0; fi
printf '%s' "$3" > "$FTL_STATE"
echo write >> "$FTL_WRITES"
"""


@pytest.fixture
def node(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    ftl = bin_dir / "pihole-FTL"
    ftl.write_text(FAKE_FTL)
    ftl.chmod(ftl.stat().st_mode | stat.S_IXUSR)
    env_file = tmp_path / "keepalived.env"
    env_file.write_text("VIP_ADDRESS=192.168.1.2\nDHCP_ENABLED=true\n")
    state = tmp_path / "lines.json"
    state.write_text("[]")
    writes = tmp_path / "writes"
    writes.touch()

    class Node:
        def run(self, action):
            env = dict(
                os.environ,
                PATH=f"{bin_dir}:{os.environ['PATH']}",
                FTL_STATE=str(state),
                FTL_WRITES=str(writes),
                SENTINEL_ENV_FILE=str(env_file),
            )
            return subprocess.run(["bash", str(SCRIPT), action], env=env, capture_output=True, text=True, check=False)

        def lines(self):
            return json.loads(state.read_text())

        def set_lines(self, lines):
            state.write_text(json.dumps(lines))

        def writes(self):
            return len(writes.read_text().splitlines())

        def set_env(self, text):
            env_file.write_text(text)

    return Node()


def test_ensure_adds_option_and_keeps_user_lines(node):
    node.set_lines(["address=/router.lan/192.168.1.1"])
    node.run("dns-option")
    assert node.lines() == [
        "address=/router.lan/192.168.1.1",
        MARKER,
        "dhcp-option=option:dns-server,192.168.1.2",
    ]


def test_ensure_is_idempotent(node):
    node.run("dns-option")
    node.run("dns-option")
    assert node.writes() == 1
    assert node.lines().count(MARKER) == 1


def test_changed_vip_replaces_the_old_option(node):
    node.run("dns-option")
    node.set_env("VIP_ADDRESS=10.0.0.5\n")
    node.run("dns-option")
    assert node.lines() == [MARKER, "dhcp-option=option:dns-server,10.0.0.5"]


def test_remove_only_touches_sentinel_lines(node):
    user_line = "dhcp-option=option:dns-server,192.168.1.2"  # the user's own, no marker
    node.set_lines([user_line, MARKER, "dhcp-option=option:dns-server,192.168.1.2", "log-dhcp"])
    node.run("remove-dns-option")
    assert node.lines() == [user_line, "log-dhcp"]
    node.run("remove-dns-option")
    assert node.writes() == 1


@pytest.mark.parametrize(
    "env_text",
    ["VIP_ADDRESS=\n", "VIP_ADDRESS=192.168.1.2;reboot\n", "VIP_ADDRESS=$(id)\n", ""],
)
def test_invalid_or_missing_vip_changes_nothing(node, env_text):
    node.set_env(env_text)
    result = node.run("dns-option")
    assert node.writes() == 0
    assert "no valid VIP_ADDRESS" in result.stdout


def test_unreadable_value_changes_nothing(node, tmp_path):
    (tmp_path / "lines.json").write_text("not json")
    result = node.run("dns-option")
    assert node.writes() == 0
    assert "could not read" in result.stdout


def test_missing_pihole_ftl_is_skipped(tmp_path):
    env = dict(os.environ, PATH="/usr/bin:/bin", SENTINEL_ENV_FILE=str(tmp_path / "none"))
    result = subprocess.run(
        ["bash", str(SCRIPT), "remove-dns-option"], env=env, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0
    assert "pihole-FTL not found" in result.stdout


def test_uninstall_script_removes_the_option_on_nodes_only():
    call = "/usr/local/bin/dhcp_control.sh remove-dns-option"
    assert call in install.build_uninstall_script(roles=("node",))
    assert call not in install.build_uninstall_script(roles=("monitor",))
    # It runs before the scripts themselves are deleted
    script = install.build_uninstall_script()
    assert script.index(call) < script.index("rm -f -- /usr/local/bin/dhcp_control.sh")


def test_monitor_command_sets_the_option_when_dhcp_turns_on():
    text = (REPO_ROOT / "keepalived" / "scripts" / "sentinel-monitor-cmd.sh").read_text()
    assert 'DHCP_CONTROL="/usr/local/bin/dhcp_control.sh"' in text
    assert '"$DHCP_CONTROL" dns-option' in text
