"""
Tests for the 0.27.3 audit fixes:

- install.py reuses the existing dashboard API key (U1)
- install.py keeps existing sync.conf choices and forces DHCP sync off in
  DNS-only mode (U3)
- notify.sh parses notify.conf as data instead of sourcing it (S8)
- sync-pihole-config.sh no longer uses fixed /tmp paths (S7)
"""

import os
import re
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from install import SetupConfig  # noqa: E402

REPO_ROOT = Path(__file__).parent.parent
VALID_KEY = "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0_-x"


def _make_config(**overrides):
    c = SetupConfig()
    c.config.update(
        {
            "separate_monitor": True,
            "monitor_ip": "10.99.0.20",
            "monitor_ssh_user": "root",
            "monitor_ssh_port": "22",
            "primary_ip": "10.99.0.10",
            "primary_ssh_user": "root",
            "primary_ssh_port": "22",
            "secondary_ip": "10.99.0.11",
            "ssh_key_path": "/root/.ssh/id_pihole_sentinel",
            "nodes": [
                {"index": 1, "ip": "10.99.0.10"},
                {"index": 2, "ip": "10.99.0.11"},
                {"index": 3, "ip": "10.99.0.12"},
            ],
            **overrides,
        }
    )
    return c


# ---------------------------------------------------------------------------
# U1: reuse the existing API key
# ---------------------------------------------------------------------------


class TestReadExistingApiKey:
    def test_remote_key_is_reused(self):
        c = _make_config()
        with patch.object(c, "_ssh_capture", return_value=f"API_KEY={VALID_KEY}\n"):
            assert c._read_existing_api_key() == VALID_KEY

    def test_quoted_remote_key_is_unquoted(self):
        c = _make_config()
        with patch.object(c, "_ssh_capture", return_value=f'API_KEY="{VALID_KEY}"\n'):
            assert c._read_existing_api_key() == VALID_KEY

    def test_malformed_key_is_ignored(self):
        c = _make_config()
        with patch.object(c, "_ssh_capture", return_value="API_KEY=bad key; rm -rf /\n"):
            assert c._read_existing_api_key() is None

    def test_unreachable_monitor_returns_none(self):
        c = _make_config()
        with patch.object(c, "_ssh_capture", return_value=None):
            assert c._read_existing_api_key() is None

    def test_non_root_user_reads_with_sudo(self):
        c = _make_config(monitor_ssh_user="pi")
        with patch.object(c, "_ssh_capture", return_value=None) as cap:
            c._read_existing_api_key()
        assert cap.call_args[0][3].startswith("sudo -n grep")

    def test_local_monitor_reads_env_file(self, tmp_path):
        env = tmp_path / ".env"
        env.write_text(f"PRIMARY_IP=10.0.0.1\nAPI_KEY={VALID_KEY}\n")
        c = _make_config(separate_monitor=False)
        real_open = open

        def fake_open(path, *args, **kwargs):
            if path == "/opt/pihole-monitor/.env":
                return real_open(env, *args, **kwargs)
            return real_open(path, *args, **kwargs)

        with patch("install.os.path.exists", return_value=True), patch("builtins.open", fake_open):
            assert c._read_existing_api_key() == VALID_KEY

    def test_ssh_capture_without_key_returns_none(self):
        c = _make_config(ssh_key_path=None)
        assert c._ssh_capture("10.0.0.1", "root", "22", "true") is None


# ---------------------------------------------------------------------------
# U3: sync.conf choices survive a reinstall; DNS-only disables DHCP sync
# ---------------------------------------------------------------------------


class TestParseSyncConf:
    def test_parses_sync_keys_only(self):
        content = "PRIMARY_IP=1.2.3.4\nSYNC_GRAVITY=false\nSYNC_MAX_BACKUPS=5\n# SYNC_CNAME=false\n"
        assert SetupConfig._parse_sync_conf(content) == {
            "SYNC_GRAVITY": "false",
            "SYNC_MAX_BACKUPS": "5",
        }

    def test_rejects_values_with_shell_characters(self):
        content = 'SYNC_GRAVITY="$(touch /tmp/x)"\nSYNC_CNAME=true;id\n'
        assert SetupConfig._parse_sync_conf(content) == {}

    def test_none_content(self):
        assert SetupConfig._parse_sync_conf(None) == {}


class TestDeploySyncOptions:
    def _deploy(self, tmp_path, monkeypatch, existing, **overrides):
        monkeypatch.chdir(tmp_path)
        c = _make_config(**overrides)
        written = {}

        def fake_copy(local, *args, **kwargs):
            if local.endswith("sync.conf"):
                written["sync.conf"] = Path(local).read_text()

        with (
            patch.object(c, "_ssh_capture", return_value=existing),
            patch.object(c, "create_remote_staging_dir", return_value="/tmp/stage"),
            patch.object(c, "remote_copy", side_effect=fake_copy),
            patch.object(c, "remote_exec"),
            patch.object(c, "cleanup_remote_staging_dir"),
        ):
            assert c.deploy_sync_remote(sync_interval=30) is True
        return dict(line.split("=", 1) for line in written["sync.conf"].splitlines() if line.startswith("SYNC_"))

    def test_dns_only_forces_dhcp_sync_off(self, tmp_path, monkeypatch):
        conf = self._deploy(tmp_path, monkeypatch, existing=None, dhcp_enabled=False)
        assert conf["SYNC_DHCP_LEASES"] == "false"
        assert conf["SYNC_CONFIG_DHCP"] == "false"
        assert conf["SYNC_GRAVITY"] == "true"

    def test_dns_only_overrides_old_dhcp_values(self, tmp_path, monkeypatch):
        existing = "SYNC_DHCP_LEASES=true\nSYNC_CONFIG_DHCP=true\n"
        conf = self._deploy(tmp_path, monkeypatch, existing=existing, dhcp_enabled=False)
        assert conf["SYNC_DHCP_LEASES"] == "false"
        assert conf["SYNC_CONFIG_DHCP"] == "false"

    def test_existing_choices_are_kept(self, tmp_path, monkeypatch):
        existing = "SYNC_GRAVITY=false\nSYNC_CONFIG_DNS=false\nSYNC_MAX_BACKUPS=7\n"
        conf = self._deploy(tmp_path, monkeypatch, existing=existing, dhcp_enabled=True)
        assert conf["SYNC_GRAVITY"] == "false"
        assert conf["SYNC_CONFIG_DNS"] == "false"
        assert conf["SYNC_MAX_BACKUPS"] == "7"
        # DHCP mode: defaults stay as before
        assert conf["SYNC_DHCP_LEASES"] == "true"

    def test_peer_list_contains_all_nodes(self, tmp_path, monkeypatch):
        self._deploy(tmp_path, monkeypatch, existing=None, dhcp_enabled=False)
        text = (tmp_path / "generated_configs" / "sync.conf").read_text()
        assert 'SYNC_PEER_IPS="10.99.0.11 10.99.0.12"' in text


# ---------------------------------------------------------------------------
# S8: notify.sh never sources notify.conf
# ---------------------------------------------------------------------------


def _loader_script():
    text = (REPO_ROOT / "keepalived" / "scripts" / "notify.sh").read_text()
    match = re.search(r"^load_notify_config\(\) \{.*?^\}", text, re.S | re.M)
    assert match, "load_notify_config() not found in notify.sh"
    return match.group(0)


def _run_loader(tmp_path, conf_text, mode=0o600):
    conf = tmp_path / "notify.conf"
    conf.write_text(conf_text)
    os.chmod(conf, mode)
    marker = tmp_path / "pwned"
    script = (
        _loader_script()
        + f'\nload_notify_config "{conf}"; rc=$?\n'
        + 'printf "rc=%s\\nS=%s\\nT=%s\\nN=%s\\nE=%s\\n" "$rc" "$NOTIFY_STARTUP" '
        + '"$TELEGRAM_BOT_TOKEN" "$NTFY_SERVER" "${EVIL:-unset}"\n'
    )
    result = subprocess.run(["bash", "-c", script], capture_output=True, text=True, cwd=tmp_path)
    values = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    return values, marker


@pytest.mark.skipif(not Path("/bin/bash").exists(), reason="bash required")
class TestNotifyConfigLoader:
    def test_values_are_loaded_and_unescaped(self, tmp_path):
        values, _ = _run_loader(
            tmp_path,
            'NOTIFY_STARTUP="true"\n'
            'TELEGRAM_BOT_TOKEN="ab\\$c\\"d\\\\e\\!f"\n'
            'NTFY_SERVER="https://ntfy.sh"  # Optional\n',
        )
        assert values["rc"] == "0"
        assert values["S"] == "true"
        assert values["T"] == 'ab$c"d\\e!f'
        assert values["N"] == "https://ntfy.sh"

    def test_commands_in_config_are_not_executed(self, tmp_path):
        values, marker = _run_loader(
            tmp_path,
            'TELEGRAM_BOT_TOKEN="$(touch pwned)"\n' "$(touch pwned)\n" "`touch pwned`\n" 'EVIL="x"\n',
        )
        assert not marker.exists()
        assert values["T"] == "$(touch pwned)"
        assert values["E"] == "unset"

    def test_world_writable_config_is_refused(self, tmp_path):
        values, _ = _run_loader(tmp_path, 'NOTIFY_STARTUP="true"\n', mode=0o666)
        assert values["rc"] == "1"
        assert values["S"] == ""

    def test_world_readable_config_is_accepted(self, tmp_path):
        values, _ = _run_loader(tmp_path, 'NOTIFY_STARTUP="true"\n', mode=0o644)
        assert values["rc"] == "0"
        assert values["S"] == "true"


# ---------------------------------------------------------------------------
# S7: sync script uses private temp directories
# ---------------------------------------------------------------------------


class TestSyncScriptTempFiles:
    def test_no_fixed_tmp_paths(self):
        text = (REPO_ROOT / "sync-pihole-config.sh").read_text()
        fixed = re.findall(r"/tmp/(?!pihole-sync\\?\.)[\w.]+", text)
        assert fixed == []

    def test_pihole_toml_permissions_not_forced(self):
        text = (REPO_ROOT / "sync-pihole-config.sh").read_text()
        assert not re.search(r"chmod 644[^\n]*pihole\.toml", text)
        assert not re.search(r"chown root:root[^\n]*pihole\.toml", text)

    def test_script_syntax(self):
        result = subprocess.run(
            ["bash", "-n", str(REPO_ROOT / "sync-pihole-config.sh")],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
