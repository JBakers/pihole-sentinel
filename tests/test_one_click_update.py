"""
Tests for the 0.30.0 one-click update:

- sentinel-update (node): signature, checksum, version and health checks, rollback
- sentinel-monitor-cmd: the update actions only accept a strict version
- sentinel_rollout (monitor, root): request validation, node order, release checks
- monitor API: only a logged-in dashboard session can start an update
- installer: sudoers rule, files and units
"""

import importlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from dashboard import sentinel_rollout as rollout  # noqa: E402
from install import SetupConfig  # noqa: E402

REPO_ROOT = Path(__file__).parent.parent
NODE_UPDATER = REPO_ROOT / "keepalived" / "scripts" / "sentinel-update.sh"
MONITOR_CMD = REPO_ROOT / "keepalived" / "scripts" / "sentinel-monitor-cmd.sh"
VERSION = "9.9.9"

needs_minisign = pytest.mark.skipif(shutil.which("minisign") is None, reason="minisign not installed")


# ---------------------------------------------------------------------------
# A signed fake release on disk (file:// base URL)
# ---------------------------------------------------------------------------


def _make_release(base: Path, version: str = VERSION, comment_version: str = None) -> Path:
    """Build pihole-sentinel-<version>.tar.gz + signed SHA256SUMS under base/rel."""
    keydir = base / "keys"
    keydir.mkdir(parents=True, exist_ok=True)
    pub, key = keydir / "release.pub", keydir / "release.key"
    if not key.exists():
        subprocess.run(
            ["minisign", "-G", "-W", "-p", str(pub), "-s", str(key)],
            check=True,
            capture_output=True,
        )
    src = base / "src" / f"pihole-sentinel-{version}"
    if src.exists():
        shutil.rmtree(src)
    ignore = shutil.ignore_patterns(".git", "tests", "htmlcov", "__pycache__", "*.db", "venv", ".venv")
    shutil.copytree(REPO_ROOT, src, ignore=ignore)
    (src / "VERSION").write_text(f"{version}\n")
    reldir = base / "rel" / f"v{version}"
    reldir.mkdir(parents=True, exist_ok=True)
    tarball = reldir / f"pihole-sentinel-{version}.tar.gz"
    with tarfile.open(tarball, "w:gz") as tar:
        tar.add(src, arcname=f"pihole-sentinel-{version}")
    subprocess.run(
        f"sha256sum {tarball.name} > SHA256SUMS",
        shell=True,
        cwd=reldir,
        check=True,
    )
    subprocess.run(
        [
            "minisign",
            "-S",
            "-s",
            str(key),
            "-m",
            "SHA256SUMS",
            "-t",
            f"pihole-sentinel v{comment_version or version}",
        ],
        cwd=reldir,
        check=True,
        capture_output=True,
        stdin=subprocess.DEVNULL,
    )
    return pub


@pytest.fixture(scope="module")
def release(tmp_path_factory):
    if shutil.which("minisign") is None:
        pytest.skip("minisign not installed")
    base = tmp_path_factory.mktemp("release")
    pub = _make_release(base)
    return SimpleNamespace(base=base, pub=pub, url=f"file://{base / 'rel'}")


# ---------------------------------------------------------------------------
# sentinel-update (node side)
# ---------------------------------------------------------------------------


@pytest.fixture
def node(tmp_path, release):
    root = tmp_path / "root"
    (root / "usr/local/bin").mkdir(parents=True)
    (root / "etc/pihole-sentinel").mkdir(parents=True)
    (root / "etc/keepalived").mkdir(parents=True)
    shutil.copy(release.pub, root / "etc/pihole-sentinel/release-signing.pub")
    (root / "etc/pihole-sentinel/node-version").write_text("0.29.0\n")
    (root / "usr/local/bin/pisen").write_text("#!/bin/bash\necho old\n")
    env = {
        "PATH": os.environ["PATH"],
        "SENTINEL_PREFIX": str(root),
        "SENTINEL_RELEASE_BASE_URL": release.url,
        "SENTINEL_HEALTH_CMD": "true",
        "SENTINEL_SETTLE_SECONDS": "0",
    }
    return SimpleNamespace(root=root, env=env)


def _node_run(node, *args, **env_overrides):
    env = {**node.env, **env_overrides}
    return subprocess.run(["bash", str(NODE_UPDATER), *args], env=env, capture_output=True, text=True)


def _status(node):
    out = _node_run(node, "status").stdout
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


@needs_minisign
class TestNodeUpdater:
    def test_apply_installs_and_records_version(self, node):
        result = _node_run(node, "apply", VERSION)
        assert result.returncode == 0, result.stderr
        bin_dir = node.root / "usr/local/bin"
        assert (bin_dir / "sentinel-update").exists()
        assert (bin_dir / "sentinel-monitor-cmd").exists()
        assert "echo old" not in (bin_dir / "pisen").read_text()
        st = _status(node)
        assert st["version"] == VERSION
        assert st["state"] == "ok"
        assert st["rollback_available"] == "yes"

    def test_node_specific_files_untouched(self, node):
        env_file = node.root / "etc/keepalived/.env"
        env_file.write_text("VIP_ADDRESS=10.0.0.2\nDHCP_ENABLED=false\n")
        assert _node_run(node, "apply", VERSION).returncode == 0
        assert env_file.read_text() == "VIP_ADDRESS=10.0.0.2\nDHCP_ENABLED=false\n"

    def test_sync_script_only_where_installed(self, node):
        assert _node_run(node, "apply", VERSION).returncode == 0
        assert not (node.root / "usr/local/bin/sync-pihole-config.sh").exists()

    def test_rollback_restores_previous(self, node):
        assert _node_run(node, "apply", VERSION).returncode == 0
        assert _node_run(node, "rollback").returncode == 0
        assert (node.root / "usr/local/bin/pisen").read_text() == "#!/bin/bash\necho old\n"
        assert _status(node)["version"] == "0.29.0"
        assert _node_run(node, "rollback").returncode == 5

    @pytest.mark.parametrize("version", ["9.9", "9.9.9;id", "../9.9.9", "", "v9.9.9"])
    def test_invalid_version(self, node, version):
        assert _node_run(node, "apply", version).returncode == 2

    def test_not_newer_is_refused(self, node):
        (node.root / "etc/pihole-sentinel/node-version").write_text(f"{VERSION}\n")
        assert _node_run(node, "apply", VERSION).returncode == 3

    def test_missing_signing_key_is_refused(self, node):
        (node.root / "etc/pihole-sentinel/release-signing.pub").unlink()
        assert _node_run(node, "apply", VERSION).returncode == 3

    def test_unhealthy_node_is_refused(self, node):
        result = _node_run(node, "apply", VERSION, SENTINEL_HEALTH_CMD="false")
        assert result.returncode == 3
        assert "echo old" in (node.root / "usr/local/bin/pisen").read_text()

    def test_failed_health_check_rolls_back(self, node, tmp_path):
        # Healthy before the install, unhealthy after it
        marker = node.root / "etc/pihole-sentinel/node-version"
        health = f'grep -q 0.29.0 "{marker}"'
        result = _node_run(node, "apply", VERSION, SENTINEL_HEALTH_CMD=health)
        assert result.returncode == 1
        assert (node.root / "usr/local/bin/pisen").read_text() == "#!/bin/bash\necho old\n"
        st = _status(node)
        assert st["state"] == "rolled_back"
        assert st["version"] == "0.29.0"

    def test_wrong_key_is_refused(self, node, tmp_path):
        other = tmp_path / "other"
        other.mkdir()
        subprocess.run(
            ["minisign", "-G", "-W", "-p", str(other / "k.pub"), "-s", str(other / "k.key")],
            check=True,
            capture_output=True,
        )
        shutil.copy(other / "k.pub", node.root / "etc/pihole-sentinel/release-signing.pub")
        result = _node_run(node, "apply", VERSION)
        assert result.returncode == 1
        assert "echo old" in (node.root / "usr/local/bin/pisen").read_text()
        assert _status(node)["message"] == "signature check failed"


@needs_minisign
class TestNodeUpdaterTampering:
    def test_tampered_tarball_is_refused(self, tmp_path):
        pub = _make_release(tmp_path)
        tarball = tmp_path / "rel" / f"v{VERSION}" / f"pihole-sentinel-{VERSION}.tar.gz"
        with open(tarball, "ab") as f:
            f.write(b"evil")
        root = tmp_path / "root"
        (root / "usr/local/bin").mkdir(parents=True)
        (root / "etc/pihole-sentinel").mkdir(parents=True)
        shutil.copy(pub, root / "etc/pihole-sentinel/release-signing.pub")
        env = {
            "PATH": os.environ["PATH"],
            "SENTINEL_PREFIX": str(root),
            "SENTINEL_RELEASE_BASE_URL": f"file://{tmp_path / 'rel'}",
            "SENTINEL_HEALTH_CMD": "true",
            "SENTINEL_SETTLE_SECONDS": "0",
        }
        result = subprocess.run(["bash", str(NODE_UPDATER), "apply", VERSION], env=env, capture_output=True, text=True)
        assert result.returncode == 1
        assert "Checksum mismatch" in result.stderr
        assert not (root / "usr/local/bin/sentinel-update").exists()

    def test_signature_for_other_version_is_refused(self, tmp_path):
        # A genuine signature, but over a SHA256SUMS published for another version
        pub = _make_release(tmp_path, comment_version="9.9.8")
        root = tmp_path / "root"
        (root / "usr/local/bin").mkdir(parents=True)
        (root / "etc/pihole-sentinel").mkdir(parents=True)
        shutil.copy(pub, root / "etc/pihole-sentinel/release-signing.pub")
        env = {
            "PATH": os.environ["PATH"],
            "SENTINEL_PREFIX": str(root),
            "SENTINEL_RELEASE_BASE_URL": f"file://{tmp_path / 'rel'}",
            "SENTINEL_HEALTH_CMD": "true",
            "SENTINEL_SETTLE_SECONDS": "0",
        }
        result = subprocess.run(["bash", str(NODE_UPDATER), "apply", VERSION], env=env, capture_output=True, text=True)
        assert result.returncode == 1
        assert "Signature check failed" in result.stderr


# ---------------------------------------------------------------------------
# sentinel-monitor-cmd: update actions
# ---------------------------------------------------------------------------


@pytest.fixture
def monitor_cmd(tmp_path):
    """Copy of the forced command that calls a fake updater and never sudo."""
    calls = tmp_path / "calls"
    fake = tmp_path / "sentinel-update"
    fake.write_text(f'#!/bin/bash\necho "$*" >> "{calls}"\nexit 0\n')
    fake.chmod(0o755)
    text = MONITOR_CMD.read_text()
    text = text.replace('UPDATER="/usr/local/bin/sentinel-update"', f'UPDATER="{fake}"')
    text = text.replace('[ "$(id -u)" -ne 0 ]', "false")
    script = tmp_path / "sentinel-monitor-cmd"
    script.write_text(text)
    script.chmod(0o755)
    return script, calls


def _ssh(script, command):
    env = {"PATH": os.environ["PATH"], "SSH_ORIGINAL_COMMAND": command}
    return subprocess.run([str(script)], env=env, capture_output=True, text=True)


class TestMonitorCmdUpdate:
    @pytest.mark.parametrize(
        "command,expected",
        [
            ("update 0.30.0", "apply 0.30.0"),
            ("/usr/local/bin/sentinel-monitor-cmd update 0.30.0", "apply 0.30.0"),
            ("update-status", "status"),
            ("update-rollback", "rollback"),
        ],
    )
    def test_allowed(self, monitor_cmd, command, expected):
        script, calls = monitor_cmd
        result = _ssh(script, command)
        assert result.returncode == 0, result.stderr
        assert calls.read_text().strip() == expected

    @pytest.mark.parametrize(
        "command",
        [
            "update",
            "update 0.30",
            "update 0.30.0; id",
            "update 0.30.0 extra",
            "update $(id)",
            "update ../../0.30.0",
            "update-status; id",
            "sentinel-update apply 0.30.0",
        ],
    )
    def test_refused(self, monitor_cmd, command):
        script, calls = monitor_cmd
        assert _ssh(script, command).returncode == 2
        assert not calls.exists()


# ---------------------------------------------------------------------------
# sentinel_rollout (monitor side)
# ---------------------------------------------------------------------------


class TestRolloutRequest:
    def _write(self, tmp_path, content):
        p = tmp_path / "request"
        p.write_bytes(content if isinstance(content, bytes) else content.encode())
        return p

    def test_valid_update(self, tmp_path):
        p = self._write(tmp_path, json.dumps({"action": "update", "version": "0.30.0"}))
        assert rollout.read_request(str(p)) == {"action": "update", "version": "0.30.0"}
        assert not p.exists()

    def test_valid_rollback(self, tmp_path):
        p = self._write(tmp_path, json.dumps({"action": "rollback", "x": 1}))
        assert rollout.read_request(str(p)) == {"action": "rollback"}

    @pytest.mark.parametrize(
        "content",
        [
            json.dumps({"action": "update", "version": "0.30"}),
            json.dumps({"action": "update", "version": "0.30.0; id"}),
            json.dumps({"action": "shell", "cmd": "id"}),
            json.dumps(["update"]),
            "not json",
            b"\xff\xfe",
            json.dumps({"action": "update", "version": "0.30.0", "pad": "x" * 400}),
        ],
    )
    def test_invalid_requests_ignored_and_removed(self, tmp_path, content):
        p = self._write(tmp_path, content)
        assert rollout.read_request(str(p)) is None
        assert not p.exists()

    def test_symlink_is_not_followed(self, tmp_path):
        target = tmp_path / "secret"
        target.write_text(json.dumps({"action": "rollback"}))
        link = tmp_path / "request"
        link.symlink_to(target)
        assert rollout.read_request(str(link)) is None
        assert target.exists()

    def test_missing(self, tmp_path):
        assert rollout.read_request(str(tmp_path / "nope")) is None


class TestRolloutNodes:
    def test_load_nodes_validates(self):
        env = {
            "PIHOLE_1_IP": "192.168.178.56",
            "PIHOLE_1_NAME": "pihole1",
            "PIHOLE_2_IP": "not-an-ip",
            "PIHOLE_3_IP": "192.168.178.226",
            "PIHOLE_3_SSH_USER": "pi;id",
            "PIHOLE_4_IP": "192.168.178.57",
            "PIHOLE_4_SSH_PORT": "2222",
            "PIHOLE_4_NAME": "pihole<script>",
        }
        nodes = rollout.load_nodes(env)
        assert [n["ip"] for n in nodes] == ["192.168.178.56", "192.168.178.57"]
        assert nodes[1]["port"] == "2222"
        assert nodes[1]["name"] == "piholescript"

    def test_legacy_format(self):
        nodes = rollout.load_nodes({"PRIMARY_IP": "10.0.0.1", "SECONDARY_IP": "10.0.0.2"})
        assert [n["ip"] for n in nodes] == ["10.0.0.1", "10.0.0.2"]


class FakeCluster:
    """Fake SSH runner: nodes keep a version, VIP flag and health."""

    def __init__(self, nodes, fail_on=None, unhealthy_after=None):
        self.state = {n["ip"]: {"version": "0.29.0", "has_vip": n.get("vip", False), "healthy": True} for n in nodes}
        self.fail_on = fail_on
        self.unhealthy_after = unhealthy_after
        self.updates = []

    def __call__(self, node, command, timeout):
        st = self.state[node["ip"]]
        if command == "update-status":
            out = (
                f"version={st['version']}\nhas_vip={'yes' if st['has_vip'] else 'no'}\n"
                f"healthy={'yes' if st['healthy'] else 'no'}\nrollback_available=yes\n"
            )
            return subprocess.CompletedProcess([], 0, out, "")
        if command.startswith("update "):
            self.updates.append(node["ip"])
            if node["ip"] == self.fail_on:
                return subprocess.CompletedProcess([], 1, "", "boom")
            st["version"] = command.split()[1]
            if node["ip"] == self.unhealthy_after:
                st["healthy"] = False
            return subprocess.CompletedProcess([], 0, "", "")
        if command == "update-rollback":
            st["version"] = "0.29.0"
            return subprocess.CompletedProcess([], 0, "", "")
        return subprocess.CompletedProcess([], 2, "", "refused")


def _nodes():
    return [
        {"ip": "10.0.0.56", "name": "pihole1", "user": "root", "port": "22", "vip": True},
        {"ip": "10.0.0.57", "name": "pihole2", "user": "root", "port": "22"},
        {"ip": "10.0.0.226", "name": "pihole3", "user": "root", "port": "22"},
    ]


def _progress(tmp_path, nodes):
    p = rollout.Progress(str(tmp_path / "rollout.json"), "update", "0.30.0")
    for n in nodes:
        p.add_step(n["ip"], n["name"], "node")
    p.add_step("monitor", "Monitor", "monitor")
    return p


class TestRolloutOrder:
    def test_vip_holder_last(self, tmp_path):
        nodes = _nodes()
        cluster = FakeCluster(nodes)
        progress = _progress(tmp_path, nodes)
        assert rollout.update_nodes(progress, nodes, "0.30.0", cluster, settle=0, sleep=lambda s: None)
        assert cluster.updates == ["10.0.0.57", "10.0.0.226", "10.0.0.56"]
        data = json.loads((tmp_path / "rollout.json").read_text())
        assert [s["state"] for s in data["steps"][:3]] == ["ok", "ok", "ok"]

    def test_stops_at_first_failure(self, tmp_path):
        nodes = _nodes()
        cluster = FakeCluster(nodes, fail_on="10.0.0.57")
        progress = _progress(tmp_path, nodes)
        assert not rollout.update_nodes(progress, nodes, "0.30.0", cluster, settle=0, sleep=lambda s: None)
        assert cluster.updates == ["10.0.0.57"]
        assert progress.data["state"] == "failed"
        assert progress.data["steps"][2]["state"] == "skipped"

    def test_stops_when_unhealthy_after_update(self, tmp_path):
        nodes = _nodes()
        cluster = FakeCluster(nodes, unhealthy_after="10.0.0.57")
        progress = _progress(tmp_path, nodes)
        assert not rollout.update_nodes(progress, nodes, "0.30.0", cluster, settle=0, sleep=lambda s: None)
        assert cluster.updates == ["10.0.0.57"]

    def test_unhealthy_node_blocks_before_any_change(self, tmp_path):
        nodes = _nodes()
        cluster = FakeCluster(nodes)
        cluster.state["10.0.0.226"]["healthy"] = False
        progress = _progress(tmp_path, nodes)
        assert not rollout.update_nodes(progress, nodes, "0.30.0", cluster, settle=0, sleep=lambda s: None)
        assert cluster.updates == []

    def test_unreachable_node_blocks_before_any_change(self, tmp_path):
        nodes = _nodes()
        cluster = FakeCluster(nodes)

        def runner(node, command, timeout):
            if node["ip"] == "10.0.0.226":
                return subprocess.CompletedProcess([], 255, "", "no route")
            return cluster(node, command, timeout)

        progress = _progress(tmp_path, nodes)
        assert not rollout.update_nodes(progress, nodes, "0.30.0", runner, settle=0, sleep=lambda s: None)
        assert cluster.updates == []

    def test_lost_vip_stops(self, tmp_path):
        nodes = _nodes()
        cluster = FakeCluster(nodes)
        cluster.state["10.0.0.56"]["has_vip"] = False
        progress = _progress(tmp_path, nodes)
        assert not rollout.update_nodes(progress, nodes, "0.30.0", cluster, settle=0, sleep=lambda s: None)
        assert cluster.updates == ["10.0.0.56"]
        assert progress.data["message"] == "VIP lost; update stopped"

    def test_already_updated_nodes_skipped(self, tmp_path):
        nodes = _nodes()
        cluster = FakeCluster(nodes)
        cluster.state["10.0.0.57"]["version"] = "0.30.0"
        progress = _progress(tmp_path, nodes)
        assert rollout.update_nodes(progress, nodes, "0.30.0", cluster, settle=0, sleep=lambda s: None)
        assert "10.0.0.57" not in cluster.updates

    def test_rollback_vip_holder_last(self, tmp_path):
        nodes = _nodes()
        cluster = FakeCluster(nodes)
        calls = []

        def runner(node, command, timeout):
            calls.append((node["ip"], command))
            return cluster(node, command, timeout)

        progress = _progress(tmp_path, nodes)
        assert rollout.rollback_nodes(progress, nodes, runner)
        rollbacks = [ip for ip, c in calls if c == "update-rollback"]
        assert rollbacks[-1] == "10.0.0.56"


@needs_minisign
class TestRolloutRelease:
    def test_fetch_release_verifies(self, release, tmp_path):
        src = rollout.fetch_release(VERSION, str(tmp_path), release.url, str(release.pub))
        assert (Path(src) / "dashboard" / "monitor.py").is_file()

    def test_fetch_release_wrong_key(self, release, tmp_path):
        other = tmp_path / "k"
        other.mkdir()
        subprocess.run(
            ["minisign", "-G", "-W", "-p", str(other / "k.pub"), "-s", str(other / "k.key")],
            check=True,
            capture_output=True,
        )
        work = tmp_path / "w"
        work.mkdir()
        with pytest.raises(RuntimeError, match="Signature"):
            rollout.fetch_release(VERSION, str(work), release.url, str(other / "k.pub"))

    def test_safe_extract_rejects_traversal(self, tmp_path):
        tarball = tmp_path / "evil.tar.gz"
        with tarfile.open(tarball, "w:gz") as tar:
            data = b"x"
            info = tarfile.TarInfo("../escape.txt")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        out = tmp_path / "out"
        out.mkdir()
        with pytest.raises(RuntimeError, match="Unsafe path"):
            rollout.safe_extract(str(tarball), str(out))
        assert not (tmp_path / "escape.txt").exists()

    def test_safe_extract_skips_links(self, tmp_path):
        tarball = tmp_path / "link.tar.gz"
        with tarfile.open(tarball, "w:gz") as tar:
            info = tarfile.TarInfo("p/shadow")
            info.type = tarfile.SYMTYPE
            info.linkname = "/etc/shadow"
            tar.addfile(info)
        out = tmp_path / "out"
        out.mkdir()
        rollout.safe_extract(str(tarball), str(out))
        assert not (out / "p" / "shadow").exists()


# ---------------------------------------------------------------------------
# Monitor API
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def monitor(tmp_path_factory):
    import _pytest.monkeypatch

    tmp = tmp_path_factory.mktemp("update_api")
    mp = _pytest.monkeypatch.MonkeyPatch()
    env = {
        "PRIMARY_IP": "10.10.100.10",
        "PRIMARY_PASSWORD": "test_pw",
        "SECONDARY_IP": "10.10.100.20",
        "SECONDARY_PASSWORD": "test_pw",
        "VIP_ADDRESS": "10.10.100.2",
        "DB_PATH": str(tmp / "monitor.db"),
        "API_KEY": "test_api_key_update",
        "NOTIFY_CONFIG_PATH": str(tmp / "notify.json"),
    }
    for k, v in env.items():
        mp.setenv(k, v)
    sys.modules.pop("dashboard.monitor", None)
    mod = importlib.import_module("dashboard.monitor")
    yield mod
    mp.undo()


@pytest.fixture(scope="module")
def client(monitor):
    from fastapi.testclient import TestClient

    with (
        patch.object(monitor, "monitor_loop", new=AsyncMock(return_value=None)),
        patch.object(monitor, "daily_cleanup_loop", new=AsyncMock(return_value=None)),
    ):
        with TestClient(monitor.app, raise_server_exceptions=False) as c:
            yield c


PASSWORD = "correct horse battery"


@pytest.fixture
def updater(monitor, client, tmp_path):
    script = tmp_path / "sentinel_rollout.py"
    script.write_text("#")
    pub = tmp_path / "release.pub"
    pub.write_text("key")
    stored = monitor.hash_dashboard_password(PASSWORD)
    with (
        patch.object(monitor, "UPDATE_REQUEST_FILE", str(tmp_path / "update" / "request")),
        patch.object(monitor, "UPDATE_PROGRESS_FILE", str(tmp_path / "rollout.json")),
        patch.object(monitor, "UPDATER_SCRIPT", str(script)),
        patch.object(monitor, "RELEASE_PUBKEY", str(pub)),
        patch.dict(monitor.CONFIG, {"dashboard_password_hash": stored}),
        patch.dict(monitor._update_cache, {"latest_version": "99.0.0"}),
        patch.object(monitor, "log_event", new=AsyncMock()),
    ):
        monitor.login_attempt_store.clear()
        client.cookies.clear()
        client.cookies.set(monitor.SESSION_COOKIE, monitor.create_session())
        yield SimpleNamespace(request=tmp_path / "update" / "request", progress=tmp_path / "rollout.json")
        client.cookies.clear()
        monitor.login_attempt_store.clear()


class TestUpdateApi:
    def test_status(self, client, updater):
        data = client.get("/api/update/status").json()
        assert data["available"] is True
        assert data["running"] is False

    def test_start_writes_request(self, client, updater):
        resp = client.post("/api/update/start", json={})
        assert resp.status_code == 200, resp.text
        assert json.loads(updater.request.read_text()) == {"action": "update", "version": "99.0.0"}
        assert client.get("/api/update/status").json()["running"] is True

    def test_second_start_conflicts(self, client, updater):
        assert client.post("/api/update/start", json={}).status_code == 200
        assert client.post("/api/update/start", json={}).status_code == 409

    def test_rollback_request(self, client, updater):
        resp = client.post("/api/update/start", json={"action": "rollback"})
        assert resp.status_code == 200
        assert json.loads(updater.request.read_text()) == {"action": "rollback"}

    def test_no_password_needed(self, client, updater):
        # A logged-in session is enough; an old client sending a password still works
        resp = client.post("/api/update/start", json={"password": "anything"})
        assert resp.status_code == 200, resp.text

    def test_logged_out_cannot_start(self, client, updater):
        client.cookies.clear()
        assert client.post("/api/update/start", json={}).status_code == 401
        assert not updater.request.exists()

    def test_api_key_cannot_start(self, client, updater, monitor):
        client.cookies.clear()
        resp = client.post(
            "/api/update/start",
            json={},
            headers={"X-API-Key": monitor.CONFIG["api_key"]},
        )
        assert resp.status_code == 403
        assert not updater.request.exists()

    def test_cross_origin_refused(self, client, updater):
        resp = client.post(
            "/api/update/start",
            json={},
            headers={"Origin": "http://evil.example"},
        )
        assert resp.status_code == 403

    def test_no_newer_release(self, client, updater, monitor):
        with patch.dict(monitor._update_cache, {"latest_version": "0.0.1"}):
            assert client.post("/api/update/start", json={}).status_code == 409

    def test_invalid_action(self, client, updater):
        resp = client.post("/api/update/start", json={"action": "shell"})
        assert resp.status_code == 422

    def test_not_installed(self, client, updater, monitor):
        with patch.object(monitor, "UPDATER_SCRIPT", "/nonexistent"):
            assert client.post("/api/update/start", json={}).status_code == 503
            assert client.get("/api/update/status").json()["available"] is False

    def test_progress_is_reported(self, client, updater):
        updater.progress.write_text(json.dumps({"state": "done", "steps": []}))
        data = client.get("/api/update/status").json()
        assert data["progress"]["state"] == "done"
        assert data["running"] is False


class TestPersistentSessions:
    """Logins survive a monitor restart (and so a one-click update)."""

    @pytest.fixture
    def store(self, monitor, tmp_path):
        path = tmp_path / "sessions.json"
        with (
            patch.object(monitor, "SESSION_STORE_PATH", str(path)),
            patch.dict(monitor.CONFIG, {"dashboard_password_hash": "scrypt:1:1:1:a:b"}),
        ):
            monitor._sessions.clear()
            yield path
            monitor._sessions.clear()

    def test_session_survives_restart(self, monitor, store):
        token = monitor.create_session()
        monitor._sessions.clear()  # what a restart does
        assert monitor.load_sessions() == 1
        assert monitor.session_valid(token)

    def test_store_is_private_and_has_no_tokens(self, monitor, store):
        token = monitor.create_session()
        assert stat.S_IMODE(os.stat(store).st_mode) == 0o600
        assert token not in store.read_text()

    def test_logout_is_persisted(self, monitor, store):
        token = monitor.create_session()
        monitor.end_session(token)
        monitor._sessions.clear()
        assert monitor.load_sessions() == 0
        assert not monitor.session_valid(token)

    def test_new_password_voids_saved_sessions(self, monitor, store):
        token = monitor.create_session()
        monitor._sessions.clear()
        with patch.dict(monitor.CONFIG, {"dashboard_password_hash": "scrypt:1:1:1:c:d"}):
            assert monitor.load_sessions() == 0
            assert not monitor.session_valid(token)
            assert token not in store.read_text()

    def test_bad_entries_are_ignored(self, monitor, store):
        now = time.time()
        good = "a" * 64
        store.write_text(
            json.dumps(
                {
                    "password": monitor._password_fingerprint(),
                    "sessions": {
                        good: now + 60,
                        "b" * 64: now - 1,  # expired
                        "c" * 64: now + 10 * monitor.SESSION_TTL_SECONDS,  # too far ahead
                        "not-a-hash": now + 60,
                        "d" * 64: "soon",
                    },
                }
            )
        )
        assert monitor.load_sessions() == 1
        assert list(monitor._sessions) == [good]

    def test_corrupt_or_missing_store(self, monitor, store):
        assert monitor.load_sessions() == 0
        store.write_text("{not json")
        assert monitor.load_sessions() == 0

    def test_symlinked_store_not_followed(self, monitor, store, tmp_path):
        target = tmp_path / "elsewhere.json"
        target.write_text(
            json.dumps(
                {
                    "password": monitor._password_fingerprint(),
                    "sessions": {"a" * 64: time.time() + 60},
                }
            )
        )
        store.symlink_to(target)
        assert monitor.load_sessions() == 0

    def test_ttl_is_configurable_and_bounded(self, monitor):
        with patch.dict(os.environ, {"SESSION_TTL_DAYS": "30"}):
            assert monitor._session_ttl_days() == 30
        with patch.dict(os.environ, {"SESSION_TTL_DAYS": "9999"}):
            assert monitor._session_ttl_days() == 365
        with patch.dict(os.environ, {"SESSION_TTL_DAYS": "x"}):
            assert monitor._session_ttl_days() == 90
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SESSION_TTL_DAYS", None)
            assert monitor._session_ttl_days() == 90


# ---------------------------------------------------------------------------
# Installer
# ---------------------------------------------------------------------------

MON_PUBKEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGxR0Y1T2v3vC8k9m0p+q/r1s2t3u4v5w6x7y8z9A0B1 pihole-sentinel-monitor"


class TestInstaller:
    def test_sudoers_allows_update_actions(self, tmp_path):
        c = SetupConfig()
        c.config.update({"separate_monitor": True, "monitor_ip": "10.99.0.20"})
        key = tmp_path / "id_monitor"
        key.write_text("private")
        Path(f"{key}.pub").write_text(MON_PUBKEY + "\n")
        with (
            patch.object(c, "monitor_key_path", return_value=str(key)),
            patch.object(c, "remote_exec") as rexec,
        ):
            c.install_monitor_key_on_node("10.99.0.11", "pi", "22")
        sudoers = rexec.call_args_list[1][0][3]
        for action in ("update-status", "update-rollback", "update *"):
            assert f"/usr/local/bin/sentinel-monitor-cmd {action}" in sudoers

    def test_repo_carries_release_key(self):
        text = (REPO_ROOT / "keys" / "release-signing.pub").read_text()
        assert text.startswith("untrusted comment: minisign public key")

    def test_monitor_updater_commands(self):
        c = SetupConfig()
        cmds = " ".join(c.monitor_updater_commands("/tmp/stage", "sudo "))
        assert "/usr/local/lib/pihole-sentinel/sentinel_rollout.py" in cmds
        assert "-o pihole-monitor -g pihole-monitor -m 700 /opt/pihole-monitor/update" in cmds
        assert "/etc/pihole-sentinel/release-signing.pub" in cmds

    def test_systemd_units(self):
        path_unit = (REPO_ROOT / "systemd" / "pihole-sentinel-update.path").read_text()
        assert "PathExists=/opt/pihole-monitor/update/request" in path_unit
        service = (REPO_ROOT / "systemd" / "pihole-sentinel-update.service").read_text()
        assert "python3 -I /usr/local/lib/pihole-sentinel/sentinel_rollout.py" in service

    def test_rollout_files_exist_in_repo(self):
        for rel in list(rollout.MONITOR_FILES) + list(rollout.ROOT_FILES):
            assert (REPO_ROOT / rel).is_file(), rel

    def test_release_workflow_signs(self):
        wf = (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text()
        assert "MINISIGN_SECRET_KEY" in wf
        assert "SHA256SUMS.minisig" in wf
        assert '-t "pihole-sentinel v${VERSION}"' in wf


class TestSystemRequirements:
    """Every line of system-requirements.txt is installed with apt as one package."""

    def _packages(self):
        lines = (REPO_ROOT / "system-requirements.txt").read_text().splitlines()
        return [line.strip() for line in lines if line.strip() and not line.startswith("#")]

    def test_minisign_and_curl_are_separate_packages(self):
        packages = self._packages()
        assert "minisign" in packages
        assert "curl" in packages

    def test_file_ends_with_newline(self):
        # A missing final newline glued the next appended package onto the last one
        assert (REPO_ROOT / "system-requirements.txt").read_text().endswith("\n")
