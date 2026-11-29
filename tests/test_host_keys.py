"""Tests for SSH host key verification (S4) and the VRRP router ID (S10)."""

import base64
import hashlib
import subprocess

import pytest

import install

pytestmark = pytest.mark.unit

KEY_A = base64.b64encode(b"\x00\x00\x00\x0bssh-ed25519" + b"A" * 36).decode()
KEY_B = base64.b64encode(b"\x00\x00\x00\x0bssh-ed25519" + b"B" * 36).decode()


@pytest.fixture
def files(tmp_path, monkeypatch):
    sentinel = tmp_path / "sentinel_known_hosts"
    user = tmp_path / "user_known_hosts"
    monkeypatch.setattr(install, "SENTINEL_KNOWN_HOSTS", str(sentinel))
    monkeypatch.setattr(install, "USER_KNOWN_HOSTS", str(user))
    install._verified_hosts.clear()
    yield sentinel, user
    install._verified_hosts.clear()


def _presents(monkeypatch, *keys):
    monkeypatch.setattr(install, "scan_host_keys", lambda host, port: {("ssh-ed25519", k) for k in keys})


def _answer(reply):
    asked = []

    def ask(prompt):
        asked.append(prompt)
        return reply

    return ask, asked


def test_fingerprint_matches_openssh_format():
    blob = base64.b64decode(KEY_A)
    expected = "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")
    assert install.host_key_fingerprint(KEY_A) == expected


def test_known_hosts_name():
    assert install.known_hosts_name("10.0.0.1", "22") == "10.0.0.1"
    assert install.known_hosts_name("10.0.0.1", 2222) == "[10.0.0.1]:2222"


def test_strict_options():
    opts = install.host_key_opts("/x/kh")
    assert "StrictHostKeyChecking=yes" in opts
    assert "UserKnownHostsFile=/x/kh" in opts
    assert not any("accept-new" in o or "=no" in o for o in opts)


@pytest.mark.real_host_keys
def test_new_host_is_saved_only_after_confirmation(files, monkeypatch):
    sentinel, _ = files
    _presents(monkeypatch, KEY_A)
    ask, asked = _answer("no")
    assert install.ensure_host_key("10.0.0.1", "22", ask=ask) is False
    assert not sentinel.exists()
    assert asked

    ask, _ = _answer("yes")
    assert install.ensure_host_key("10.0.0.1", "22", ask=ask) is True
    assert sentinel.read_text() == f"10.0.0.1 ssh-ed25519 {KEY_A}\n"
    assert oct(sentinel.stat().st_mode & 0o777) == "0o600"


@pytest.mark.real_host_keys
def test_eof_on_prompt_means_no(files, monkeypatch):
    _presents(monkeypatch, KEY_A)

    def ask(_prompt):
        raise EOFError

    assert install.ensure_host_key("10.0.0.1", "22", ask=ask) is False


@pytest.mark.real_host_keys
def test_known_matching_key_needs_no_prompt(files, monkeypatch):
    sentinel, _ = files
    sentinel.write_text(f"[10.0.0.1]:2222 ssh-ed25519 {KEY_A}\n")
    _presents(monkeypatch, KEY_A)
    ask, asked = _answer("no")
    assert install.ensure_host_key("10.0.0.1", "2222", ask=ask) is True
    assert not asked


@pytest.mark.real_host_keys
def test_changed_key_is_refused_without_prompt(files, monkeypatch, capsys):
    sentinel, _ = files
    sentinel.write_text(f"10.0.0.1 ssh-ed25519 {KEY_A}\n")
    _presents(monkeypatch, KEY_B)
    ask, asked = _answer("yes")
    assert install.ensure_host_key("10.0.0.1", "22", ask=ask) is False
    assert not asked
    assert "CHANGED" in capsys.readouterr().out


@pytest.mark.real_host_keys
def test_key_trusted_in_users_known_hosts_is_copied(files, monkeypatch):
    sentinel, user = files
    user.write_text(f"10.0.0.1 ssh-ed25519 {KEY_A}\n")
    _presents(monkeypatch, KEY_A)
    ask, asked = _answer("no")
    assert install.ensure_host_key("10.0.0.1", "22", ask=ask) is True
    assert not asked
    assert KEY_A in sentinel.read_text()


@pytest.mark.real_host_keys
def test_unreachable_host_is_not_trusted(files, monkeypatch):
    monkeypatch.setattr(install, "scan_host_keys", lambda host, port: set())
    assert install.ensure_host_key("10.0.0.1", "22", ask=lambda _p: "yes") is False


def test_parse_ignores_comments_markers_and_garbage():
    text = (
        "# 10.0.0.1:22 SSH-2.0-OpenSSH\n"
        f"10.0.0.1 ssh-ed25519 {KEY_A}\n"
        f"@revoked 10.0.0.1 ssh-ed25519 {KEY_B}\n"
        "10.0.0.1 ssh-ed25519 not;base64\n"
        "10.0.0.1 evil-type AAAA\n"
    )
    assert install._parse_key_lines(text) == {("ssh-ed25519", KEY_A)}


def test_known_hosts_lines_rename_port(files):
    sentinel, _ = files
    sentinel.write_text(f"[10.0.0.2]:2222 ssh-ed25519 {KEY_A}\n")
    assert install.known_hosts_lines([("10.0.0.2", "2222")]) == [f"[10.0.0.2]:2222 ssh-ed25519 {KEY_A}"]
    assert install.known_hosts_lines([("10.0.0.2", "2222")], name_port=22) == [f"10.0.0.2 ssh-ed25519 {KEY_A}"]


def test_known_hosts_install_cmd_is_valid_and_quoted():
    c = install.SetupConfig()
    cmd = c.known_hosts_install_cmd("10.0.0.2", [f"10.0.0.2 ssh-ed25519 {KEY_A}"])
    subprocess.run(["bash", "-n", "-c", cmd], check=True)
    assert "ssh-keygen -R 10.0.0.2" in cmd
    with pytest.raises(install.HostKeyNotTrusted):
        c.known_hosts_install_cmd("10.0.0.2", [])


def test_ssh_opts_refuses_untrusted_host(monkeypatch):
    monkeypatch.setattr(install, "ensure_host_key", lambda *a, **k: False)
    with pytest.raises(install.HostKeyNotTrusted):
        install.SetupConfig()._ssh_opts("10.0.0.1", "22")


def test_no_accept_new_left_anywhere():
    from pathlib import Path

    root = Path(__file__).parent.parent
    for rel in ["install.py", "dashboard/monitor.py", "dashboard/sentinel_rollout.py", "sync-pihole-config.sh"]:
        text = (root / rel).read_text()
        assert "StrictHostKeyChecking=accept-new" not in text, rel
        assert "StrictHostKeyChecking=no" not in text, rel


def test_uninstall_removes_peer_host_keys_on_nodes():
    script = install.build_uninstall_script(roles=("node",), peer_ips=["10.0.0.2"])
    assert 'ssh-keygen -R "$ip" -f "$kh"' in script
    assert "10.0.0.2" in script


# ── S10: VRRP router ID ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "value,ok",
    [
        ("1", True),
        ("51", True),
        ("255", True),
        ("0", False),
        ("256", False),
        ("5a", False),
        ("", False),
        ("-1", False),
        (" 51; x", False),
    ],
)
def test_validate_vrrp_router_id(value, ok):
    assert install.SetupConfig.validate_vrrp_router_id(value) is ok


def _conf(router_id=None):
    c = install.SetupConfig()
    c.config.update({"interface": "eth0", "vip": "10.0.0.100", "netmask": "24", "keepalived_password": "abcdefgh"})
    if router_id is not None:
        c.config["vrrp_router_id"] = router_id
    node = {"index": 1, "name": "Pi-Hole Node 1", "state": "MASTER", "priority": 150}
    return c, node


def test_keepalived_conf_uses_router_id():
    c, node = _conf(77)
    assert "virtual_router_id 77" in c._build_keepalived_conf(node)


def test_keepalived_conf_defaults_to_51():
    c, node = _conf()
    assert "virtual_router_id 51" in c._build_keepalived_conf(node)


def test_keepalived_conf_rejects_invalid_router_id():
    c, node = _conf("51\n    garbage")
    with pytest.raises(ValueError):
        c._build_keepalived_conf(node)
