"""
The uninstaller must remove everything Pi-hole Sentinel installs (0.32.0).

install.py keeps one manifest (INSTALL_MANIFEST) of every file, directory,
unit and user it or the updaters create, and every uninstall route runs the
same script built from it. These tests fail when code starts writing a path
that the manifest does not cover, so an uninstall never leaves files behind.
"""

import fnmatch
import re
import subprocess
from pathlib import Path

import pytest

import install

REPO_ROOT = Path(__file__).parent.parent

# Files that install or run on a host
SOURCES = [
    "install.py",
    "dashboard/sentinel_rollout.py",
    "dashboard/monitor.py",
    "sync-pihole-config.sh",
    "bin/pisen",
    *[str(p.relative_to(REPO_ROOT)) for p in (REPO_ROOT / "keepalived" / "scripts").glob("*.sh")],
    *[str(p.relative_to(REPO_ROOT)) for p in (REPO_ROOT / "systemd").glob("*")],
]

PATH_RE = re.compile(r"(?<![\w.$}])/(?:etc|opt|usr/local|var/lib|var/log|var/lock|root)(?:/[A-Za-z0-9_.@*-]+)*")

# Paths that are not Sentinel's: system directories, Pi-hole's own files,
# and the node's generic root SSH key (it may predate Sentinel, so it stays).
NOT_OURS = [
    "/etc/pihole",
    "/etc/pihole/*",
    "/opt/pihole",
    "/opt/pihole/*",
    "/var/log",
    "/var/lib",
    "/usr/local/bin",
    "/usr/local/sbin",
    "/usr/local/lib",
    "/etc/systemd/system",
    "/etc/keepalived",
    "/root/.ssh/id_ed25519*",
    "/root/.ssh/known_hosts",  # shared; the uninstaller removes only the peers' entries
    "/etc/ssh/ssh_host_ed25519_key.pub",  # the host's own key, only read (fingerprint hint)
    "/root/pihole-sentinel-config-*",  # --keep-configs backup, kept on purpose
    "/root",
]


def _manifest():
    files, dirs = [], []
    for part in install.INSTALL_MANIFEST.values():
        files += part["files"]
        dirs += part["dirs"]
    return files, dirs


def _covered(path):
    files, dirs = _manifest()
    if any(fnmatch.fnmatch(path, pat) for pat in NOT_OURS):
        return True
    if any(fnmatch.fnmatch(path, pat) or path == pat for pat in files):
        return True
    # A glob such as /var/log/pihole-monitor.log* found in the source
    if any(fnmatch.fnmatch(pat, path) for pat in files):
        return True
    return any(path == d or path.startswith(d + "/") for d in dirs)


def _source_paths():
    found = {}
    for rel in SOURCES:
        text = (REPO_ROOT / rel).read_text()
        if rel == "install.py":
            # Skip the manifest itself
            start = text.index("# ── Install manifest")
            end = text.index("class SetupConfig:")
            text = text[:start] + text[end:]
        for match in PATH_RE.finditer(text):
            path = match.group(0).rstrip(".")
            found.setdefault(path, rel)
    return found


def test_every_installed_path_is_in_the_manifest():
    missing = {p: src for p, src in _source_paths().items() if not _covered(p)}
    assert not missing, (
        "Paths written by the code but missing from INSTALL_MANIFEST in install.py "
        f"(the uninstaller would leave them behind): {missing}"
    )


def test_manifest_covers_known_components():
    files, dirs = _manifest()
    for path in [
        "/usr/local/bin/pisen",
        "/usr/local/bin/sync-pihole-config.sh",
        "/etc/systemd/system/pihole-sync.timer",
        "/etc/sudoers.d/pihole-sentinel-monitor",
        "/opt/VERSION",
    ]:
        assert path in files, path
    for path in ["/opt/pihole-monitor", "/etc/pihole-sentinel", "/var/lib/pihole-sentinel"]:
        assert path in dirs, path


@pytest.mark.parametrize("keep", [False, True])
def test_uninstall_script_is_valid_bash(keep):
    script = install.build_uninstall_script(keep_configs=keep, peer_ips=["10.0.0.2"])
    subprocess.run(["bash", "-n"], input=script, text=True, check=True)


def test_uninstall_script_never_touches_pihole():
    script = install.build_uninstall_script()
    for forbidden in ["/etc/pihole ", "/etc/pihole/", "pihole-FTL", "apt-get", "apt "]:
        assert forbidden not in script, forbidden


def test_uninstall_script_removes_all_manifest_entries():
    script = install.build_uninstall_script()
    files, dirs = _manifest()
    for path in files + dirs:
        assert path in script, path
    assert "userdel pihole-monitor" in script
    assert "systemctl disable --now keepalived" in script
    for unit in ["pihole-monitor.service", "pihole-sentinel-update.path", "pihole-sync.timer"]:
        assert f"systemctl disable --now {unit}" in script


def test_monitor_only_script_keeps_keepalived():
    script = install.build_uninstall_script(roles=["monitor"])
    assert "keepalived" not in script
    assert "/opt/pihole-monitor" in script


def test_uninstall_script_removes_sentinel_ssh_keys_only():
    script = install.build_uninstall_script(peer_ips=["10.0.0.2"])
    assert "pihole-sentinel-monitor|pihole-sentinel-sync|pihole-sentinel-setup" in script
    assert 'from="10\\.0\\.0\\.2",no-port-forwarding' in script


def test_uninstall_script_rejects_bad_peer_ip():
    with pytest.raises(ValueError):
        install.build_uninstall_script(peer_ips=["10.0.0.2; rm -rf /"])


def test_keep_configs_backs_up_settings_first():
    script = install.build_uninstall_script(keep_configs=True)
    backup = script.index("/root/pihole-sentinel-config-")
    assert backup < script.index("rm -rf -- /opt/pihole-monitor")
    assert "install -d -m 700" in script


def test_cross_node_sync_key_gets_sentinel_comment():
    text = (REPO_ROOT / "install.py").read_text()
    assert "split()[:2] + [SYNC_KEY_COMMENT]" in text


def test_all_uninstall_routes_use_the_same_script():
    text = (REPO_ROOT / "install.py").read_text()
    assert text.count("build_uninstall_script(") == 3  # definition + 2 callers


def test_uninstaller_dry_run_prints_script_and_changes_nothing(capsys, monkeypatch):
    calls = []
    monkeypatch.setattr(install.subprocess, "run", lambda *a, **k: calls.append(a))
    u = install.Uninstaller(dry_run=True)
    assert u.uninstall_local() is True
    assert u.uninstall_remote("10.0.0.2", "root", "22") is True
    out = capsys.readouterr().out
    assert out.count("rm -rf -- /opt/pihole-monitor") == 2
    assert calls == []


def test_local_peer_ips_reads_sentinel_config(tmp_path, monkeypatch):
    env = tmp_path / "keepalived.env"
    env.write_text("PRIMARY_IP=10.0.0.56\nSECONDARY_IP=10.0.0.57\nVIP_ADDRESS=10.0.0.2\nBAD_IP=x; rm\n")
    sync = tmp_path / "sync.conf"
    sync.write_text('SYNC_PEER_IPS="10.0.0.57 10.0.0.226"\n')
    real_open = open

    def fake_open(path, *a, **k):
        mapping = {"/etc/keepalived/.env": env, "/etc/pihole-sentinel/sync.conf": sync}
        if path in mapping:
            return real_open(mapping[path], *a, **k)
        raise OSError(path)

    monkeypatch.setattr("builtins.open", fake_open)
    assert install.Uninstaller.local_peer_ips() == ["10.0.0.226", "10.0.0.56", "10.0.0.57"]
