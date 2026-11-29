"""
Tests for the 0.29.0 cleanup:

- the monitor service no longer writes to /etc/pihole-sentinel
- removed scripts and the archived container PoC stay out of the tree
"""

from pathlib import Path

REPO_ROOT = Path(__file__).parent.parent


def test_monitor_unit_cannot_write_etc_pihole_sentinel():
    unit = (REPO_ROOT / "systemd" / "pihole-monitor.service").read_text()
    rw = [line for line in unit.splitlines() if line.startswith("ReadWritePaths=")]
    assert rw == ["ReadWritePaths=/opt/pihole-monitor"]


def test_installer_keeps_etc_pihole_sentinel_root_owned():
    text = (REPO_ROOT / "install.py").read_text()
    assert "chown pihole-monitor:pihole-monitor /etc/pihole-sentinel" not in text
    assert "chown root:root /etc/pihole-sentinel" in text
    # Old monitors left a copy of the notification secrets here
    assert text.count("rm -f /etc/pihole-sentinel/notify.conf") == 1
    assert '"rm", "-f", "/etc/pihole-sentinel/notify.conf"' in text


def test_monitor_does_not_write_notify_conf():
    text = (REPO_ROOT / "dashboard" / "monitor.py").read_text()
    assert "/etc/pihole-sentinel/notify.conf" not in text


def test_removed_files_stay_removed():
    for path in [
        "keepalived/scripts/notify.sh",
        "keepalived/notify.conf.example",
        "keepalived/pihole1",
        "keepalived/pihole2",
        "docker/sentinel-node",
        "docker-compose.poc.yml",
        "dashboard/.env.test",
    ]:
        assert not (REPO_ROOT / path).exists(), path


def test_pre_1_0_archived_files_stay_removed():
    """Removed in 0.32.0; retrievable from the git history (see CHANGELOG)."""
    for path in [
        ".github/copilot-instructions.md",
        ".github/MERGE_FLOW.md",
        "docs/development/container-architecture-poc.md",
    ]:
        assert not (REPO_ROOT / path).exists(), path


def test_release_tarball_excludes_development_files():
    attrs = (REPO_ROOT / ".gitattributes").read_text()
    for entry in [
        "tests/",
        "docker/",
        "docker-compose.test.yml",
        "docker-compose.test-nnode.yml",
        "Dockerfile.dev",
        ".github/",
        "docs/development/",
        "CLAUDE.md",
        "PLAN.md",
    ]:
        assert any(line.split()[:2] == [entry, "export-ignore"] for line in attrs.splitlines()), entry
