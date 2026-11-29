#!/usr/bin/env python3
"""Pi-hole Sentinel - one-click update rollout (runs as root on the monitor).

Started by pihole-sentinel-update.service when the dashboard drops a request
file in /opt/pihole-monitor/update/request. The dashboard process itself runs
unprivileged and can do nothing more than name a version (or ask for a
rollback); every security decision is made here and on the nodes.

Order of work for an update to version X.Y.Z:

1. Download the release to the monitor and verify it: SHA256SUMS must carry a
   valid minisign signature from /etc/pihole-sentinel/release-signing.pub with
   the trusted comment "pihole-sentinel vX.Y.Z", and the tarball must match.
   Nothing is touched anywhere when this fails.
2. Ask every node for its status (version, VIP, health). Stop when a node is
   unreachable or unhealthy.
3. Update the nodes one at a time: nodes without the VIP first, the VIP holder
   last. Each node downloads and verifies the release itself
   (sentinel-update) and rolls itself back when its health check fails. After
   each node the rollout waits, checks that node again and checks that some
   node still holds the VIP. The first failure stops the rollout.
4. Update the monitor itself last, keeping a backup; restore it when the new
   version does not come up.

SSH to the nodes runs as the unprivileged pihole-monitor user with the
monitor's restricted key, so the nodes only accept set-dhcp, update <X.Y.Z>,
update-status and update-rollback.

Only the Python standard library is used: the monitor's venv may be replaced
while this runs.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional

VERSION_RE = re.compile(r"^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$")
USER_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
RELEASE_BASE_URL = "https://github.com/JBakers/pihole-sentinel/releases/download"

MONITOR_DIR = "/opt/pihole-monitor"
REQUEST_FILE = f"{MONITOR_DIR}/update/request"
MONITOR_ENV = f"{MONITOR_DIR}/.env"
MONITOR_KEY = f"{MONITOR_DIR}/.ssh/id_pihole_sentinel"
KNOWN_HOSTS = f"{MONITOR_DIR}/.ssh/known_hosts"
SERVICE_USER = "pihole-monitor"
STATE_DIR = "/var/lib/pihole-sentinel"
PROGRESS_FILE = f"{STATE_DIR}/rollout.json"
BACKUP_DIR = f"{STATE_DIR}/backup/monitor"
REQUIREMENTS_STAMP = f"{STATE_DIR}/monitor-requirements.txt"
PUBKEY = "/etc/pihole-sentinel/release-signing.pub"
LIB_DIR = "/usr/local/lib/pihole-sentinel"
SYSTEMD_DIR = "/etc/systemd/system"

# Release path -> installed path on the monitor
MONITOR_FILES = {
    "dashboard/monitor.py": f"{MONITOR_DIR}/monitor.py",
    "dashboard/index.html": f"{MONITOR_DIR}/index.html",
    "dashboard/settings.html": f"{MONITOR_DIR}/settings.html",
    "dashboard/login.html": f"{MONITOR_DIR}/login.html",
    "dashboard/chart.min.js": f"{MONITOR_DIR}/chart.min.js",
    "VERSION": f"{MONITOR_DIR}/VERSION",
}
ROOT_FILES = {
    "VERSION": "/opt/VERSION",
    "dashboard/sentinel_rollout.py": f"{LIB_DIR}/sentinel_rollout.py",
    "systemd/pihole-monitor.service": f"{SYSTEMD_DIR}/pihole-monitor.service",
    "systemd/pihole-sentinel-update.service": f"{SYSTEMD_DIR}/pihole-sentinel-update.service",
    "systemd/pihole-sentinel-update.path": f"{SYSTEMD_DIR}/pihole-sentinel-update.path",
}

NODE_UPDATE_TIMEOUT = 300
NODE_SETTLE_SECONDS = 20
MONITOR_START_TIMEOUT = 90
MAX_REQUEST_BYTES = 256
MAX_DOWNLOAD_BYTES = 20_000_000


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(msg: str) -> None:
    # Goes to the journal of pihole-sentinel-update.service
    sys.stderr.write(f"{msg}\n")
    sys.stderr.flush()


def version_tuple(v: str) -> tuple:
    return tuple(int(p) for p in v.split("."))


class Progress:
    """Rollout state, written atomically to a world-readable JSON file."""

    def __init__(self, path: str, action: str, target: Optional[str]):
        self.path = path
        self.data: Dict = {
            "action": action,
            "target": target,
            "state": "running",
            "message": "",
            "started_at": now_iso(),
            "finished_at": None,
            "steps": [],
        }

    def add_step(self, key: str, name: str, kind: str) -> None:
        self.data["steps"].append({"key": key, "name": name, "kind": kind, "state": "pending", "message": ""})

    def step(self, key: str, state: str, message: str = "") -> None:
        for s in self.data["steps"]:
            if s["key"] == key:
                s["state"] = state
                s["message"] = message[:300]
        self.save()

    def finish(self, state: str, message: str) -> None:
        self.data["state"] = state
        self.data["message"] = message[:300]
        self.data["finished_at"] = now_iso()
        for s in self.data["steps"]:
            if s["state"] in ("pending", "running"):
                s["state"] = "skipped" if s["state"] == "pending" else "failed"
        self.save()

    def note(self, message: str) -> None:
        self.data["message"] = message[:300]
        self.save()

    def save(self) -> None:
        os.makedirs(os.path.dirname(self.path), mode=0o755, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.path), prefix=".rollout.")
        with os.fdopen(fd, "w") as f:
            json.dump(self.data, f, indent=2)
        os.chmod(tmp, 0o644)
        os.replace(tmp, self.path)


# ---------------------------------------------------------------------------
# Request and configuration
# ---------------------------------------------------------------------------


def read_request(path: str = REQUEST_FILE) -> Optional[Dict]:
    """Read and delete the request the dashboard wrote.

    The directory belongs to the unprivileged service user, so the file is
    opened without following symlinks, size-limited and strictly validated.
    """
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError as e:
        log(f"Cannot open update request: {e}")
        try:
            os.unlink(path)
        except OSError:
            pass
        return None
    try:
        import stat as _stat

        if not _stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        raw = os.read(fd, MAX_REQUEST_BYTES + 1)
    finally:
        os.close(fd)
        try:
            os.unlink(path)
        except OSError:
            pass
    if len(raw) > MAX_REQUEST_BYTES:
        log("Update request too large; ignored")
        return None
    try:
        req = json.loads(raw.decode())
    except (ValueError, UnicodeDecodeError):
        log("Update request is not valid JSON; ignored")
        return None
    if not isinstance(req, dict):
        return None
    action = req.get("action")
    if action == "update":
        version = req.get("version")
        if not isinstance(version, str) or not VERSION_RE.match(version):
            log("Update request has an invalid version; ignored")
            return None
        return {"action": "update", "version": version}
    if action == "rollback":
        return {"action": "rollback"}
    log("Unknown update request action; ignored")
    return None


def parse_env(path: str) -> Dict[str, str]:
    values: Dict[str, str] = {}
    try:
        with open(path, "r") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                    value = value[1:-1]
                values[key.strip()] = value
    except OSError as e:
        log(f"Cannot read {path}: {e}")
    return values


def load_nodes(env: Dict[str, str]) -> List[Dict]:
    """Node list from the monitor .env, validated (the file is service-owned)."""

    def make(ip: str, name: str, user: str, port: str) -> Optional[Dict]:
        try:
            ipaddress.ip_address(ip)
        except ValueError:
            log(f"Skipping node with invalid IP {ip!r}")
            return None
        user = user or "root"
        if not USER_RE.match(user):
            log(f"Skipping node {ip}: invalid SSH user")
            return None
        try:
            port_num = int(port or "22")
        except ValueError:
            return None
        if not 1 <= port_num <= 65535:
            return None
        safe_name = re.sub(r"[^A-Za-z0-9 ._()-]", "", name or ip)[:40] or ip
        return {"ip": ip, "name": safe_name, "user": user, "port": str(port_num)}

    nodes: List[Dict] = []
    i = 1
    while env.get(f"PIHOLE_{i}_IP"):
        node = make(
            env[f"PIHOLE_{i}_IP"],
            env.get(f"PIHOLE_{i}_NAME", f"Node {i}"),
            env.get(f"PIHOLE_{i}_SSH_USER", "root"),
            env.get(f"PIHOLE_{i}_SSH_PORT", "22"),
        )
        if node:
            nodes.append(node)
        i += 1
    if not nodes:
        for role in ("PRIMARY", "SECONDARY"):
            if env.get(f"{role}_IP"):
                node = make(
                    env[f"{role}_IP"],
                    env.get(f"{role}_NAME", role.capitalize()),
                    env.get(f"{role}_SSH_USER", "root"),
                    env.get(f"{role}_SSH_PORT", "22"),
                )
                if node:
                    nodes.append(node)
    return nodes


def installed_monitor_version() -> str:
    for path in (f"{MONITOR_DIR}/VERSION", "/opt/VERSION"):
        try:
            with open(path) as f:
                v = f.read().strip()
            if VERSION_RE.match(v):
                return v
        except OSError:
            continue
    return "0.0.0"


# ---------------------------------------------------------------------------
# Release download and verification
# ---------------------------------------------------------------------------


def download(url: str, dest: str) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "PiholeSentinel-Updater"})
    with urllib.request.urlopen(req, timeout=60) as resp:  # nosec B310 - https/file only
        if not (resp.geturl().startswith("https://") or url.startswith("file://")):
            raise RuntimeError("Download redirected to a non-HTTPS URL")
        total = 0
        with open(dest, "wb") as f:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_DOWNLOAD_BYTES:
                    raise RuntimeError("Download too large")
                f.write(chunk)


def verify_signature(sums: str, sig: str, version: str, pubkey: str) -> bool:
    try:
        result = subprocess.run(
            ["minisign", "-V", "-p", pubkey, "-m", sums, "-x", sig, "-Q"],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        log(f"minisign failed to run: {e}")
        return False
    return result.returncode == 0 and result.stdout.strip() == f"pihole-sentinel v{version}"


def checksum_ok(sums: str, tarball: str) -> bool:
    name = os.path.basename(tarball)
    expected = None
    with open(sums) as f:
        for line in f:
            m = re.match(r"^([0-9a-f]{64})  (\S+)$", line.strip())
            if m and m.group(2) == name:
                expected = m.group(1)
    if not expected:
        return False
    h = hashlib.sha256()
    with open(tarball, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest() == expected


def safe_extract(tarball: str, dest: str) -> None:
    """Extract only regular files and directories inside dest."""
    dest_real = os.path.realpath(dest)
    with tarfile.open(tarball, "r:gz") as tar:
        members = []
        for m in tar.getmembers():
            if not (m.isfile() or m.isdir()):
                continue
            target = os.path.realpath(os.path.join(dest_real, m.name))
            if os.path.isabs(m.name) or not target.startswith(dest_real + os.sep):
                raise RuntimeError(f"Unsafe path in release: {m.name}")
            m.mode = 0o755 if m.isdir() else (m.mode & 0o755) | 0o644
            m.uid = m.gid = 0
            m.uname = m.gname = "root"
            members.append(m)
        # Python 3.12+ (and patched 3.8+) also apply the stricter "data" filter
        extra = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}
        tar.extractall(dest_real, members=members, **extra)  # nosec B202 - members validated


def fetch_release(version: str, workdir: str, base_url: str, pubkey: str) -> str:
    """Download and verify a release; return the unpacked source directory."""
    tarball = f"pihole-sentinel-{version}.tar.gz"
    for name in ("SHA256SUMS", "SHA256SUMS.minisig", tarball):
        download(f"{base_url}/v{version}/{name}", os.path.join(workdir, name))
    if not verify_signature(
        os.path.join(workdir, "SHA256SUMS"),
        os.path.join(workdir, "SHA256SUMS.minisig"),
        version,
        pubkey,
    ):
        raise RuntimeError("Signature check failed; the release was not installed")
    if not checksum_ok(os.path.join(workdir, "SHA256SUMS"), os.path.join(workdir, tarball)):
        raise RuntimeError("Checksum mismatch; the release was not installed")
    out = os.path.join(workdir, "x")
    os.mkdir(out)
    safe_extract(os.path.join(workdir, tarball), out)
    src = os.path.join(out, f"pihole-sentinel-{version}")
    with open(os.path.join(src, "VERSION")) as f:
        if f.read().strip() != version:
            raise RuntimeError("VERSION in the release does not match")
    for rel in list(MONITOR_FILES) + list(ROOT_FILES) + ["requirements.txt"]:
        path = os.path.join(src, rel)
        if not os.path.isfile(path) or os.path.islink(path):
            raise RuntimeError(f"Release is missing {rel}")
    return src


# ---------------------------------------------------------------------------
# Nodes
# ---------------------------------------------------------------------------


def node_cmd(node: Dict, command: str, timeout: int) -> subprocess.CompletedProcess:
    """Run one allowed command on a node as the unprivileged service user."""
    argv = [
        "runuser",
        "-u",
        SERVICE_USER,
        "--",
        "ssh",
        "-i",
        MONITOR_KEY,
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=accept-new",
        "-o",
        f"UserKnownHostsFile={KNOWN_HOSTS}",
        "-o",
        "ConnectTimeout=10",
        "-p",
        node["port"],
        f"{node['user']}@{node['ip']}",
        "--",
        command,
    ]
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout)


def parse_status(text: str) -> Dict[str, str]:
    out = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and re.match(r"^[a-z_]{1,32}$", key):
            out[key] = value.strip()[:200]
    return out


def node_status(node: Dict, runner: Callable = node_cmd) -> Optional[Dict[str, str]]:
    try:
        r = runner(node, "update-status", 30)
    except (OSError, subprocess.TimeoutExpired) as e:
        log(f"{node['ip']}: status failed: {e}")
        return None
    if r.returncode != 0:
        log(f"{node['ip']}: status rc={r.returncode}: {r.stderr.strip()[:200]}")
        return None
    return parse_status(r.stdout)


NODE_ERRORS = {
    1: "update failed on the node (it restored its previous scripts)",
    2: "the node refused the command; re-run the installer once to enable updates",
    3: "the node refused the update (not newer, unhealthy, or no signing key)",
    4: "another update is already running on the node",
    127: "sentinel-update is missing on the node; re-run the installer once",
    255: "SSH connection failed",
}


def update_nodes(
    progress: Progress,
    nodes: List[Dict],
    version: str,
    runner: Callable = node_cmd,
    settle: int = NODE_SETTLE_SECONDS,
    sleep: Callable = time.sleep,
) -> bool:
    statuses = {}
    for node in nodes:
        st = node_status(node, runner)
        if st is None:
            progress.step(node["ip"], "failed", "unreachable or update commands not allowed")
            progress.finish("failed", f"{node['name']} could not be checked; nothing was changed")
            return False
        statuses[node["ip"]] = st

    todo = []
    for node in nodes:
        st = statuses[node["ip"]]
        current = st.get("version", "0.0.0")
        if VERSION_RE.match(current) and version_tuple(current) >= version_tuple(version):
            progress.step(node["ip"], "ok", f"already on {current}")
            continue
        if st.get("healthy") != "yes":
            progress.step(node["ip"], "failed", "node is not healthy")
            progress.finish("failed", f"{node['name']} is not healthy; nothing was changed")
            return False
        todo.append(node)

    # VIP holder last, so DNS keeps flowing through a node that is not touched
    todo.sort(key=lambda n: statuses[n["ip"]].get("has_vip") == "yes")

    for node in todo:
        progress.step(node["ip"], "running", "installing")
        try:
            r = runner(node, f"update {version}", NODE_UPDATE_TIMEOUT)
            rc = r.returncode
            detail = r.stderr.strip()[:200]
        except subprocess.TimeoutExpired:
            rc, detail = 124, "timed out"
        if rc != 0:
            msg = NODE_ERRORS.get(rc, f"update failed (exit {rc})")
            if detail:
                msg = f"{msg}: {detail}"
            progress.step(node["ip"], "failed", msg)
            progress.finish("failed", f"Update stopped at {node['name']}")
            return False

        progress.step(node["ip"], "running", "checking health")
        sleep(settle)
        st = node_status(node, runner)
        if not st or st.get("version") != version or st.get("healthy") != "yes":
            progress.step(node["ip"], "failed", "unhealthy after the update")
            progress.finish("failed", f"Update stopped at {node['name']}; use Roll back")
            return False

        vip_holders = []
        for other in nodes:
            ost = node_status(other, runner)
            if ost and ost.get("has_vip") == "yes":
                vip_holders.append(other["name"])
        if not vip_holders:
            progress.step(node["ip"], "failed", "no node holds the VIP after this update")
            progress.finish("failed", "VIP lost; update stopped")
            return False
        progress.step(node["ip"], "ok", f"updated to {version}")
    return True


def rollback_nodes(progress: Progress, nodes: List[Dict], runner: Callable = node_cmd) -> bool:
    ok = True
    statuses = {n["ip"]: (node_status(n, runner) or {}) for n in nodes}
    order = sorted(nodes, key=lambda n: statuses[n["ip"]].get("has_vip") == "yes")
    for node in order:
        if statuses[node["ip"]].get("rollback_available") != "yes":
            progress.step(node["ip"], "skipped", "nothing to roll back")
            continue
        progress.step(node["ip"], "running", "rolling back")
        try:
            r = runner(node, "update-rollback", 120)
            rc = r.returncode
        except subprocess.TimeoutExpired:
            rc = 124
        if rc == 0:
            progress.step(node["ip"], "ok", "rolled back")
        else:
            ok = False
            progress.step(node["ip"], "failed", NODE_ERRORS.get(rc, f"rollback failed (exit {rc})"))
    return ok


# ---------------------------------------------------------------------------
# Monitor
# ---------------------------------------------------------------------------


def run(argv: List[str], timeout: int = 600, env: Optional[Dict] = None) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)


def backup_monitor() -> None:
    if os.path.isdir(BACKUP_DIR):
        shutil.rmtree(BACKUP_DIR)
    os.makedirs(BACKUP_DIR, mode=0o700)
    manifest = {}
    for i, dest in enumerate(list(MONITOR_FILES.values()) + list(ROOT_FILES.values())):
        if os.path.isfile(dest):
            saved = os.path.join(BACKUP_DIR, f"f{i}")
            shutil.copy2(dest, saved)
            manifest[dest] = saved
    freeze = run([f"{MONITOR_DIR}/venv/bin/pip", "freeze"], timeout=120)
    with open(os.path.join(BACKUP_DIR, "freeze.txt"), "w") as f:
        f.write(freeze.stdout if freeze.returncode == 0 else "")
    with open(os.path.join(BACKUP_DIR, "manifest.json"), "w") as f:
        json.dump({"version": installed_monitor_version(), "files": manifest}, f)


def install_file(src: str, dest: str, mode: int, owner: Optional[str]) -> None:
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = f"{dest}.new"
    shutil.copyfile(src, tmp)
    os.chmod(tmp, mode)
    if owner:
        shutil.chown(tmp, owner, owner)
    os.replace(tmp, dest)


def pip_install(requirements: str) -> bool:
    env = {
        "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
        "HOME": MONITOR_DIR,
        "PIP_NO_CACHE_DIR": "1",
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
    }
    r = run(
        ["runuser", "-u", SERVICE_USER, "--", f"{MONITOR_DIR}/venv/bin/pip", "install", "-q", "-r", requirements],
        timeout=900,
        env=env,
    )
    if r.returncode != 0:
        log(f"pip install failed: {r.stderr[-500:]}")
    return r.returncode == 0


def monitor_serves(version: str, port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/login", timeout=5) as resp:  # nosec B310
            body = resp.read(200_000).decode(errors="replace")
        return f'name="app-version" content="{version}"' in body
    except OSError:
        return False


def wait_for_monitor(version: str, port: int) -> bool:
    deadline = time.time() + MONITOR_START_TIMEOUT
    while time.time() < deadline:
        if monitor_serves(version, port):
            return True
        time.sleep(3)
    return False


def restore_monitor(port: int) -> bool:
    try:
        with open(os.path.join(BACKUP_DIR, "manifest.json")) as f:
            manifest = json.load(f)
    except (OSError, ValueError):
        return False
    for dest, saved in manifest.get("files", {}).items():
        owner = SERVICE_USER if dest.startswith(MONITOR_DIR + "/") else None
        mode = 0o644
        install_file(saved, dest, mode, owner)
    freeze = os.path.join(BACKUP_DIR, "freeze.txt")
    if os.path.getsize(freeze) > 0:
        pip_install(freeze)
    try:
        os.unlink(REQUIREMENTS_STAMP)
    except OSError:
        pass
    run(["systemctl", "daemon-reload"], timeout=60)
    run(["systemctl", "restart", "pihole-monitor"], timeout=60)
    return wait_for_monitor(manifest.get("version", ""), port)


def same_file(a: str, b: str) -> bool:
    try:
        with open(a, "rb") as fa, open(b, "rb") as fb:
            return fa.read() == fb.read()
    except OSError:
        return False


def update_monitor(progress: Progress, src: str, version: str, port: int) -> bool:
    progress.step("monitor", "running", "backing up")
    try:
        backup_monitor()
    except (OSError, subprocess.SubprocessError) as e:
        progress.step("monitor", "failed", f"backup failed: {e}")
        return False

    progress.step("monitor", "running", "installing")
    try:
        requirements = os.path.join(src, "requirements.txt")
        if not same_file(requirements, REQUIREMENTS_STAMP):
            progress.step("monitor", "running", "installing Python packages")
            if not pip_install(requirements):
                raise RuntimeError("pip install failed")
            shutil.copyfile(requirements, REQUIREMENTS_STAMP)
        for rel, dest in MONITOR_FILES.items():
            install_file(os.path.join(src, rel), dest, 0o644, SERVICE_USER)
        for rel, dest in ROOT_FILES.items():
            install_file(os.path.join(src, rel), dest, 0o644, None)
        run(["systemctl", "daemon-reload"], timeout=60)
        progress.step("monitor", "running", "restarting the monitor")
        run(["systemctl", "restart", "pihole-monitor"], timeout=60)
        if not wait_for_monitor(version, port):
            raise RuntimeError("the new monitor did not come up")
    except (OSError, RuntimeError, subprocess.SubprocessError) as e:
        log(f"Monitor update failed: {e}; restoring backup")
        restored = restore_monitor(port)
        progress.step(
            "monitor",
            "failed",
            f"{e}; previous version restored" if restored else f"{e}; restore failed too",
        )
        return False
    progress.step("monitor", "ok", f"updated to {version}")
    return True


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> int:
    if os.geteuid() != 0:
        log("sentinel_rollout must run as root")
        return 2
    os.umask(0o022)
    request = read_request()
    if request is None:
        return 0

    env = parse_env(MONITOR_ENV)
    nodes = load_nodes(env)
    try:
        port = int(env.get("BIND_PORT", "8080"))
    except ValueError:
        port = 8080

    progress = Progress(PROGRESS_FILE, request["action"], request.get("version"))
    for node in nodes:
        progress.add_step(node["ip"], f"{node['name']} ({node['ip']})", "node")
    progress.add_step("monitor", "Monitor", "monitor")
    progress.save()

    if request["action"] == "rollback":
        log("Rollback requested")
        nodes_ok = rollback_nodes(progress, nodes)
        progress.step("monitor", "running", "restoring")
        if os.path.isfile(os.path.join(BACKUP_DIR, "manifest.json")):
            mon_ok = restore_monitor(port)
            if mon_ok:
                shutil.rmtree(BACKUP_DIR, ignore_errors=True)
            progress.step("monitor", "ok" if mon_ok else "failed", "restored" if mon_ok else "restore failed")
        else:
            mon_ok = True
            progress.step("monitor", "skipped", "nothing to roll back")
        progress.finish("done" if nodes_ok and mon_ok else "failed", "Rollback finished")
        return 0 if nodes_ok and mon_ok else 1

    version = request["version"]
    current = installed_monitor_version()
    if version_tuple(version) <= version_tuple(current):
        progress.finish("failed", f"{version} is not newer than the installed {current}")
        return 1
    if not os.path.isfile(PUBKEY):
        progress.finish("failed", "No release signing key on the monitor; re-run the installer")
        return 1
    if not nodes:
        progress.finish("failed", "No Pi-hole nodes configured")
        return 1

    log(f"Update to {version} requested")
    with tempfile.TemporaryDirectory(prefix="sentinel-update-") as workdir:
        progress.note("Downloading and verifying the release")
        try:
            src = fetch_release(version, workdir, RELEASE_BASE_URL, PUBKEY)
        except (OSError, RuntimeError, tarfile.TarError, ValueError) as e:
            progress.finish("failed", f"Release check failed: {e}")
            return 1
        progress.note("Release signature verified; updating nodes one at a time")

        if not update_nodes(progress, nodes, version):
            return 1
        if not update_monitor(progress, src, version, port):
            progress.finish("failed", "Nodes updated; the monitor update failed and was restored")
            return 1
    progress.finish("done", f"Everything is on {version}")
    log(f"Update to {version} finished")
    return 0


if __name__ == "__main__":
    sys.exit(main())
