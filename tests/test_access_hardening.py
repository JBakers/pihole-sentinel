"""
Tests for the 0.28.0 access hardening:

- the monitor's own SSH key is restricted to one command on every node (S2)
- the installer writes authorized_keys entries idempotently and safely
- the installer's dashboard password hash is accepted by the monitor (S1)
"""

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from install import SetupConfig  # noqa: E402

REPO_ROOT = Path(__file__).parent.parent
MONITOR_CMD = REPO_ROOT / "keepalived" / "scripts" / "sentinel-monitor-cmd.sh"
PUBKEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGxR0Y1T2v3vC8k9m0p+q/r1s2t3u4v5w6x7y8z9A0B1 pihole-sentinel-monitor"


def _make_config(**overrides):
    c = SetupConfig()
    c.config.update(
        {
            "separate_monitor": True,
            "monitor_ip": "10.99.0.20",
            "primary_ip": "10.99.0.10",
            "ssh_key_path": "/root/.ssh/id_pihole_sentinel",
            **overrides,
        }
    )
    return c


# ---------------------------------------------------------------------------
# authorized_keys handling
# ---------------------------------------------------------------------------


def _run_in_home(home, command):
    env = {"HOME": str(home), "PATH": os.environ["PATH"]}
    return subprocess.run(["bash", "-c", command], env=env, capture_output=True, text=True)


class TestAuthorizedKeysInstall:
    def test_rejects_non_key_input(self):
        with pytest.raises(ValueError):
            SetupConfig.authorized_keys_install_cmd("ssh-ed25519 AAAA'; rm -rf / #")
        with pytest.raises(ValueError):
            SetupConfig.authorized_keys_install_cmd("not a key")

    def test_rejects_quotes_in_options(self):
        with pytest.raises(ValueError):
            SetupConfig.authorized_keys_install_cmd(PUBKEY, "command='x'")

    def test_adds_restricted_line_once(self, tmp_path):
        options = 'restrict,from="10.99.0.20",command="/usr/local/bin/sentinel-monitor-cmd"'
        cmd = SetupConfig.authorized_keys_install_cmd(PUBKEY, options)
        assert _run_in_home(tmp_path, cmd).returncode == 0
        assert _run_in_home(tmp_path, cmd).returncode == 0
        lines = (tmp_path / ".ssh" / "authorized_keys").read_text().splitlines()
        assert lines == [f"{options} {PUBKEY}"]
        assert oct((tmp_path / ".ssh" / "authorized_keys").stat().st_mode & 0o777) == "0o600"

    def test_upgrades_old_unrestricted_entry_and_keeps_others(self, tmp_path):
        ssh_dir = tmp_path / ".ssh"
        ssh_dir.mkdir()
        other = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOtherKeyOtherKeyOtherKeyOtherKey0000000 me@laptop"
        (ssh_dir / "authorized_keys").write_text(f"{other}\n{PUBKEY}\n")
        options = 'restrict,from="10.99.0.20",command="/usr/local/bin/sentinel-monitor-cmd"'
        assert _run_in_home(tmp_path, SetupConfig.authorized_keys_install_cmd(PUBKEY, options)).returncode == 0
        lines = (ssh_dir / "authorized_keys").read_text().splitlines()
        assert lines == [other, f"{options} {PUBKEY}"]


class TestMonitorKeyOnNode:
    def test_options_and_sudoers_for_non_root(self, tmp_path):
        c = _make_config()
        key = tmp_path / "id_monitor"
        key.write_text("private")
        Path(f"{key}.pub").write_text(PUBKEY + "\n")
        with patch.object(c, "monitor_key_path", return_value=str(key)), patch.object(c, "remote_exec") as rexec:
            c.install_monitor_key_on_node("10.99.0.11", "pi", "22")
        first = rexec.call_args_list[0][0][3]
        assert 'restrict,from="10.99.0.20",command="/usr/local/bin/sentinel-monitor-cmd"' in first
        sudoers = rexec.call_args_list[1][0][3]
        assert "visudo -cf" in sudoers
        assert "pi ALL=(root) NOPASSWD: /usr/local/bin/sentinel-monitor-cmd set-dhcp true" in sudoers

    def test_root_needs_no_sudoers(self, tmp_path):
        c = _make_config()
        key = tmp_path / "id_monitor"
        key.write_text("private")
        Path(f"{key}.pub").write_text(PUBKEY + "\n")
        with patch.object(c, "monitor_key_path", return_value=str(key)), patch.object(c, "remote_exec") as rexec:
            c.install_monitor_key_on_node("10.99.0.11", "root", "22")
        assert rexec.call_count == 1

    def test_monitor_on_primary_uses_primary_ip(self):
        c = _make_config(separate_monitor=False)
        assert c.monitor_source_ip() == "10.99.0.10"

    def test_rejects_odd_user_names(self, tmp_path):
        c = _make_config()
        key = tmp_path / "id_monitor"
        key.write_text("private")
        Path(f"{key}.pub").write_text(PUBKEY + "\n")
        with patch.object(c, "monitor_key_path", return_value=str(key)), patch.object(c, "remote_exec"):
            with pytest.raises(RuntimeError):
                c.install_monitor_key_on_node("10.99.0.11", "pi;id", "22")


# ---------------------------------------------------------------------------
# sentinel-monitor-cmd (forced command on the nodes)
# ---------------------------------------------------------------------------


@pytest.fixture
def monitor_cmd(tmp_path):
    """Copy of the script that edits a temp .env instead of /etc/keepalived/.env."""
    env_file = tmp_path / "keepalived.env"
    script = tmp_path / "sentinel-monitor-cmd"
    text = MONITOR_CMD.read_text().replace('ENV_FILE="/etc/keepalived/.env"', f'ENV_FILE="{env_file}"')
    # Pretend to be root so the script does not re-exec through sudo
    text = text.replace('if [ "$(id -u)" -ne 0 ]; then', "if false; then")
    script.write_text(text)
    script.chmod(0o755)
    return script, env_file


def _run_cmd(script, args=(), ssh_command=None):
    env = {"PATH": os.environ["PATH"]}
    if ssh_command is not None:
        env["SSH_ORIGINAL_COMMAND"] = ssh_command
    return subprocess.run([str(script), *args], env=env, capture_output=True, text=True)


class TestSentinelMonitorCmd:
    def test_forced_command_sets_dhcp(self, monitor_cmd):
        script, env_file = monitor_cmd
        env_file.write_text("VIP=10.0.0.2\nDHCP_ENABLED=true\n")
        result = _run_cmd(script, ssh_command="/usr/local/bin/sentinel-monitor-cmd set-dhcp false")
        assert result.returncode == 0
        assert env_file.read_text() == "VIP=10.0.0.2\nDHCP_ENABLED=false\n"

    def test_appends_missing_key(self, monitor_cmd):
        script, env_file = monitor_cmd
        env_file.write_text("VIP=10.0.0.2\n")
        assert _run_cmd(script, args=("set-dhcp", "true")).returncode == 0
        assert env_file.read_text().endswith("DHCP_ENABLED=true\n")

    @pytest.mark.parametrize(
        "command",
        [
            "id",
            "set-dhcp true; id",
            "set-dhcp yes",
            "/usr/local/bin/sentinel-monitor-cmd set-dhcp true && reboot",
            "",
        ],
    )
    def test_everything_else_is_refused(self, monitor_cmd, command):
        script, env_file = monitor_cmd
        env_file.write_text("DHCP_ENABLED=true\n")
        result = _run_cmd(script, ssh_command=command)
        assert result.returncode == 2
        assert env_file.read_text() == "DHCP_ENABLED=true\n"

    def test_missing_env_file_exit_3(self, monitor_cmd):
        script, _ = monitor_cmd
        assert _run_cmd(script, args=("set-dhcp", "true")).returncode == 3


# ---------------------------------------------------------------------------
# Dashboard password: installer hash must verify in the monitor
# ---------------------------------------------------------------------------


class TestDashboardPasswordHash:
    def test_installer_hash_matches_monitor_format(self):
        stored = SetupConfig.hash_dashboard_password("installer-pass")
        assert SetupConfig._PASSWORD_HASH_PATTERN.match(stored)
        import hashlib
        import base64

        algo, n, r, p, salt, digest = stored.split(":")
        pad = lambda t: t + "=" * (-len(t) % 4)  # noqa: E731
        actual = hashlib.scrypt(
            b"installer-pass",
            salt=base64.urlsafe_b64decode(pad(salt)),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=32,
        )
        assert actual == base64.urlsafe_b64decode(pad(digest))

    def test_keeps_existing_hash_on_reinstall(self):
        c = _make_config()
        existing = SetupConfig.hash_dashboard_password("old-password")
        with (
            patch.object(c, "_read_existing_monitor_value", return_value=existing),
            patch("builtins.input", return_value=""),
        ):
            c.collect_dashboard_password()
        assert c.config["dashboard_password_hash"] == existing

    def test_asks_until_long_enough_and_matching(self):
        c = _make_config()
        answers = iter(["short", "long-enough-1", "different", "long-enough-1", "long-enough-1"])
        with (
            patch.object(c, "_read_existing_monitor_value", return_value=None),
            patch("install.getpass", side_effect=lambda *_: next(answers)),
        ):
            c.collect_dashboard_password()
        assert c.config["dashboard_password_hash"].startswith("scrypt:")
