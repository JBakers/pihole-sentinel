#!/usr/bin/env python3
"""
Pi-hole Sentinel Setup Configuration Script
==========================================

This script helps you configure your Pi-hole Sentinel High Availability setup by:
1. Collecting network configuration
2. Validating inputs
3. Generating secure passwords
4. Creating all necessary config files
"""

import base64
import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import socket
import string
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from getpass import getpass
from ipaddress import ip_address, ip_network

# Global verbose flag
VERBOSE = False


# Color codes for terminal output
class Colors:
    PURPLE = "\033[95m"
    BLUE = "\033[94m"
    CYAN = "\033[96m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    RED = "\033[91m"
    BOLD = "\033[1m"
    UNDERLINE = "\033[4m"
    END = "\033[0m"

    @staticmethod
    def disable():
        Colors.PURPLE = ""
        Colors.BLUE = ""
        Colors.CYAN = ""
        Colors.GREEN = ""
        Colors.YELLOW = ""
        Colors.RED = ""
        Colors.BOLD = ""
        Colors.UNDERLINE = ""
        Colors.END = ""


def detect_local_ip_range():
    """Best-effort detection of the first 3 octets of the primary IP.

    Tries to open a UDP socket to a public IP (no traffic sent) and inspects
    the local socket address. Falls back to None if detection fails.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("1.1.1.1", 80))
            local_ip = s.getsockname()[0]
        parts = local_ip.split(".")
        if len(parts) == 4 and all(p.isdigit() and 0 <= int(p) <= 255 for p in parts):
            return ".".join(parts[:3])
    except Exception:
        pass
    return None


# ASCII art logo (aligned with logo.svg / logo-horizontal.svg styling)
def _get_version_banner():
    version_file = os.path.join(os.path.dirname(__file__), "VERSION")
    try:
        with open(version_file, "r", encoding="utf-8") as vf:
            return vf.read().strip()
    except Exception:
        return "unknown"


LOGO = f"""{Colors.PURPLE}{Colors.BOLD}
    ██████╗ ██╗██╗  ██╗ ██████╗ ██╗     ███████╗
    ██╔══██╗██║██║  ██║██╔═══██╗██║     ██╔════╝
    ██████╔╝██║███████║██║   ██║██║     █████╗
    ██╔═══╝ ██║██╔══██║██║   ██║██║     ██╔══╝
    ██║     ██║██║  ██║╚██████╔╝███████╗███████╗
    ╚═╝     ╚═╝╚═╝  ╚═╝ ╚═════╝ ╚══════╝╚══════╝
{Colors.END}{Colors.CYAN}{Colors.BOLD}
        ███████╗███████╗███╗   ██╗████████╗██╗███╗   ██╗███████╗██╗
        ██╔════╝██╔════╝████╗  ██║╚══██╔══╝██║████╗  ██║██╔════╝██║
        ███████╗█████╗  ██╔██╗ ██║   ██║   ██║██╔██╗ ██║█████╗  ██║
        ╚════██║██╔══╝  ██║╚██╗██║   ██║   ██║██║╚██╗██║██╔══╝  ██║
        ███████║███████╗██║ ╚████║   ██║   ██║██║ ╚████║███████╗███████╗
        ╚══════╝╚══════╝╚═╝  ╚═══╝   ╚═╝   ╚═╝╚═╝  ╚═══╝╚══════╝╚══════╝{Colors.END}{Colors.CYAN}{Colors.BOLD}
resilient dns · simple ops · keep dns up when others drop{Colors.END}{Colors.BOLD}
Version: {_get_version_banner()}
{Colors.END}
"""


# ── SSH host key verification ────────────────────────────────────────────────
# The installer only talks to hosts whose SSH host key the user confirmed. The
# verified keys live in their own known_hosts file on the installer machine and
# every SSH/SCP call uses StrictHostKeyChecking=yes against it, so a changed or
# unknown key is refused instead of silently trusted (and no password is ever
# sent to an unverified host). The same verified keys are written to the
# monitor and to the sync nodes, which then check them strictly as well.
SENTINEL_KNOWN_HOSTS = os.path.expanduser("~/.ssh/pihole_sentinel_known_hosts")
MONITOR_KNOWN_HOSTS = "/opt/pihole-monitor/.ssh/known_hosts"
DEFAULT_VRRP_ROUTER_ID = 51  # the value every install before 0.35.0 used
USER_KNOWN_HOSTS = os.path.expanduser("~/.ssh/known_hosts")
HOST_KEY_TYPES = "ed25519,ecdsa,rsa"
_verified_hosts = set()


def known_hosts_name(host, port):
    """Name of a host in known_hosts: plain for port 22, [host]:port otherwise."""
    return str(host) if str(port) == "22" else f"[{host}]:{port}"


def host_key_opts(known_hosts=None):
    """ssh options that only accept host keys from Sentinel's known_hosts file."""
    return [
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        f"UserKnownHostsFile={known_hosts or SENTINEL_KNOWN_HOSTS}",
    ]


def host_key_fingerprint(key_b64):
    """OpenSSH SHA256 fingerprint of a base64 public key blob."""
    digest = hashlib.sha256(base64.b64decode(key_b64)).digest()
    return "SHA256:" + base64.b64encode(digest).decode().rstrip("=")


def _parse_key_lines(text):
    """Return {(type, base64)} from known_hosts or ssh-keyscan output."""
    keys = set()
    for line in (text or "").splitlines():
        parts = line.split()
        if not parts or parts[0].startswith("#") or parts[0].startswith("@") or len(parts) < 3:
            continue
        key_type, blob = parts[1], parts[2]
        if re.fullmatch(r"(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(256|384|521))", key_type) and re.fullmatch(
            r"[A-Za-z0-9+/]+={0,2}", blob
        ):
            keys.add((key_type, blob))
    return keys


def known_host_keys(name, known_hosts):
    """Keys stored for `name` in a known_hosts file (hashed entries included)."""
    if not os.path.exists(known_hosts):
        return set()
    try:
        result = subprocess.run(
            ["ssh-keygen", "-F", name, "-f", known_hosts], capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.SubprocessError):
        return set()
    return _parse_key_lines(result.stdout) if result.returncode == 0 else set()


def scan_host_keys(host, port):
    """Fetch the host keys a server presents (ssh-keyscan). Empty on failure."""
    try:
        result = subprocess.run(
            ["ssh-keyscan", "-T", "10", "-p", str(port), "-t", HOST_KEY_TYPES, "--", str(host)],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return set()
    return _parse_key_lines(result.stdout)


def append_known_hosts(known_hosts, name, keys):
    """Add keys for `name` to a known_hosts file (created with mode 600)."""
    directory = os.path.dirname(known_hosts)
    if directory:
        os.makedirs(directory, mode=0o700, exist_ok=True)
    fd = os.open(known_hosts, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a") as handle:
        for key_type, blob in sorted(keys):
            handle.write(f"{name} {key_type} {blob}\n")


def known_hosts_lines(hosts, known_hosts=None, name_port=None):
    """Verified known_hosts lines for (host, port) pairs, for copying to another machine.

    name_port overrides the port used in the written name (the sync job always
    connects on port 22, the monitor on the configured SSH port).
    """
    lines = []
    for host, port in hosts:
        keys = known_host_keys(known_hosts_name(host, port), known_hosts or SENTINEL_KNOWN_HOSTS)
        name = known_hosts_name(host, name_port if name_port is not None else port)
        lines += [f"{name} {key_type} {blob}" for key_type, blob in sorted(keys)]
    return lines


def ensure_host_key(host, port, known_hosts=None, ask=input):
    """Make sure the SSH host key of host:port is verified before connecting.

    Order: already in Sentinel's known_hosts (must still match), already in the
    user's own ~/.ssh/known_hosts (copied over), otherwise show the fingerprints
    and ask the user to compare them with the host. Returns True when trusted.
    """
    known_hosts = known_hosts or SENTINEL_KNOWN_HOSTS
    cache_key = (str(host), str(port), known_hosts)
    if cache_key in _verified_hosts:
        return True
    name = known_hosts_name(host, port)
    presented = scan_host_keys(host, port)
    if not presented:
        print(f"{Colors.RED}✗ Could not read the SSH host key of {host}:{port} (is SSH reachable?){Colors.END}")
        return False

    for source in (known_hosts, USER_KNOWN_HOSTS):
        trusted = known_host_keys(name, source)
        if not trusted:
            continue
        if trusted & presented:
            if source != known_hosts:
                append_known_hosts(known_hosts, name, trusted & presented)
                print(f"{Colors.GREEN}✓ Host key of {host} already trusted in {source}{Colors.END}")
            _verified_hosts.add(cache_key)
            return True
        print(f"""
{Colors.RED}{Colors.BOLD}✗ The SSH host key of {host}:{port} has CHANGED.{Colors.END}
{Colors.RED}  The key it presents now does not match the one in {source}.
  This happens after reinstalling the host, but it can also mean someone is
  intercepting the connection. Check the fingerprint on the host itself:
      ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
  When it is a legitimate change, remove the old key and run the installer again:
      ssh-keygen -R '{name}' -f {source}{Colors.END}""")
        return False

    print(f"\n{Colors.CYAN}{Colors.BOLD}New host: {host}:{port}{Colors.END}")
    print("It presents these SSH host keys:")
    for key_type, blob in sorted(presented):
        print(f"  {key_type:<22} {host_key_fingerprint(blob)}")
    print(f"{Colors.YELLOW}Compare them with the host itself before you continue, for example:{Colors.END}")
    print("  ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub")
    try:
        answer = ask(f"{Colors.BOLD}Do the fingerprints match? (yes/no):{Colors.END} ").strip().lower()
    except EOFError:
        answer = ""
    if answer not in ("y", "yes"):
        print(f"{Colors.RED}✗ Host key of {host} not trusted; not connecting.{Colors.END}")
        return False
    append_known_hosts(known_hosts, name, presented)
    _verified_hosts.add(cache_key)
    print(f"{Colors.GREEN}✓ Host key of {host} saved{Colors.END}")
    return True


class HostKeyNotTrusted(Exception):
    """Raised when an SSH host key is not verified; nothing is sent to that host."""


# ── Install manifest ──────────────────────────────────────────────────────────
# Everything install.py, sentinel-update and sentinel_rollout.py create on a
# host. The uninstaller removes exactly this list, so a reinstall always starts
# from a clean system. tests/test_uninstall_manifest.py fails when the code
# writes a path that is not covered here: add new paths to this manifest.
SETUP_KEY_COMMENT = "pihole-sentinel-setup"
MONITOR_KEY_COMMENT = "pihole-sentinel-monitor"
SYNC_KEY_COMMENT = "pihole-sentinel-sync"
SYNC_KEY_OPTIONS = "no-port-forwarding,no-agent-forwarding,no-X11-forwarding"

INSTALL_MANIFEST = {
    # Monitor host (dashboard, one-click updater)
    "monitor": {
        "units": [
            "pihole-monitor.service",
            "pihole-sentinel-update.path",
            "pihole-sentinel-update.service",
        ],
        "files": [
            "/etc/systemd/system/pihole-monitor.service",
            "/etc/systemd/system/pihole-sentinel-update.path",
            "/etc/systemd/system/pihole-sentinel-update.service",
            "/var/log/pihole-monitor.log*",
        ],
        "dirs": [
            "/opt/pihole-monitor",
            "/usr/local/lib/pihole-sentinel",
        ],
        "users": ["pihole-monitor"],
    },
    # Pi-hole nodes (keepalived, health checks, node updater, config sync)
    "node": {
        "units": ["pihole-sync.timer", "pihole-sync.service"],
        "files": [
            "/etc/keepalived/keepalived.conf",
            "/etc/keepalived/keepalived.conf.backup_*",
            "/etc/keepalived/.env",
            "/etc/keepalived/.env.backup_*",
            "/usr/local/bin/check_pihole_service.sh",
            "/usr/local/bin/check_dhcp_service.sh",
            "/usr/local/bin/dhcp_control.sh",
            "/usr/local/bin/keepalived_notify.sh",
            "/usr/local/bin/notify.sh",  # removed in 0.29.0, may linger on old installs
            "/usr/local/bin/sentinel-monitor-cmd",
            "/usr/local/bin/sentinel-update",
            "/usr/local/bin/sync-pihole-config.sh",
            "/etc/sudoers.d/pihole-sentinel-monitor",
            "/etc/systemd/system/pihole-sync.service",
            "/etc/systemd/system/pihole-sync.timer",
            "/var/log/keepalived-notify.log",
            "/var/log/pihole-sync.log",
            "/var/lock/pihole-dhcp-control.lock",
        ],
        "dirs": ["/root/pihole-sync-backup"],
        "users": [],
    },
    # Both roles
    "common": {
        "units": [],
        "files": ["/usr/local/bin/pisen", "/opt/VERSION"],
        "dirs": ["/etc/pihole-sentinel", "/var/lib/pihole-sentinel"],
        "users": [],
    },
}

# Settings worth keeping with --keep-configs (moved to a root-only backup dir).
CONFIG_FILES = [
    "/opt/pihole-monitor/.env",
    "/opt/pihole-monitor/notify_settings.json",
    "/opt/pihole-monitor/monitor.db",
    "/etc/keepalived/keepalived.conf",
    "/etc/keepalived/.env",
    "/etc/pihole-sentinel/sync.conf",
]

_IPV4_RE = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}$")


def build_uninstall_script(roles=("monitor", "node"), keep_configs=False, peer_ips=()):
    """Return a bash script (run as root) that removes Pi-hole Sentinel.

    The script is idempotent and removes every manifest entry for the given
    roles plus the "common" entries. The keepalived package and Pi-hole are
    left alone, except that Sentinel's own virtual IP DNS option is removed
    from Pi-hole's misc.dnsmasq_lines on nodes. With keep_configs the settings in CONFIG_FILES are first
    moved to /root/pihole-sentinel-config-<timestamp>/ (mode 700).

    peer_ips are the cluster's node IPs: authorized_keys entries that the
    installer added for node-to-node sync before 0.32.0 (no comment marker)
    are recognised by their from="<ip>" restriction. The script prints one
    "LEFTOVER <path>" line per path that still exists and exits non-zero then.
    """
    roles = [r for r in roles if r in ("monitor", "node")]
    parts = [INSTALL_MANIFEST[r] for r in roles] + [INSTALL_MANIFEST["common"]]
    units = [u for p in parts for u in p["units"]]
    files = [f for p in parts for f in p["files"]]
    dirs = [d for p in parts for d in p["dirs"]]
    users = [u for p in parts for u in p["users"]]
    for ip in peer_ips:
        if not _IPV4_RE.match(str(ip)):
            raise ValueError(f"Invalid peer IP: {ip!r}")

    q = shlex.quote
    lines = [
        "#!/bin/bash",
        "# Pi-hole Sentinel uninstall, generated by install.py",
        "set -u",
        'if [ "$(id -u)" -ne 0 ]; then echo "must run as root" >&2; exit 2; fi',
        "failed=0",
    ]
    if keep_configs:
        lines += [
            'backup="/root/pihole-sentinel-config-$(date +%Y%m%d_%H%M%S)"',
            'install -d -m 700 -- "$backup"',
            f"for f in {' '.join(q(f) for f in CONFIG_FILES)}; do",
            '    [ -f "$f" ] && cp -p -- "$f" "$backup/$(echo "${f#/}" | tr / _)"',
            "done",
            'echo "Settings saved in $backup"',
        ]
    lines.append("echo 'Stopping services...'")
    for unit in units:
        lines.append(f"systemctl disable --now {q(unit)} >/dev/null 2>&1 || true")
    if "node" in roles:
        # Pi-hole keeps running; only the HA layer goes. The keepalived
        # package stays installed but is stopped and disabled.
        lines.append("systemctl disable --now keepalived >/dev/null 2>&1 || true")
    if "node" in roles:
        # The only change Sentinel makes to Pi-hole's config: its own two lines
        # in misc.dnsmasq_lines (the virtual IP as DHCP DNS server). Without the
        # virtual IP they would send DHCP clients to a dead address.
        lines += [
            "if [ -x /usr/local/bin/dhcp_control.sh ]; then",
            "    /usr/local/bin/dhcp_control.sh remove-dns-option || failed=1",
            "fi",
        ]
    lines.append("echo 'Removing files...'")
    # Globs must stay unquoted to expand; manifest paths contain no spaces.
    for path in files:
        lines.append(f"rm -f -- {path if '*' in path else q(path)} || failed=1")
    for path in dirs:
        lines.append(f"rm -rf -- {q(path)} || failed=1")
    lines.append("systemctl daemon-reload >/dev/null 2>&1 || true")
    for user in users:
        lines.append(f"if id {q(user)} >/dev/null 2>&1; then userdel {q(user)} || failed=1; fi")

    # SSH keys the installer added to authorized_keys (root and the sudo user).
    patterns = [f"/ ({MONITOR_KEY_COMMENT}|{SYNC_KEY_COMMENT}|{SETUP_KEY_COMMENT})$/d"]
    for ip in peer_ips:
        esc = ip.replace(".", "\\.")
        patterns.append(f'/^from="{esc}",{SYNC_KEY_OPTIONS} /d')
    sed_args = " ".join(f"-e {q(p)}" for p in patterns)
    lines += [
        "echo 'Removing Sentinel SSH keys from authorized_keys...'",
        'homes="/root"',
        'if [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != root ]; then',
        '    homes="$homes $(getent passwd "$SUDO_USER" | cut -d: -f6)"',
        "fi",
        "for h in $homes; do",
        '    ak="$h/.ssh/authorized_keys"',
        f'    [ -f "$ak" ] && sed -i -E {sed_args} -- "$ak"',
        "done",
    ]
    if "node" in roles and peer_ips:
        # Host keys of the other nodes that the installer added for config sync
        lines += [
            "kh=/root/.ssh/known_hosts",
            'if [ -f "$kh" ]; then',
            '    had_old=0; [ -e "$kh.old" ] && had_old=1',
            f"    for ip in {' '.join(q(ip) for ip in peer_ips)}; do",
            '        ssh-keygen -R "$ip" -f "$kh" >/dev/null 2>&1 || true',
            "    done",
            '    [ "$had_old" = 1 ] || rm -f -- "$kh.old"',
            "fi",
        ]

    # Verify nothing is left behind
    checks = files + dirs
    lines += [
        "leftover=0",
        f"for p in {' '.join(p if '*' in p else q(p) for p in checks)}; do",
        '    if [ -e "$p" ]; then echo "LEFTOVER $p"; leftover=1; fi',
        "done",
    ]
    for user in users:
        lines.append(f'if id {q(user)} >/dev/null 2>&1; then echo "LEFTOVER user {user}"; leftover=1; fi')
    lines += [
        'if [ "$failed" -ne 0 ] || [ "$leftover" -ne 0 ]; then exit 1; fi',
        "echo 'Pi-hole Sentinel removed; Pi-hole keeps running.'",
    ]
    return "\n".join(lines) + "\n"


class SetupConfig:
    def __init__(self):
        self.config = {}

    @staticmethod
    def _ask_required(prompt, validator=None, error_msg=None, default=None):
        """Ask for input and repeat until a non-empty, valid value is given.

        If ``default`` is provided, an empty input returns the default value.
        """
        while True:
            value = input(prompt).strip()
            if not value:
                if default is not None:
                    value = default
                else:
                    print(f"{Colors.RED}This field is required.{Colors.END}")
                    continue
            if validator and not validator(value):
                print(f"{Colors.RED}{error_msg or 'Invalid input.'}{Colors.END}")
                continue
            return value

    @staticmethod
    def _node_label(index, total):
        """Short interactive label for a node prompt (e.g. 'Pi-Hole Node 1')."""
        return f"Pi-Hole Node {index}"

    @staticmethod
    def _node_name(index, total):
        """Display name stored in config / env for a node."""
        return f"Pi-Hole Node {index}"

    def _config_nodes(self):
        """Return the configured node list (N-node aware, legacy fallback).

        If ``self.config['nodes']`` exists it is returned as-is. Otherwise a
        2-node list is synthesised from the legacy ``primary_*``/``secondary_*``
        keys so older code paths and callers keep working.
        """
        nodes = self.config.get("nodes")
        if nodes:
            return nodes
        legacy = []
        if self.config.get("primary_ip"):
            legacy.append(
                {
                    "index": 1,
                    "ip": self.config["primary_ip"],
                    "name": "Pi-hole 1",
                    "password": self.config.get("primary_password", ""),
                    "ssh_user": self.config.get("primary_ssh_user", "root"),
                    "ssh_port": self.config.get("primary_ssh_port", "22"),
                    "priority": 150,
                    "state": "MASTER",
                }
            )
        if self.config.get("secondary_ip"):
            legacy.append(
                {
                    "index": 2,
                    "ip": self.config["secondary_ip"],
                    "name": "Pi-hole 2",
                    "password": self.config.get("secondary_password", ""),
                    "ssh_user": self.config.get("secondary_ssh_user", "root"),
                    "ssh_port": self.config.get("secondary_ssh_port", "22"),
                    "priority": 140,
                    "state": "BACKUP",
                }
            )
        return legacy

    @staticmethod
    def validate_vrrp_router_id(value):
        """A VRRP virtual router ID is a whole number from 1 to 255."""
        return bool(re.fullmatch(r"[0-9]{1,3}", str(value).strip())) and 1 <= int(value) <= 255

    def vrrp_router_id(self):
        """The configured VRRP router ID (validated; default 51)."""
        value = self.config.get("vrrp_router_id", DEFAULT_VRRP_ROUTER_ID)
        if not self.validate_vrrp_router_id(value):
            raise ValueError(f"Invalid VRRP router ID: {value!r}")
        return int(value)

    def validate_ip(self, ip):
        """Validate IP address format and reject non-routable addresses."""
        try:
            addr = ip_address(ip)
            if addr.is_unspecified or addr.is_multicast or addr.is_reserved:
                return False
            return True
        except ValueError:
            return False

    def validate_pihole_api_host(self, host):
        """Validate an API target, allowing localhost ports for Docker tests."""
        if self.validate_ip(host):
            return True
        if not isinstance(host, str) or not host.startswith("localhost:"):
            return False
        _, port = host.split(":", 1)
        return port.isdigit() and self.validate_port(port)

    def validate_subnet(self, ip, netmask):
        """Validate if IP and netmask form a valid subnet."""
        try:
            ip_network(f"{ip}/{netmask}")
            return True
        except ValueError:
            return False

    def validate_interface_name(self, interface):
        """Validate network interface name to prevent command injection.

        Only allows alphanumeric characters, hyphens, underscores, and dots.
        """
        if not interface:
            return False
        # Interface names should be alphanumeric with limited special chars
        pattern = r"^[a-zA-Z0-9._-]{1,15}$"
        return bool(re.match(pattern, interface))

    def validate_port(self, port):
        """Validate port number is within valid range."""
        try:
            port_num = int(port)
            return 1 <= port_num <= 65535
        except (ValueError, TypeError):
            return False

    def validate_username(self, username):
        """Validate username to prevent injection attacks.

        Only allows alphanumeric characters, hyphens, underscores, and dots.
        """
        if not username:
            return False
        # Usernames should be alphanumeric with limited special chars
        pattern = r"^[a-zA-Z0-9._-]{1,32}$"
        return bool(re.match(pattern, username))

    def sanitize_input(self, input_str):
        """Sanitize user input by removing potentially dangerous characters.

        Returns sanitized string or None if input is invalid.
        """
        if not input_str:
            return None
        # Remove any shell metacharacters
        dangerous_chars = [
            "`",
            "$",
            ";",
            "|",
            "&",
            ">",
            "<",
            "(",
            ")",
            "{",
            "}",
            "[",
            "]",
            "\\",
            '"',
            "'",
            "\n",
            "\r",
        ]
        sanitized = input_str
        for char in dangerous_chars:
            if char in sanitized:
                return None
        return sanitized

    def escape_for_sed(self, text):
        """Escape special characters for safe use in sed replacement string.

        Escapes: /  \\  &  newline
        Uses # as delimiter to avoid issues with / in the text.
        """
        if not text:
            return text
        # Escape backslashes first (must be done before other escapes)
        escaped = text.replace("\\", "\\\\")
        # Escape & (special meaning in sed replacement)
        escaped = escaped.replace("&", "\\&")
        # Escape # (our delimiter)
        escaped = escaped.replace("#", "\\#")
        # Escape newlines
        escaped = escaped.replace("\n", "\\n")
        return escaped

    def check_host_reachable(self, ip):
        """Check if host is reachable."""
        try:
            return (
                subprocess.run(
                    ["ping", "-c", "1", "-W", "2", ip],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                ).returncode
                == 0
            )
        except:
            return False

    def generate_secure_password(self, length=32):
        """Generate a secure random password.

        Uses only alphanumeric characters to ensure compatibility with
        keepalived auth_pass and other config files that may have issues
        with special characters like !@#$%^&* in shell/config parsing.
        """
        alphabet = string.ascii_letters + string.digits
        return "".join(secrets.choice(alphabet) for _ in range(length))

    def validate_timezone(self, tz):
        """Validate timezone format to prevent shell injection."""
        if not tz:
            return False
        # Timezone format: Region/City or just a region (e.g., UTC)
        pattern = r"^[A-Za-z_]+(/[A-Za-z_]+)?$"
        return bool(re.match(pattern, tz)) and len(tz) <= 64

    def escape_for_env_file(self, value):
        """Escape value for safe use in .env file."""
        if not value:
            return ""
        value_str = str(value)
        # If value contains special chars, wrap in quotes and escape
        if any(c in value_str for c in ['"', "'", " ", "\n", "\r", "=", "#", "$", "`"]):
            escaped = value_str.replace("\\", "\\\\").replace('"', '\\"')
            return f'"{escaped}"'
        return value_str

    @staticmethod
    def _s(user):
        """Return 'sudo -n ' when the SSH user is not root, empty string otherwise.

        Uses -n (non-interactive) so sudo fails immediately instead of hanging
        when the user lacks NOPASSWD privileges, rather than waiting for a
        password prompt that can never be answered over a non-TTY SSH session.

        Usage: S = self._s(user)  →  f"{S}apt-get install ..."
        """
        return "" if user == "root" else "sudo -n "

    def _ssh_opts(self, host, port):
        """ssh options for host:port; the host key must be verified first."""
        if not ensure_host_key(host, port):
            raise HostKeyNotTrusted(f"SSH host key of {host}:{port} is not trusted")
        return host_key_opts()

    def verify_host_keys(self, servers):
        """Verify the SSH host key of every (name, ip, user, port) before any password is sent."""
        print(f"\n{Colors.CYAN}{Colors.BOLD}=== SSH Host Keys ==={Colors.END}")
        print("Checking the identity of every server before sending passwords...")
        # Check every host (no short-circuit), so all problems show at once
        results = [ensure_host_key(ip, port) for _name, ip, _user, port in servers]
        return all(results)

    def node_known_hosts_lines(self):
        """Verified known_hosts lines for every node, as the monitor connects to them."""
        return known_hosts_lines([(n["ip"], n.get("ssh_port", "22")) for n in self.config.get("nodes", [])])

    def known_hosts_install_cmd(self, host, lines, user="root", path="/root/.ssh/known_hosts"):
        """Shell command that replaces host's entries in a remote known_hosts with `lines`."""
        if not lines:
            raise HostKeyNotTrusted(f"No verified SSH host key for {host}")
        q = shlex.quote
        script = (
            f"umask 077 && mkdir -p {q(os.path.dirname(path))} && touch {q(path)} && "
            f"had_old=0; [ -e {q(path + '.old')} ] && had_old=1; "
            f"ssh-keygen -R {q(str(host))} -f {q(path)} >/dev/null 2>&1; "
            f'[ "$had_old" = 1 ] || rm -f -- {q(path + ".old")}; '
            f"printf '%s\\n' {' '.join(q(line) for line in lines)} >> {q(path)} && chmod 600 {q(path)}"
        )
        return f"{self._s(user)}bash -c {q(script)}"

    def remote_exec(self, host, user, port, command, password=None, retries=3, retry_delay=10):
        """Execute command on remote host via SSH.

        Uses environment variable for password to avoid exposure in process lists.
        Retries automatically on SSH connection failures (exit code 255) which can
        occur briefly after keepalived stops or when the remote host is recovering.
        """
        import time as _time

        ssh_opts = [
            *self._ssh_opts(host, port),
            "-o",
            "ConnectTimeout=30",
            "-o",
            "ServerAliveInterval=15",
            "-o",
            "ServerAliveCountMax=4",
        ]

        if self.config.get("ssh_key_path") and not password:
            cmd = ["ssh", "-i", self.config["ssh_key_path"], "-p", port] + ssh_opts
            env = None
        elif password:
            cmd = ["sshpass", "-e", "ssh", "-p", port] + ssh_opts
            env = os.environ.copy()
            env["SSHPASS"] = password
        else:
            cmd = ["ssh", "-p", port] + ssh_opts + ["-o", "BatchMode=yes"]
            env = None

        last_exc = None
        for attempt in range(1, retries + 1):
            try:
                kwargs = {"check": True}
                if env:
                    kwargs["env"] = env
                return subprocess.run(cmd + [f"{user}@{host}", command], **kwargs)
            except subprocess.CalledProcessError as e:
                last_exc = e
                # Exit code 255 = SSH connection-level failure (not remote command failure).
                # This can happen after keepalived restart, brief sshd reload, or OOM recovery.
                if e.returncode == 255 and attempt < retries:
                    if VERBOSE:
                        print(
                            f"\n│  SSH connection to {host} dropped (attempt {attempt}/{retries}), retrying in {retry_delay}s..."
                        )
                    _time.sleep(retry_delay)
                    continue
                raise
        raise last_exc  # unreachable, but satisfies type checkers

    def remote_copy(self, local_file, host, user, port, remote_path, password=None):
        """Copy file to remote host via SCP.

        Uses environment variable for password to avoid exposure in process lists.
        """
        # Use SSH key if available
        if self.config.get("ssh_key_path") and not password:
            cmd = [
                "scp",
                "-i",
                self.config["ssh_key_path"],
                "-P",
                port,
                *self._ssh_opts(host, port),
            ]
            return subprocess.run(cmd + [local_file, f"{user}@{host}:{remote_path}"], check=True)
        elif password:
            # Use environment variable instead of CLI argument for security
            cmd = [
                "sshpass",
                "-e",
                "scp",
                "-P",
                port,
                *self._ssh_opts(host, port),
            ]
            env = os.environ.copy()
            env["SSHPASS"] = password
            return subprocess.run(cmd + [local_file, f"{user}@{host}:{remote_path}"], check=True, env=env)
        else:
            cmd = [
                "scp",
                "-P",
                port,
                *self._ssh_opts(host, port),
                "-o",
                "BatchMode=yes",
            ]
            return subprocess.run(cmd + [local_file, f"{user}@{host}:{remote_path}"], check=True)

    def create_remote_staging_dir(self, host, user, port, password=None):
        """Create and return a private, unique remote directory for deployment files."""
        staging_dir = f"~/.cache/pihole-sentinel-deploy-{secrets.token_hex(16)}"
        self.remote_exec(
            host,
            user,
            port,
            f"umask 077 && mkdir -p ~/.cache && mkdir -- {staging_dir}",
            password,
        )
        return staging_dir

    def cleanup_remote_staging_dir(self, host, user, port, staging_dir, password=None):
        """Best-effort cleanup that must not mask a deployment result."""
        try:
            self.remote_exec(host, user, port, f"rm -rf -- {staging_dir}", password)
        except (subprocess.CalledProcessError, FileNotFoundError) as error:
            if VERBOSE:
                print(f"│  Warning: failed to clean up remote staging dir on {host}: {error}")

    def configure_timezone_and_ntp(self, host, user, port, password=None, timezone=None):
        """Configure timezone and enable NTP synchronization on remote host."""
        # Auto-detect timezone if not specified
        if timezone is None:
            try:
                result = subprocess.run(
                    ["timedatectl", "show", "--property=Timezone", "--value"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                timezone = result.stdout.strip() or "Europe/Amsterdam"
            except Exception:
                timezone = "Europe/Amsterdam"  # Fallback

        # Validate timezone format to prevent shell injection
        if not self.validate_timezone(timezone):
            print(f"{Colors.YELLOW}├─ Invalid timezone format '{timezone}', using Europe/Amsterdam{Colors.END}")
            timezone = "Europe/Amsterdam"

        print(f"{Colors.CYAN}├─ Configuring timezone ({timezone}) and NTP...{Colors.END}")
        S = self._s(user)
        try:
            # Set timezone — pass as positional argument, not embedded in shell string
            self.remote_exec(host, user, port, f"{S}timedatectl set-timezone -- {timezone}", password)

            # Try to enable NTP (will be skipped in containers, which sync from host)
            try:
                self.remote_exec(
                    host,
                    user,
                    port,
                    f"{S}systemctl enable systemd-timesyncd >/dev/null 2>&1 || true",
                    password,
                )
                self.remote_exec(
                    host,
                    user,
                    port,
                    f"{S}systemctl start systemd-timesyncd >/dev/null 2>&1 || true",
                    password,
                )
                self.remote_exec(
                    host,
                    user,
                    port,
                    f"{S}timedatectl set-ntp true >/dev/null 2>&1 || true",
                    password,
                )
            except:
                pass  # Containers sync time from host, so NTP service not needed

            print(f"{Colors.GREEN}├─ ✓ Timezone set to {timezone}{Colors.END}")
            return True
        except subprocess.CalledProcessError as e:
            print(f"{Colors.RED}├─ ✗ Failed to configure timezone: {e}{Colors.END}")
            return False

    def install_remote_dependencies(self, host, user, port, password=None, packages=None, role="pihole"):
        """Install system dependencies on remote host.

        Args:
            role: "pihole" (includes keepalived) or "monitor" (excludes keepalived —
                  the monitor service does not participate in VRRP and does not need it).
        """
        if packages is None:
            base_packages = [
                "build-essential",
                "python3-dev",
                "python3-pip",
                "arping",
                "iproute2",
                "iputils-ping",
                "sqlite3",
                "python3-venv",
                "sshpass",
                "dnsutils",
                "curl",
                # Verifies the signature of releases for one-click updates
                "minisign",
            ]
            if role == "pihole":
                packages = ["keepalived"] + base_packages
            else:
                packages = base_packages

        print(f"\n┌─ Installing system dependencies on {host}")
        print(f"│  Packages: {len(packages)} total")

        S = self._s(user)

        try:
            # Update package lists
            print(f"│  [░░░░░░░░░░░░░░░░░░░░] 0%   Updating package lists...", end="\r")
            if VERBOSE:
                self.remote_exec(
                    host,
                    user,
                    port,
                    f"{S}apt-get update -o Acquire::Retries=3",
                    password,
                )
            else:
                # Keep stdout quiet but let stderr through so failures are visible
                self.remote_exec(
                    host,
                    user,
                    port,
                    f"{S}apt-get update -o Acquire::Retries=3 -qq >/dev/null",
                    password,
                )
            print(f"│  [████░░░░░░░░░░░░░░░░] 20%  Package lists updated     ")

            # Install packages (this is the slow part)
            print(f"│  [████░░░░░░░░░░░░░░░░] 20%  Installing packages...", end="\r")
            pkg_list = " ".join(packages)
            if VERBOSE:
                print(f"\n│  Installing: {pkg_list}")
            self.remote_exec(
                host,
                user,
                port,
                (
                    f"{S}env DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a "
                    "apt-get install -y "
                    "-o Dpkg::Use-Pty=0 "
                    "-o DPkg::Lock::Timeout=120 "
                    "-o Acquire::Retries=3 "
                    f"{pkg_list}"
                ),
                password,
            )

            print(f"│  [████████████████████] 100% Installation complete!    ")
            print(f"└─ ✓ Dependencies installed on {host}\n")
            return True
        except subprocess.CalledProcessError as e:
            print(f"\n└─ ✗ Failed to install dependencies on {host}: {e}\n")
            return False

    def deploy_to_remote(self, host, user, port, files_to_copy, commands_to_run):
        """Deploy files and run commands on remote host."""
        try:
            print(f"\nDeploying to {host}...")

            # Copy files
            for local_file, remote_path in files_to_copy:
                print(f"  Copying {local_file} to {remote_path}...")
                self.remote_copy(local_file, host, user, port, remote_path)

            # Run commands
            for cmd in commands_to_run:
                print(f"  Running: {cmd[:50]}...")
                self.remote_exec(host, user, port, cmd)

            print(f"✓ Deployment to {host} successful!")
            return True
        except subprocess.CalledProcessError as e:
            print(f"✗ Deployment to {host} failed: {e}")
            return False

    def get_interface_names(self):
        """Get list of physical network interfaces (filtered)."""
        interfaces = []
        try:
            if os.path.exists("/sys/class/net"):
                all_interfaces = os.listdir("/sys/class/net")
                # Filter out virtual/unwanted interfaces
                skip_prefixes = (
                    "lo",
                    "docker",
                    "br-",
                    "veth",
                    "tailscale",
                    "bonding_masters",
                    "virbr",
                    "tun",
                    "tap",
                )
                interfaces = [
                    iface for iface in all_interfaces if not any(iface.startswith(prefix) for prefix in skip_prefixes)
                ]
                # Sort to prioritize common physical interface names
                priority = ["eth0", "ens18", "enp3s0", "eno1"]
                interfaces.sort(
                    key=lambda x: (
                        x not in priority,
                        priority.index(x) if x in priority else 999,
                        x,
                    )
                )
        except:
            pass
        return interfaces or ["eth0", "ens18", "enp3s0"]

    def collect_network_config(self):
        """Collect network configuration interactively."""
        print("\n=== Network Configuration ===")

        # Get network interface
        interfaces = self.get_interface_names()
        if len(interfaces) == 0:
            interfaces = ["eth0"]

        print(f"\n{Colors.CYAN}Physical network interfaces detected:{Colors.END}")
        for i, iface in enumerate(interfaces[:5], 1):  # Show max 5
            marker = f"{Colors.GREEN}(default){Colors.END}" if i == 1 else ""
            print(f"  {i}. {iface} {marker}")
        if len(interfaces) > 5:
            print(f"  ... and {len(interfaces) - 5} more")

        while True:
            interface = input(
                f"\n{Colors.BOLD}Enter network interface name [{Colors.CYAN}{interfaces[0]}{Colors.END}]:{Colors.END} "
            ).strip()
            if not interface:
                interface = interfaces[0]
            # Validate interface name to prevent command injection
            if not self.validate_interface_name(interface):
                print(
                    f"{Colors.RED}Error: Invalid interface name! Only alphanumeric characters, dots, hyphens, and underscores allowed.{Colors.END}"
                )
                continue
            if interface in interfaces:
                self.config["interface"] = interface
                print(f"{Colors.GREEN}✓ Using interface: {interface}{Colors.END}")
                break
            print(f"{Colors.YELLOW}Warning: '{interface}' not in detected physical interfaces.{Colors.END}")
            confirm = input(f"Are you sure you want to use '{interface}'? (y/N): ").strip().lower()
            if confirm == "y":
                self.config["interface"] = interface
                break

        # Ask how many Pi-hole nodes to configure (minimum 2 for HA)
        def _valid_node_count(v):
            return v.isdigit() and int(v) >= 2

        print(f"\n{Colors.CYAN}{Colors.BOLD}How many Pi-hole nodes do you want to configure?{Colors.END}")
        print(f"{Colors.YELLOW}Minimum is 2 for High Availability. Add more for extra redundancy.{Colors.END}")
        num_nodes = int(
            self._ask_required(
                f"{Colors.BOLD}Number of Pi-hole nodes [2]:{Colors.END} ",
                _valid_node_count,
                "Must be a number >= 2",
                default="2",
            )
        )

        # Get IP addresses
        detected_range = detect_local_ip_range()
        if detected_range:
            self.config["ip_range"] = detected_range

        print(f"\n{Colors.YELLOW}NOTE: All IP addresses must be in the same subnet!{Colors.END}")
        while True:
            print(f"\n{Colors.BOLD}Choose IP configuration method:{Colors.END}")
            print(f"  1. {Colors.CYAN}Quick setup{Colors.END} (enter IP range once, then last octet for each device)")
            print(f"  2. Manual setup (enter full IP addresses)")

            setup_choice = input(f"\n{Colors.BOLD}Choice [1]:{Colors.END} ").strip() or "1"

            node_ips = []

            if setup_choice == "1":
                # Quick setup - IP range + last octet
                print(f"\n{Colors.CYAN}Quick Setup:{Colors.END}")
                default_range = self.config.get("ip_range") or detected_range
                if not default_range:
                    print(f"{Colors.YELLOW}No IP range auto-detected; please enter it manually.{Colors.END}")
                else:
                    print(f"Auto-detected range: {Colors.CYAN}{default_range}.x{Colors.END}")

                print("Enter the first 3 octets of your IP range (e.g., 192.168.178)")
                prompt = f"{Colors.BOLD}IP range{Colors.END}"
                if default_range:
                    prompt += f" [{default_range}]"
                prompt += ": "
                ip_range = input(prompt).strip()
                if not ip_range and default_range:
                    ip_range = default_range
                if not ip_range:
                    print(f"{Colors.RED}Error: IP range is required.{Colors.END}")
                    continue

                # Validate IP range format
                parts = ip_range.split(".")
                if len(parts) != 3:
                    print(
                        f"{Colors.RED}Error: Invalid IP range! Must be exactly 3 octets (e.g., 192.168.178){Colors.END}"
                    )
                    continue

                if not all(part.isdigit() and 0 <= int(part) <= 255 for part in parts):
                    print(f"{Colors.RED}Error: Invalid IP range! Each octet must be 0-255{Colors.END}")
                    continue

                def _valid_octet(v):
                    return v.isdigit() and 0 <= int(v) <= 255

                print(f"\n{Colors.CYAN}Enter last octet for each device (using {ip_range}.X):{Colors.END}")
                try:
                    for i in range(1, num_nodes + 1):
                        label = self._node_label(i, num_nodes)
                        octet = self._ask_required(
                            f"{label:<18} ({ip_range}.): ",
                            _valid_octet,
                            "Must be 0-255",
                        )
                        node_ips.append(f"{ip_range}.{octet}")
                    vip_octet = self._ask_required(
                        f"{'Virtual IP (VIP)':<18} ({ip_range}.): ",
                        _valid_octet,
                        "Must be 0-255",
                    )
                    gateway_octet = self._ask_required(
                        f"{'Network gateway':<18} ({ip_range}.): ",
                        _valid_octet,
                        "Must be 0-255",
                    )
                    vip = f"{ip_range}.{vip_octet}"
                    gateway = f"{ip_range}.{gateway_octet}"
                    self.config["ip_range"] = ip_range
                except ValueError:
                    print(f"{Colors.RED}Error: Invalid octet value!{Colors.END}")
                    continue
            else:
                # Manual setup - full IP addresses
                print(f"\n{Colors.CYAN}Manual Setup:{Colors.END}")
                print("Enter full IP addresses:")
                for i in range(1, num_nodes + 1):
                    label = self._node_label(i, num_nodes)
                    node_ips.append(self._ask_required(f"{label} IP: ", self.validate_ip, "Invalid IP address"))
                vip = self._ask_required("Virtual IP (VIP) address: ", self.validate_ip, "Invalid IP address")
                gateway = self._ask_required("Network gateway IP: ", self.validate_ip, "Invalid IP address")

            # Validate all IPs
            all_ips = node_ips + [vip, gateway]
            if not all(map(self.validate_ip, all_ips)):
                print(f"{Colors.RED}Error: Invalid IP address format!{Colors.END}")
                continue

            # Check for duplicate node IPs
            if len(set(node_ips)) != len(node_ips):
                print(f"{Colors.RED}Error: Duplicate node IP addresses detected!{Colors.END}")
                continue

            # Check if IPs are in same subnet
            try:
                netmask = "24"  # Assuming /24 network
                network = str(ip_network(f"{node_ips[0]}/{netmask}", strict=False).network_address)
                if not all(ip_address(ip) in ip_network(f"{network}/{netmask}") for ip in all_ips):
                    print(f"{Colors.RED}Error: IP addresses must be in the same subnet!{Colors.END}")
                    continue
            except ValueError as e:
                print(f"{Colors.RED}Error: {e}{Colors.END}")
                continue

            # Build node list with VRRP priorities (descending by 10, first = MASTER)
            nodes = []
            for i, ip in enumerate(node_ips, start=1):
                nodes.append(
                    {
                        "index": i,
                        "ip": ip,
                        "name": self._node_name(i, num_nodes),
                        "priority": 150 - (i - 1) * 10,
                        "state": "MASTER" if i == 1 else "BACKUP",
                    }
                )

            # Every VRRP group on a network needs its own router ID; a second
            # keepalived setup with the same ID makes both groups misbehave.
            print(
                f"\n{Colors.CYAN}VRRP router ID: every keepalived/VRRP group on this network "
                f"needs its own ID (1-255).{Colors.END}"
            )
            print("Keep the default unless another VRRP setup on your network already uses it.")
            router_id = int(
                self._ask_required(
                    f"{Colors.BOLD}VRRP router ID [{DEFAULT_VRRP_ROUTER_ID}]:{Colors.END} ",
                    self.validate_vrrp_router_id,
                    "Must be a whole number from 1 to 255",
                    default=str(DEFAULT_VRRP_ROUTER_ID),
                )
            )

            # Show summary
            print(f"\n{Colors.GREEN}✓ IP Configuration:{Colors.END}")
            for node in nodes:
                print(f"  {node['name']:<20} {node['ip']}  " f"(priority {node['priority']}, {node['state']})")
            print(f"  {'Virtual IP (VIP)':<20} {vip}")
            print(f"  {'Network gateway':<20} {gateway}")
            print(f"  {'VRRP router ID':<20} {router_id}")

            confirm = input(f"\n{Colors.BOLD}Is this correct? (Y/n):{Colors.END} ").strip().lower()
            if confirm == "n":
                continue

            self.config.update(
                {
                    "nodes": nodes,
                    # Backward-compat aliases (node 1 = primary, node 2 = secondary)
                    "primary_ip": nodes[0]["ip"],
                    "secondary_ip": nodes[1]["ip"],
                    "vip": vip,
                    "gateway": gateway,
                    "netmask": netmask,
                    "vrrp_router_id": router_id,
                }
            )
            break

    def collect_dhcp_config(self):
        """Collect DHCP failover configuration."""
        print(f"\n{Colors.CYAN}{Colors.BOLD}=== DHCP Configuration ==={Colors.END}")

        while True:
            dhcp = input(f"\n{Colors.BOLD}Do you use DHCP on your Pi-holes? (Y/n):{Colors.END} ").lower()
            if dhcp in ["y", "n", ""]:
                # Default to 'y' if user just presses Enter
                self.config["dhcp_enabled"] = dhcp != "n"
                break
            print(f"{Colors.RED}Please enter 'y' or 'n'{Colors.END}")

        # Config sync — optional, can be skipped when using nebula-sync or similar
        print(f"\n{Colors.CYAN}{Colors.BOLD}=== Configuration Sync ==={Colors.END}")
        print(f"{Colors.CYAN}Pi-hole Sentinel can sync settings from primary → secondary automatically.{Colors.END}")
        print(f"{Colors.CYAN}Skip this if you already use nebula-sync, gravity-sync, or similar.{Colors.END}")
        while True:
            use_sync = input(f"\n{Colors.BOLD}Enable built-in config sync? (Y/n):{Colors.END} ").strip().lower()
            if use_sync in ["y", "n", ""]:
                self.config["enable_sync"] = use_sync != "n"
                break
            print(f"{Colors.RED}Please enter 'y' or 'n'{Colors.END}")

        if self.config["enable_sync"]:
            while True:
                interval = (
                    input(
                        f"\n{Colors.BOLD}Sync interval in minutes [{Colors.CYAN}10{Colors.END}]:{Colors.END} "
                    ).strip()
                    or "10"
                )
                if interval.isdigit() and 1 <= int(interval) <= 1440:
                    self.config["sync_interval"] = int(interval)
                    print(f"{Colors.GREEN}✓ Config sync every {interval} minutes{Colors.END}")
                    break
                print(f"{Colors.RED}Enter a number between 1 and 1440 (24 hours){Colors.END}")
        else:
            print(f"{Colors.YELLOW}✓ Built-in sync disabled — using your own sync solution{Colors.END}")

    MONITOR_KEY_COMMENT = MONITOR_KEY_COMMENT
    MONITOR_COMMAND = "/usr/local/bin/sentinel-monitor-cmd"
    _PUBKEY_RE = re.compile(
        r"^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(?:256|384|521)) ([A-Za-z0-9+/]+=*)(?: ([A-Za-z0-9@._+-]{0,64}))?$"
    )
    _SSH_USER_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")

    def monitor_key_path(self):
        """Path of the monitor's dedicated SSH key on the installer machine."""
        return os.path.expanduser("~/.ssh/id_pihole_sentinel_monitor")

    def ensure_monitor_key(self):
        """Create the monitor's dedicated SSH key if needed and return its path.

        The monitor service only needs to switch DHCP_ENABLED on the nodes, so
        it gets its own key that every node restricts to that single command
        (see install_monitor_key_on_node). Returns None on failure.
        """
        key_path = self.monitor_key_path()
        if os.path.exists(key_path) and os.path.exists(f"{key_path}.pub"):
            return key_path
        try:
            os.makedirs(os.path.dirname(key_path), mode=0o700, exist_ok=True)
            subprocess.run(
                [
                    "ssh-keygen",
                    "-t",
                    "ed25519",
                    "-f",
                    key_path,
                    "-N",
                    "",
                    "-C",
                    self.MONITOR_KEY_COMMENT,
                    "-q",
                ],
                check=True,
                capture_output=True,
            )
            return key_path
        except (OSError, subprocess.CalledProcessError) as e:
            print(f"{Colors.RED}✗ Failed to generate the monitor SSH key: {e}{Colors.END}")
            return None

    def monitor_source_ip(self):
        """IP address the monitor connects from (for authorized_keys from=)."""
        if self.config.get("separate_monitor") and self.config.get("monitor_ip"):
            return self.config["monitor_ip"]
        return self.config.get("primary_ip")

    @classmethod
    def authorized_keys_install_cmd(cls, pub_key, options=""):
        """Shell command that installs pub_key in ~/.ssh/authorized_keys once.

        Any existing line with the same key (restricted or not) is replaced, so
        re-running the installer upgrades an old unrestricted entry instead of
        adding a duplicate. Raises ValueError for anything that is not a plain
        OpenSSH public key, because the key ends up inside a shell command.
        """
        match = cls._PUBKEY_RE.match(pub_key.strip())
        if not match:
            raise ValueError("Not a valid OpenSSH public key")
        if "'" in options or "\n" in options:
            raise ValueError("Invalid authorized_keys options")
        key_type, key_body, comment = match.group(1), match.group(2), match.group(3) or ""
        line = " ".join(part for part in (options, key_type, key_body, comment) if part)
        return (
            "umask 077 && mkdir -p ~/.ssh && touch ~/.ssh/authorized_keys && "
            "tmp=$(mktemp ~/.ssh/authorized_keys.XXXXXX) && "
            f"{{ grep -vF -- '{key_body}' ~/.ssh/authorized_keys || true; }} > \"$tmp\" && "
            f"printf '%s\\n' '{line}' >> \"$tmp\" && "
            'chmod 600 "$tmp" && mv -f "$tmp" ~/.ssh/authorized_keys'
        )

    def install_monitor_key_on_node(self, host, user, port, password=None):
        """Allow the monitor's key on a node for the DHCP push command only."""
        key_path = self.ensure_monitor_key()
        source_ip = self.monitor_source_ip()
        if not key_path or not source_ip or not self.validate_ip(source_ip):
            raise RuntimeError("Monitor SSH key or monitor IP unavailable")
        if not self._SSH_USER_RE.match(str(user)):
            raise RuntimeError(f"Unsupported SSH user name: {user!r}")
        with open(f"{key_path}.pub", "r") as f:
            pub_key = f.read().strip()
        options = f'restrict,from="{source_ip}",command="{self.MONITOR_COMMAND}"'
        self.remote_exec(host, user, port, self.authorized_keys_install_cmd(pub_key, options), password)

        if user != "root":
            # Non-root SSH user: allow exactly the monitor's actions through sudo.
            # "update *" is a sudoers wildcard; sentinel-monitor-cmd accepts only
            # a strict X.Y.Z version there and the release must be signed.
            cmd = self.MONITOR_COMMAND
            rule = (
                f"{user} ALL=(root) NOPASSWD: {cmd} set-dhcp true, "
                f"{cmd} set-dhcp false, {cmd} update-status, "
                f"{cmd} update-rollback, {cmd} update *"
            )
            S = self._s(user)
            self.remote_exec(
                host,
                user,
                port,
                "tmp=$(mktemp) && "
                f"printf '%s\\n' '{rule}' > \"$tmp\" && "
                f'{S}visudo -cf "$tmp" >/dev/null && '
                f'{S}install -o root -g root -m 440 "$tmp" /etc/sudoers.d/pihole-sentinel-monitor; '
                'rc=$?; rm -f "$tmp"; exit $rc',
                password,
            )

    RELEASE_PUBKEY_SRC = "keys/release-signing.pub"
    RELEASE_PUBKEY_DEST = "/etc/pihole-sentinel/release-signing.pub"

    def release_pubkey_available(self):
        """Whether the repo carries the public key that signs releases."""
        return os.path.isfile(self.RELEASE_PUBKEY_SRC)

    def monitor_updater_files(self, staging_dir):
        """(local source, staged name) pairs for the monitor's one-click updater."""
        files = [
            ("dashboard/sentinel_rollout.py", f"{staging_dir}/sentinel_rollout.py"),
            ("systemd/pihole-sentinel-update.service", f"{staging_dir}/pihole-sentinel-update.service"),
            ("systemd/pihole-sentinel-update.path", f"{staging_dir}/pihole-sentinel-update.path"),
            ("requirements.txt", f"{staging_dir}/monitor-requirements.txt"),
        ]
        if self.release_pubkey_available():
            files.append((self.RELEASE_PUBKEY_SRC, f"{staging_dir}/release-signing.pub"))
        return files

    def monitor_updater_commands(self, staging_dir, S):
        """Shell commands that install the updater from staging_dir on the monitor.

        The dashboard (user pihole-monitor) only gets write access to
        /opt/pihole-monitor/update; the updater itself runs as root from a
        systemd path unit and verifies every release signature.
        """
        commands = [
            f"{S}install -d -o root -g root -m 755 /usr/local/lib/pihole-sentinel /var/lib/pihole-sentinel /etc/pihole-sentinel",
            f"{S}install -o root -g root -m 644 {staging_dir}/sentinel_rollout.py /usr/local/lib/pihole-sentinel/sentinel_rollout.py",
            f"{S}install -o root -g root -m 644 {staging_dir}/pihole-sentinel-update.service /etc/systemd/system/pihole-sentinel-update.service",
            f"{S}install -o root -g root -m 644 {staging_dir}/pihole-sentinel-update.path /etc/systemd/system/pihole-sentinel-update.path",
            # Lets the first one-click update skip pip when requirements did not change
            f"{S}install -o root -g root -m 644 {staging_dir}/monitor-requirements.txt /var/lib/pihole-sentinel/monitor-requirements.txt",
            f"{S}install -d -o pihole-monitor -g pihole-monitor -m 700 /opt/pihole-monitor/update",
        ]
        if self.release_pubkey_available():
            commands.append(
                f"{S}install -o root -g root -m 644 {staging_dir}/release-signing.pub {self.RELEASE_PUBKEY_DEST}"
            )
        return commands

    def monitor_updater_enable_commands(self, S):
        if not self.release_pubkey_available():
            return []
        return [
            f"{S}systemctl daemon-reload",
            f"{S}systemctl enable --now pihole-sentinel-update.path >/dev/null 2>&1",
        ]

    def node_updater_commands(self, staging_dir, S):
        """Shell commands that prepare a node for verified one-click updates."""
        commands = [
            f"{S}install -d -o root -g root -m 755 /etc/pihole-sentinel /var/lib/pihole-sentinel",
            f"{S}install -o root -g root -m 644 {staging_dir}/node-version /etc/pihole-sentinel/node-version",
        ]
        if self.release_pubkey_available():
            commands.append(
                f"{S}install -o root -g root -m 644 {staging_dir}/release-signing.pub {self.RELEASE_PUBKEY_DEST}"
            )
        return commands

    def setup_ssh_keys(self):
        """Generate SSH key and distribute to all servers."""
        print(f"\n{Colors.CYAN}{Colors.BOLD}=== SSH Key Setup ==={Colors.END}")
        print(f"Setting up passwordless SSH access to all servers...")

        # Check if SSH key already exists
        ssh_key_path = os.path.expanduser("~/.ssh/id_pihole_sentinel")
        if os.path.exists(ssh_key_path):
            print(f"\n{Colors.YELLOW}Existing SSH key found: {ssh_key_path}{Colors.END}")
            reuse = input("Use existing key? (Y/n): ").strip().lower()
            if reuse != "n":
                print(f"{Colors.GREEN}✓ Using existing SSH key{Colors.END}")
                return ssh_key_path

        # Generate new SSH key
        print(f"\n{Colors.CYAN}Generating new SSH key...{Colors.END}")
        try:
            subprocess.run(
                [
                    "ssh-keygen",
                    "-t",
                    "ed25519",
                    "-f",
                    ssh_key_path,
                    "-N",
                    "",  # No passphrase
                    "-C",
                    SETUP_KEY_COMMENT,
                ],
                check=True,
                capture_output=True,
            )
            print(f"{Colors.GREEN}✓ SSH key generated{Colors.END}")
        except subprocess.CalledProcessError as e:
            print(f"{Colors.RED}✗ Failed to generate SSH key: {e}{Colors.END}")
            return None

        return ssh_key_path

    def distribute_ssh_key(self, host, user, port, password, key_path):
        """Distribute SSH public key to a remote host."""
        pub_key_path = f"{key_path}.pub"

        try:
            # Read public key
            with open(pub_key_path, "r") as f:
                pub_key = f.read().strip()

            # Copy key to remote host
            print(f"  Copying SSH key to {user}@{host}...", end=" ")

            # Use sshpass with environment variable to authenticate and add key (secure)
            cmd = [
                "sshpass",
                "-e",
                "ssh",
                "-p",
                port,
                *self._ssh_opts(host, port),
                "-o",
                "ConnectTimeout=10",
                f"{user}@{host}",
                self.authorized_keys_install_cmd(pub_key),
            ]

            env = os.environ.copy()
            env["SSHPASS"] = password
            result = subprocess.run(cmd, capture_output=True, timeout=15, env=env)

            if result.returncode == 0:
                # Test the key
                test_cmd = [
                    "ssh",
                    "-i",
                    key_path,
                    "-p",
                    port,
                    *self._ssh_opts(host, port),
                    "-o",
                    "BatchMode=yes",
                    "-o",
                    "ConnectTimeout=5",
                    f"{user}@{host}",
                    "echo 'OK'",
                ]
                test = subprocess.run(test_cmd, capture_output=True, timeout=10)

                if test.returncode == 0:
                    print(f"{Colors.GREEN}✓{Colors.END}")
                    return True
                else:
                    print(f"{Colors.RED}✗ (key test failed){Colors.END}")
                    return False
            else:
                print(f"{Colors.RED}✗ (copy failed){Colors.END}")
                return False

        except Exception as e:
            print(f"{Colors.RED}✗ (error: {e}){Colors.END}")
            return False

    def _setup_cross_node_ssh(self, host_a, user_a, port_a, host_b, user_b, port_b):
        """Setup passwordless SSH between two Pi-hole nodes.

        Generates an ed25519 key on host_a (if not present) and adds its
        public key to host_b's authorized_keys, then vice versa.
        Uses the already-established SSH from the installer to orchestrate.
        """
        try:
            for src, src_u, src_p, dst, dst_u, dst_p, label in [
                (
                    host_a,
                    user_a,
                    port_a,
                    host_b,
                    user_b,
                    port_b,
                    f"{host_a} → {host_b}",
                ),
                (
                    host_b,
                    user_b,
                    port_b,
                    host_a,
                    user_a,
                    port_a,
                    f"{host_b} → {host_a}",
                ),
            ]:
                print(f"  Setting up {label}...", end=" ", flush=True)
                # Generate key on source if it doesn't exist
                self.remote_exec(
                    src,
                    src_u,
                    src_p,
                    'test -f /root/.ssh/id_ed25519 || ssh-keygen -t ed25519 -f /root/.ssh/id_ed25519 -N "" -q',
                )
                # Read public key from source
                ssh_cmd = [
                    "ssh",
                    "-p",
                    src_p,
                    *self._ssh_opts(src, src_p),
                    "-o",
                    "ConnectTimeout=10",
                ]
                if self.config.get("ssh_key_path"):
                    ssh_cmd += ["-i", self.config["ssh_key_path"]]
                else:
                    ssh_cmd += ["-o", "BatchMode=yes"]
                result = subprocess.run(
                    ssh_cmd + [f"{src_u}@{src}", "cat /root/.ssh/id_ed25519.pub"],
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                if result.returncode != 0:
                    print(f"{Colors.RED}✗ (failed to read key){Colors.END}")
                    return False
                # Mark the entry with our own comment so the uninstaller can
                # find it again (the key's original comment is dropped).
                pub_key = " ".join(result.stdout.strip().split()[:2] + [SYNC_KEY_COMMENT])
                # Add to destination authorized_keys: replaces an older entry of
                # the same key, only valid from the source node's IP, without
                # port/agent/X11 forwarding (the sync needs a shell and rsync).
                options = f'from="{src}",{SYNC_KEY_OPTIONS}'
                self.remote_exec(
                    dst,
                    dst_u,
                    dst_p,
                    "HOME=/root; " + self.authorized_keys_install_cmd(pub_key, options),
                )
                # Give the source the destination's verified host key, so the
                # sync job (ssh root@<ip>, port 22) checks it instead of
                # trusting whatever answers on first contact.
                self.remote_exec(
                    src,
                    src_u,
                    src_p,
                    self.known_hosts_install_cmd(dst, known_hosts_lines([(dst, dst_p)], name_port=22), user=src_u),
                )
                print(f"{Colors.GREEN}✓{Colors.END}")
            return True
        except Exception as e:
            print(f"{Colors.RED}✗ (error: {e}){Colors.END}")
            return False

    def collect_monitor_config(self):
        """Collect monitoring server configuration."""
        print(f"\n{Colors.CYAN}{Colors.BOLD}=== Monitor Configuration ==={Colors.END}")

        while True:
            monitor_type = (
                input(
                    f"\n{Colors.BOLD}Where to install the monitor?{Colors.END}\n1. Separate server {Colors.GREEN}(recommended){Colors.END}\n2. On primary Pi-hole\nChoice [{Colors.CYAN}1{Colors.END}]: "
                ).strip()
                or "1"
            )
            if monitor_type in ["1", "2"]:
                self.config["separate_monitor"] = monitor_type == "1"
                break
            print(f"{Colors.RED}Please enter '1' or '2'{Colors.END}")

        if self.config["separate_monitor"]:
            while True:
                default_range = self.config.get("ip_range")

                if default_range:
                    print(f"\n{Colors.CYAN}Monitor IP (quick){Colors.END} — using range {default_range}.X")
                    monitor_octet = input(f"Last octet for monitor ({default_range}.): ").strip()

                    try:
                        if not monitor_octet.isdigit() or not 0 <= int(monitor_octet) <= 255:
                            print(f"{Colors.RED}Error: Invalid octet! Must be 0-255{Colors.END}")
                            continue
                        monitor_ip = f"{default_range}.{monitor_octet}"
                    except ValueError:
                        print(f"{Colors.RED}Error: Invalid octet!{Colors.END}")
                        continue
                else:
                    monitor_ip = input(f"\n{Colors.BOLD}Monitor server IP:{Colors.END} ").strip()

                if self.validate_ip(monitor_ip):
                    self.config["monitor_ip"] = monitor_ip

                    # Validate SSH user
                    while True:
                        ssh_user = input(f"SSH user [{Colors.CYAN}root{Colors.END}]: ").strip() or "root"
                        if self.validate_username(ssh_user):
                            self.config["monitor_ssh_user"] = ssh_user
                            break
                        print(f"{Colors.RED}Error: Invalid username!{Colors.END}")

                    # Validate SSH port
                    while True:
                        ssh_port = input(f"SSH port [{Colors.CYAN}22{Colors.END}]: ").strip() or "22"
                        if self.validate_port(ssh_port):
                            self.config["monitor_ssh_port"] = ssh_port
                            break
                        print(f"{Colors.RED}Error: Invalid port! Must be between 1-65535.{Colors.END}")

                    if self.check_host_reachable(monitor_ip):
                        print(f"{Colors.GREEN}✓ Monitor server is reachable{Colors.END}")
                        break
                    else:
                        proceed = input(
                            f"{Colors.YELLOW}⚠ Warning: Monitor server not reachable. Proceed anyway? (y/N):{Colors.END} "
                        ).lower()
                        if proceed == "y":
                            break
                print(f"{Colors.RED}Please enter a valid IP address{Colors.END}")
        else:
            self.config["monitor_ip"] = self.config["primary_ip"]
            self.config["monitor_ssh_user"] = "root"
            self.config["monitor_ssh_port"] = "22"
            print(
                f"\n{Colors.GREEN}✓ Monitor will be installed on primary Pi-hole: {self.config['monitor_ip']}{Colors.END}"
            )

    def collect_pihole_config(self):
        """Collect Pi-hole SSH configuration."""
        print(f"\n{Colors.CYAN}{Colors.BOLD}=== Pi-hole SSH Configuration ==={Colors.END}")

        # Set defaults for all servers
        print(f"\nSSH access configuration (same for all servers):")

        # Validate SSH user
        while True:
            ssh_user = input(f"SSH user [{Colors.CYAN}root{Colors.END}]: ").strip() or "root"
            if self.validate_username(ssh_user):
                break
            print(
                f"{Colors.RED}Error: Invalid username! Only alphanumeric, dots, hyphens, and underscores allowed.{Colors.END}"
            )

        # Validate SSH port
        while True:
            ssh_port = input(f"SSH port [{Colors.CYAN}22{Colors.END}]: ").strip() or "22"
            if self.validate_port(ssh_port):
                break
            print(f"{Colors.RED}Error: Invalid port! Must be between 1-65535.{Colors.END}")

        # Apply to all Pi-hole nodes (same SSH user/port for all)
        nodes = self.config.get("nodes", [])
        for node in nodes:
            node["ssh_user"] = ssh_user
            node["ssh_port"] = ssh_port
        # Backward-compat aliases (node 1 = primary, node 2 = secondary)
        self.config["primary_ssh_user"] = ssh_user
        self.config["primary_ssh_port"] = ssh_port
        self.config["secondary_ssh_user"] = ssh_user
        self.config["secondary_ssh_port"] = ssh_port

        if self.config.get("monitor_ssh_user") is None:
            self.config["monitor_ssh_user"] = ssh_user
            self.config["monitor_ssh_port"] = ssh_port

        servers = []
        if self.config["separate_monitor"]:
            servers.append(
                (
                    "monitor",
                    self.config["monitor_ip"],
                    self.config["monitor_ssh_user"],
                    self.config["monitor_ssh_port"],
                )
            )
        for node in nodes:
            servers.append((f"node{node['index']}", node["ip"], node["ssh_user"], node["ssh_port"]))

        # Verify every host key first: no password goes to an unverified host
        if not self.verify_host_keys(servers):
            print(f"\n{Colors.RED}Not every SSH host key is trusted. Exiting.{Colors.END}")
            sys.exit(1)

        print(f"\n{Colors.CYAN}Now we'll ask for SSH passwords to setup passwordless access.{Colors.END}")
        print(f"{Colors.CYAN}Passwords are only needed once to distribute SSH keys.{Colors.END}")

        # Collect passwords for all servers
        passwords = {}
        same_pw = (
            input(f"\n{Colors.BOLD}Use the same SSH password for all servers? (Y/n):{Colors.END} ").strip().lower()
        )
        if same_pw != "n":
            shared_pw = getpass(f"{Colors.BOLD}SSH password for all servers:{Colors.END} ")
            for name, ip, user, port in servers:
                passwords[name] = shared_pw
            # Clear reference immediately
            shared_pw = None
        else:
            print()
            for name, ip, user, port in servers:
                passwords[name] = getpass(f"{Colors.BOLD}SSH password for {user}@{ip}:{Colors.END} ")

        # Setup SSH keys
        key_path = self.setup_ssh_keys()
        if not key_path:
            print(f"\n{Colors.RED}Failed to setup SSH keys. Exiting.{Colors.END}")
            # Securely clear passwords from memory
            for key in passwords:
                passwords[key] = None
            passwords.clear()
            sys.exit(1)

        # Distribute keys to all servers
        print(f"\n{Colors.CYAN}Distributing SSH keys to servers...{Colors.END}")
        success = True
        for name, ip, user, port in servers:
            if not self.distribute_ssh_key(ip, user, port, passwords[name], key_path):
                print(f"{Colors.RED}✗ Failed to setup SSH key for {name}{Colors.END}")
                success = False

        if not success:
            for key in passwords:
                passwords[key] = None
            passwords.clear()
            del passwords
            print(f"\n{Colors.RED}Failed to distribute SSH keys to all servers.{Colors.END}")
            sys.exit(1)

        # Store key path NOW so remote_exec can use it for cross-node setup
        self.config["ssh_key_path"] = key_path

        # Setup cross-node SSH in a STAR topology: node 1 (hub) ↔ every other
        # node. Node 1 runs the sync service and pushes config to the rest, so
        # it needs bidirectional passwordless SSH with each peer.
        if len(nodes) >= 2:
            hub = nodes[0]
            print(f"\n{Colors.CYAN}Setting up cross-node SSH (star topology, hub = {hub['name']})...{Colors.END}")
            for peer in nodes[1:]:
                cross_ok = self._setup_cross_node_ssh(
                    hub["ip"],
                    hub["ssh_user"],
                    hub["ssh_port"],
                    peer["ip"],
                    peer["ssh_user"],
                    peer["ssh_port"],
                )
                if not cross_ok:
                    print(
                        f"{Colors.YELLOW}⚠ Cross-node SSH setup failed for "
                        f"{hub['ip']} ↔ {peer['ip']} — config sync may not work automatically{Colors.END}"
                    )
                    print(
                        f"{Colors.YELLOW}  You can fix this manually: "
                        f"ssh-copy-id {peer['ssh_user']}@{peer['ip']} (from {hub['ip']}){Colors.END}"
                    )

        # Securely clear passwords from memory immediately after use
        for key in passwords:
            passwords[key] = None
        passwords.clear()
        del passwords

        print(f"\n{Colors.GREEN}{Colors.BOLD}✓ SSH keys successfully distributed to all servers!{Colors.END}")
        print(f"{Colors.GREEN}  Passwordless access is now configured.{Colors.END}")

        # Clear passwords - not needed anymore (defense in depth)
        self.config["primary_ssh_pass"] = None
        self.config["secondary_ssh_pass"] = None
        self.config["monitor_ssh_pass"] = None

        # Generate secure keepalived password
        # keepalived PASS auth truncates to 8 characters — generate exactly 8
        self.config["keepalived_password"] = self.generate_secure_password(length=8)

    def collect_pihole_passwords(self):
        """Collect Pi-hole web interface passwords (for monitoring)."""
        print(f"\n{Colors.CYAN}{Colors.BOLD}=== Pi-hole Web Interface Passwords ==={Colors.END}")
        print(
            f"\n{Colors.YELLOW}These passwords are used by the monitor to access Pi-hole API for statistics.{Colors.END}"
        )
        print(f"{Colors.YELLOW}This is the same password you use to login to the Pi-hole web interface.{Colors.END}")
        print(f"\n{Colors.CYAN}How to find your Pi-hole password:{Colors.END}")
        print(f"  1. If you know it: Use your existing Pi-hole admin password")
        print(f"  2. If you forgot it: SSH to Pi-hole and run: {Colors.BOLD}pihole setpassword{Colors.END}")
        print(f"  3. First time setup: The password was shown during Pi-hole installation")
        print(
            f"\n{Colors.GREEN}Tip: You can test if password works by logging into http://<pihole-ip>/admin{Colors.END}\n"
        )

        nodes = self.config.get("nodes", [])
        for node in nodes:
            pw = getpass(f"{Colors.BOLD}{node['name']} ({node['ip']}) web password:{Colors.END} ")
            node["password"] = pw
        # Backward-compat aliases (node 1 = primary, node 2 = secondary)
        if nodes:
            self.config["primary_password"] = nodes[0]["password"]
        if len(nodes) > 1:
            self.config["secondary_password"] = nodes[1]["password"]

    def verify_configuration(self):
        """Verify the collected configuration."""
        print("\n=== Configuration Verification ===")

        print("\nTesting connectivity...")
        unreachable = []
        targets = [(node["name"], node["ip"]) for node in self._config_nodes()]
        targets.append(("Gateway", self.config["gateway"]))
        for name, ip in targets:
            if not self.check_host_reachable(ip):
                unreachable.append(f"{name} ({ip})")

        if unreachable:
            print("\nWarning: The following hosts are not reachable:")
            for host in unreachable:
                print(f"  - {host}")
            proceed = input("\nDo you want to proceed anyway? (y/N): ").lower() == "y"
            if not proceed:
                sys.exit(1)

    def _check_pihole_api(self, ip, password):
        """Return (ok: bool, message: str) for Pi-hole v6 API authentication."""
        if not self.validate_pihole_api_host(ip):
            return False, "invalid IP address"

        url = f"http://{ip}/api/auth"
        payload = json.dumps({"password": password}).encode()
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            # The URL uses a validated IP address and a fixed HTTP path.
            with urllib.request.urlopen(req, timeout=8) as resp:  # nosec B310
                body = json.loads(resp.read().decode())
            if body.get("session", {}).get("valid"):
                return True, "OK"
            return False, "wrong password (API returned invalid session)"
        except urllib.error.HTTPError as e:
            return False, f"HTTP {e.code}"
        except urllib.error.URLError as e:
            return False, f"unreachable ({e.reason})"
        except Exception as e:
            return False, str(e)

    def preflight_checks(self):
        """Validate all credentials and SSH access before touching any server.

        Checks (in order):
          1. SSH connectivity + command execution on every target host
          2. Pi-hole web API password for primary and secondary

        Calls sys.exit(1) with a clear summary if anything fails so the user
        can fix credentials before any files are modified on the servers.
        """
        print(f"\n{Colors.CYAN}{Colors.BOLD}═══ Pre-flight Credential Check ═══{Colors.END}")
        failures = []

        # --- SSH checks ---
        ssh_targets = []
        if self.config.get("separate_monitor"):
            ssh_targets.append(
                (
                    "Monitor",
                    self.config["monitor_ip"],
                    self.config["monitor_ssh_user"],
                    self.config["monitor_ssh_port"],
                )
            )
        for node in self._config_nodes():
            ssh_targets.append((node["name"], node["ip"], node["ssh_user"], node["ssh_port"]))

        for name, host, user, port in ssh_targets:
            label = f"SSH {user}@{host}"
            print(f"  Checking {label} … ", end="", flush=True)
            try:
                self.remote_exec(host, user, port, "echo ok")
                print(f"{Colors.GREEN}✓{Colors.END}")
            except subprocess.CalledProcessError:
                print(f"{Colors.RED}✗  authentication failed{Colors.END}")
                failures.append(f"{name}: SSH login failed for {user}@{host}:{port}")
            except FileNotFoundError:
                print(f"{Colors.RED}✗  ssh not found{Colors.END}")
                failures.append(f"{name}: 'ssh' command not found on this machine")
            except Exception as e:
                print(f"{Colors.RED}✗  {e}{Colors.END}")
                failures.append(f"{name}: SSH error — {e}")

        # --- Pi-hole API checks (only when passwords have been collected) ---
        for node in self._config_nodes():
            ip = node["ip"]
            password = node.get("password", "")
            name = f"{node['name']} API"
            print(f"  Checking {name} ({ip}) … ", end="", flush=True)
            ok, msg = self._check_pihole_api(ip, password)
            if ok:
                print(f"{Colors.GREEN}✓{Colors.END}")
            else:
                print(f"{Colors.RED}✗  {msg}{Colors.END}")
                failures.append(f"{name}: {msg}")

        if failures:
            print(
                f"\n{Colors.RED}{Colors.BOLD}Pre-flight check failed — no files have been changed on any server.{Colors.END}"
            )
            print(f"{Colors.RED}Fix the following issues and re-run setup:{Colors.END}")
            for f in failures:
                print(f"  {Colors.RED}✗{Colors.END}  {f}")
            sys.exit(1)

        print(f"\n{Colors.GREEN}✓ All credentials verified — starting deployment.{Colors.END}\n")

    def _build_keepalived_conf(self, node):
        """Build a keepalived.conf for a single node (N-node aware).

        Args:
            node: dict with keys index, priority, state.

        The first node (index 1) is MASTER with the highest priority; every
        other node is BACKUP with a priority that decreases by 10 per node.
        """
        return f"""# Keepalived configuration for {node['name']}
# Generated by setup script - DO NOT EDIT MANUALLY

global_defs {{
    router_id PIHOLE{node['index']}
    vrrp_version 2
    vrrp_garp_master_delay 1
    enable_script_security
    script_user root
}}

vrrp_script chk_pihole_service {{
    script "/usr/local/bin/check_pihole_service.sh"
    interval 5
    fall 5
    rise 3
}}

vrrp_script chk_dhcp_service {{
    script "/usr/local/bin/check_dhcp_service.sh"
    interval 5
    fall 2
    rise 1
}}

vrrp_instance VI_1 {{
    state {node['state']}
    interface {self.config['interface']}
    virtual_router_id {self.vrrp_router_id()}
    priority {node['priority']}
    advert_int 1

    authentication {{
        auth_type PASS
        auth_pass {self.config['keepalived_password']}
    }}

    virtual_ipaddress {{
        {self.config['vip']}/{self.config['netmask']}
    }}

    track_script {{
        chk_pihole_service weight -60
        chk_dhcp_service weight -40
    }}

    notify_master "/usr/local/bin/keepalived_notify.sh MASTER"
    notify_backup "/usr/local/bin/keepalived_notify.sh BACKUP"
    notify_fault "/usr/local/bin/keepalived_notify.sh FAULT"
}}"""

    def _build_node_env(self, node):
        """Build the keepalived environment file for a single node."""
        return f"""# {node['name']} Keepalived Environment
# Generated by setup script

INTERFACE={self.config['interface']}
VIP_ADDRESS={self.config['vip']}
VIP_NETMASK={self.config['netmask']}
NETWORK_GATEWAY={self.config['gateway']}
VRRP_AUTH_PASS={self.config['keepalived_password']}
NODE_PRIORITY={node['priority']}
NODE_STATE={node['state']}
PRIMARY_IP={self.config['primary_ip']}
SECONDARY_IP={self.config['secondary_ip']}
DHCP_ENABLED={'true' if self.config.get('dhcp_enabled', False) else 'false'}
"""

    def _ssh_capture(self, host, user, port, command, timeout=20):
        """Run a read-only command over the installer SSH key and return stdout.

        Returns None when no key is configured, the host is unreachable or
        the command fails. Output is returned to the caller only and never
        printed, so it may safely carry secrets.
        """
        key_path = self.config.get("ssh_key_path")
        if not key_path or not host:
            return None
        try:
            result = subprocess.run(
                [
                    "ssh",
                    "-i",
                    key_path,
                    "-p",
                    str(port),
                    "-o",
                    "BatchMode=yes",
                    *self._ssh_opts(host, port),
                    "-o",
                    "ConnectTimeout=10",
                    f"{user}@{host}",
                    command,
                ],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return result.stdout if result.returncode == 0 else None

    @staticmethod
    def _parse_sync_conf(content):
        """Parse SYNC_* settings from an existing sync.conf (KEY=value lines)."""
        values = {}
        for line in (content or "").splitlines():
            line = line.strip()
            if not line.startswith("SYNC_") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            value = value.strip().strip("'\"")
            # Only plain tokens: these values end up in a file that is sourced
            if re.fullmatch(r"[A-Za-z0-9_.]{1,64}", key) and re.fullmatch(r"[A-Za-z0-9_.]{0,64}", value):
                values[key] = value
        return values

    _API_KEY_PATTERN = re.compile(r"^[A-Za-z0-9_\-]{20,128}$")

    _PASSWORD_HASH_PATTERN = re.compile(r"^scrypt:\d{1,8}:\d{1,3}:\d{1,3}:[A-Za-z0-9_-]{8,64}:[A-Za-z0-9_-]{16,128}$")

    def _read_existing_monitor_value(self, key, pattern):
        """Return KEY from an existing /opt/pihole-monitor/.env, or None.

        The value is never printed or logged, and is only returned when it
        matches `pattern`, so a malformed or tampered value is ignored.
        """
        env_path = "/opt/pihole-monitor/.env"
        content = ""
        if self.config.get("separate_monitor") and self.config.get("monitor_ip"):
            user = self.config.get("monitor_ssh_user", "root")
            content = self._ssh_capture(
                self.config["monitor_ip"],
                user,
                self.config.get("monitor_ssh_port", "22"),
                f"{self._s(user)}grep -m1 -- '^{key}=' {env_path}",
            )
        else:
            try:
                if os.path.exists(env_path):
                    with open(env_path, "r") as f:
                        content = f.read()
            except OSError:
                return None
        if not content:
            return None

        for line in content.splitlines():
            if line.startswith(f"{key}="):
                value = line.split("=", 1)[1].strip().strip("'\"")
                if pattern.match(value):
                    return value
        return None

    def _read_existing_api_key(self):
        """Return API_KEY from an existing monitor install, or None."""
        return self._read_existing_monitor_value("API_KEY", self._API_KEY_PATTERN)

    @staticmethod
    def hash_dashboard_password(password):
        """scrypt hash in the format dashboard/monitor.py verifies.

        Kept in sync with monitor.hash_dashboard_password (the installer cannot
        import monitor.py: it needs the monitor's Python dependencies).
        """
        import base64
        import hashlib

        def b64(data):
            return base64.urlsafe_b64encode(data).decode().rstrip("=")

        n, r, p = 2**14, 8, 1
        salt = secrets.token_bytes(16)
        digest = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32)
        return f"scrypt:{n}:{r}:{p}:{b64(salt)}:{b64(digest)}"

    def collect_dashboard_password(self):
        """Ask for the dashboard login password (or keep the existing one)."""
        print(f"\n{Colors.CYAN}{Colors.BOLD}═══ Dashboard Login ═══{Colors.END}")
        existing = self._read_existing_monitor_value("DASHBOARD_PASSWORD_HASH", self._PASSWORD_HASH_PATTERN)
        if existing:
            keep = input("Keep the current dashboard password? (Y/n): ").strip().lower()
            if keep != "n":
                self.config["dashboard_password_hash"] = existing
                print(f"{Colors.GREEN}✓ Keeping the current dashboard password{Colors.END}")
                return
        print("The dashboard asks for this password. Use at least 8 characters.")
        while True:
            password = getpass(f"{Colors.BOLD}Dashboard password:{Colors.END} ")
            if len(password) < 8:
                print(f"{Colors.RED}Too short: use at least 8 characters.{Colors.END}")
                continue
            if getpass(f"{Colors.BOLD}Repeat password:{Colors.END} ") != password:
                print(f"{Colors.RED}Passwords do not match, try again.{Colors.END}")
                continue
            break
        self.config["dashboard_password_hash"] = self.hash_dashboard_password(password)
        password = None
        print(f"{Colors.GREEN}✓ Dashboard password set{Colors.END}")

    def generate_configs(self):
        """Generate configuration files."""
        print("\n=== Generating Configuration Files ===")

        nodes = self.config.get("nodes", [])

        # Create monitor configuration
        # Generate secure API key for monitor dashboard (or reuse existing)
        api_key = self.config.get("api_key")
        if not api_key:
            # Check if monitor.env already exists from previous deployment
            if os.path.exists("generated_configs/monitor.env"):
                try:
                    with open("generated_configs/monitor.env", "r") as f:
                        for line in f:
                            if line.startswith("API_KEY="):
                                api_key = line.split("=", 1)[1].strip()
                                break
                except:
                    pass

            # Reuse the key of an existing monitor installation so open
            # dashboard tabs and API clients keep working after a reinstall
            if not api_key:
                api_key = self._read_existing_api_key()
                if api_key:
                    print("✓ Reusing the existing dashboard API key")

            # Generate new key if still not found
            if not api_key:
                api_key = secrets.token_urlsafe(32)

            self.config["api_key"] = api_key  # Store for later use

        # Build per-node monitor.env blocks (new PIHOLE_N_* format)
        node_blocks = []
        for node in nodes:
            i = node["index"]
            node_blocks.append(
                f"# {node['name']}\n"
                f"PIHOLE_{i}_IP={node['ip']}\n"
                f"PIHOLE_{i}_NAME=\"{node['name']}\"\n"
                f"PIHOLE_{i}_PASSWORD={node.get('password', '')}\n"
                f"PIHOLE_{i}_SSH_USER={node.get('ssh_user', 'root')}\n"
                f"PIHOLE_{i}_SSH_PORT={node.get('ssh_port', '22')}\n"
            )
        nodes_section = "\n".join(node_blocks)

        # Legacy primary/secondary block (backward compatibility for node 1 & 2)
        legacy_block = f"""# Legacy aliases (node 1 = primary, node 2 = secondary)
PRIMARY_IP={self.config['primary_ip']}
PRIMARY_NAME="{nodes[0]['name']}"
PRIMARY_PASSWORD={self.config.get('primary_password', '')}
SECONDARY_IP={self.config['secondary_ip']}
SECONDARY_NAME="{nodes[1]['name']}"
SECONDARY_PASSWORD={self.config.get('secondary_password', '')}
PRIMARY_SSH_USER={self.config.get('primary_ssh_user', 'root')}
PRIMARY_SSH_PORT={self.config.get('primary_ssh_port', '22')}
SECONDARY_SSH_USER={self.config.get('secondary_ssh_user', 'root')}
SECONDARY_SSH_PORT={self.config.get('secondary_ssh_port', '22')}
"""

        monitor_env = f"""# Pi-hole Sentinel Monitor Configuration
# Generated by setup script
# {len(nodes)} Pi-hole node(s) configured

# === Pi-hole Nodes (N-node format) ===
{nodes_section}
{legacy_block}
# VIP Configuration
VIP_ADDRESS={self.config['vip']}

# Monitor Settings
CHECK_INTERVAL=10
DB_PATH=/opt/pihole-monitor/monitor.db

# API Security
# API_KEY: for scripts and the pisen CLI (X-API-Key header)
API_KEY={api_key}
# Dashboard login (scrypt hash; change with: monitor.py --set-password)
DASHBOARD_PASSWORD_HASH={self.config.get('dashboard_password_hash', '')}

# DHCP handling: auto (detect DHCP on the Pi-holes) or disabled (DNS-only HA)
DHCP_MODE={'auto' if self.config.get('dhcp_enabled', False) else 'disabled'}

# SSH Access to Pi-holes (for DHCP failover auto-push)
SSH_KEY_PATH=/opt/pihole-monitor/.ssh/id_pihole_sentinel
"""

        # Save configurations: monitor.env + per-node keepalived.conf and .env.
        # Per-node files are named node{index}_keepalived.conf / node{index}.env.
        # node1/node2 are also written as primary/secondary aliases so existing
        # deployment code paths keep working.
        configs = {"monitor.env": monitor_env}
        for node in nodes:
            i = node["index"]
            configs[f"node{i}_keepalived.conf"] = self._build_keepalived_conf(node)
            configs[f"node{i}.env"] = self._build_node_env(node)
        # Backward-compat aliases
        if nodes:
            configs["primary_keepalived.conf"] = self._build_keepalived_conf(nodes[0])
            configs["primary.env"] = self._build_node_env(nodes[0])
        if len(nodes) > 1:
            configs["secondary_keepalived.conf"] = self._build_keepalived_conf(nodes[1])
            configs["secondary.env"] = self._build_node_env(nodes[1])

        os.makedirs("generated_configs", mode=0o700, exist_ok=True)
        for filename, content in configs.items():
            filepath = f"generated_configs/{filename}"
            fd = os.open(filepath, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(content)

        print("\nConfiguration files generated in 'generated_configs/' directory:")
        for filename in configs:
            print(f"  - {filename}")

    def deploy_monitor(self):
        """Deploy the monitor service."""
        try:
            print("\nSetting up monitor service...")

            # Create monitor user
            print("Creating service user...")
            useradd_result = subprocess.run(
                ["sudo", "useradd", "-r", "-s", "/bin/false", "pihole-monitor"],
                capture_output=True,
            )
            if useradd_result.returncode not in (0, 9):  # 9 = user already exists
                print(
                    f"Warning: useradd failed (rc={useradd_result.returncode}): {useradd_result.stderr.decode().strip()}"
                )

            # Create directory structure
            print("Creating directory structure...")
            subprocess.run(["sudo", "mkdir", "-p", "/opt/pihole-monitor"], check=True)

            # Setup Python virtual environment
            print("Setting up Python environment...")
            subprocess.run(
                ["sudo", "python3", "-m", "venv", "/opt/pihole-monitor/venv"],
                check=True,
            )
            subprocess.run(
                [
                    "sudo",
                    "/opt/pihole-monitor/venv/bin/pip",
                    "install",
                    "-r",
                    "requirements.txt",
                ],
                check=True,
            )

            # Copy files
            print("Copying application files...")
            subprocess.run(
                ["sudo", "cp", "dashboard/monitor.py", "/opt/pihole-monitor/"],
                check=True,
            )
            subprocess.run(
                ["sudo", "cp", "dashboard/index.html", "/opt/pihole-monitor/"],
                check=True,
            )
            subprocess.run(
                ["sudo", "cp", "dashboard/settings.html", "/opt/pihole-monitor/"],
                check=True,
            )
            subprocess.run(
                ["sudo", "cp", "dashboard/login.html", "/opt/pihole-monitor/"],
                check=True,
            )
            subprocess.run(
                ["sudo", "cp", "dashboard/chart.min.js", "/opt/pihole-monitor/"],
                check=True,
            )
            subprocess.run(
                ["sudo", "cp", "VERSION", "/opt/pihole-monitor/VERSION"],
                check=True,
            )
            subprocess.run(
                [
                    "sudo",
                    "cp",
                    "generated_configs/monitor.env",
                    "/opt/pihole-monitor/.env",
                ],
                check=True,
            )
            subprocess.run(
                [
                    "sudo",
                    "cp",
                    "systemd/pihole-monitor.service",
                    "/etc/systemd/system/",
                ],
                check=True,
            )

            # Set correct ownership and permissions
            print("Setting permissions...")

            # Main directory: 755 pihole-monitor:pihole-monitor
            subprocess.run(
                [
                    "sudo",
                    "chown",
                    "pihole-monitor:pihole-monitor",
                    "/opt/pihole-monitor",
                ],
                check=True,
            )
            subprocess.run(["sudo", "chmod", "755", "/opt/pihole-monitor"], check=True)

            # Application files: 644 pihole-monitor:pihole-monitor
            for file in ["monitor.py", "index.html", "settings.html", "login.html", "chart.min.js"]:
                subprocess.run(
                    [
                        "sudo",
                        "chown",
                        "pihole-monitor:pihole-monitor",
                        f"/opt/pihole-monitor/{file}",
                    ],
                    check=True,
                )
                subprocess.run(["sudo", "chmod", "644", f"/opt/pihole-monitor/{file}"], check=True)

            # Environment file: 600 pihole-monitor:pihole-monitor (contains secrets)
            subprocess.run(
                [
                    "sudo",
                    "chown",
                    "pihole-monitor:pihole-monitor",
                    "/opt/pihole-monitor/.env",
                ],
                check=True,
            )
            subprocess.run(["sudo", "chmod", "600", "/opt/pihole-monitor/.env"], check=True)

            # Virtual environment: 755 pihole-monitor:pihole-monitor
            subprocess.run(
                [
                    "sudo",
                    "chown",
                    "-R",
                    "pihole-monitor:pihole-monitor",
                    "/opt/pihole-monitor/venv",
                ],
                check=True,
            )
            subprocess.run(["sudo", "chmod", "-R", "755", "/opt/pihole-monitor/venv"], check=True)

            # Deploy the monitor's own restricted SSH key for the DHCP push.
            # Never the installer key: that one has full root on every node.
            ssh_key_src = self.ensure_monitor_key()
            if ssh_key_src:
                print("Setting up SSH key for monitor service...")
                subprocess.run(["sudo", "mkdir", "-p", "/opt/pihole-monitor/.ssh"], check=True)
                subprocess.run(
                    [
                        "sudo",
                        "cp",
                        ssh_key_src,
                        "/opt/pihole-monitor/.ssh/id_pihole_sentinel",
                    ],
                    check=True,
                )
                subprocess.run(
                    [
                        "sudo",
                        "chown",
                        "-R",
                        "pihole-monitor:pihole-monitor",
                        "/opt/pihole-monitor/.ssh",
                    ],
                    check=True,
                )
                subprocess.run(["sudo", "chmod", "700", "/opt/pihole-monitor/.ssh"], check=True)
                subprocess.run(
                    [
                        "sudo",
                        "chmod",
                        "600",
                        "/opt/pihole-monitor/.ssh/id_pihole_sentinel",
                    ],
                    check=True,
                )
                # Verified node host keys: the monitor checks them strictly.
                # Root-owned, so the service cannot add keys itself.
                with tempfile.NamedTemporaryFile("w", delete=False) as tmp:
                    tmp.write("\n".join(self.node_known_hosts_lines()) + "\n")
                    tmp_known_hosts = tmp.name
                try:
                    subprocess.run(
                        [
                            "sudo",
                            "install",
                            "-o",
                            "root",
                            "-g",
                            "root",
                            "-m",
                            "644",
                            tmp_known_hosts,
                            MONITOR_KNOWN_HOSTS,
                        ],
                        check=True,
                    )
                finally:
                    os.unlink(tmp_known_hosts)

            # Write initial DHCP state to system settings (merge, never overwrite)
            if not self.config.get("dhcp_enabled", True):
                settings_path = "/opt/pihole-monitor/notify_settings.json"
                # Load existing settings to preserve notification config
                existing = {}
                try:
                    result = subprocess.run(["sudo", "cat", settings_path], capture_output=True, text=True)
                    if result.returncode == 0 and result.stdout.strip():
                        existing = json.loads(result.stdout)
                except (json.JSONDecodeError, Exception):
                    pass
                if not isinstance(existing, dict):
                    existing = {}
                system = existing.get("system")
                if not isinstance(system, dict):
                    system = {}
                    existing["system"] = system
                system["dhcp_failover"] = False
                settings_data = json.dumps(existing, indent=2)
                subprocess.run(
                    ["sudo", "tee", settings_path],
                    input=settings_data.encode(),
                    stdout=subprocess.DEVNULL,
                    check=True,
                )
                subprocess.run(
                    ["sudo", "chown", "pihole-monitor:pihole-monitor", settings_path],
                    check=True,
                )
                subprocess.run(["sudo", "chmod", "600", settings_path], check=True)

            # Remove the notify.conf secrets copy older monitors wrote
            subprocess.run(["sudo", "rm", "-f", "/etc/pihole-sentinel/notify.conf"], check=True)

            # Service file: 644 root:root
            subprocess.run(
                [
                    "sudo",
                    "chown",
                    "root:root",
                    "/etc/systemd/system/pihole-monitor.service",
                ],
                check=True,
            )
            subprocess.run(
                ["sudo", "chmod", "644", "/etc/systemd/system/pihole-monitor.service"],
                check=True,
            )

            # One-click updater (root service + path unit + signing key)
            print("Installing the one-click updater...")
            with tempfile.TemporaryDirectory(prefix="pihole-sentinel-") as updater_dir:
                for local, staged in self.monitor_updater_files(updater_dir):
                    shutil.copyfile(local, staged)
                for cmd in self.monitor_updater_commands(updater_dir, "sudo ") + self.monitor_updater_enable_commands(
                    "sudo "
                ):
                    subprocess.run(cmd, shell=True, check=True)  # nosec B602 - fixed commands

            # Enable and start service
            print("Starting service...")
            subprocess.run(["sudo", "systemctl", "daemon-reload"], check=True)
            subprocess.run(["sudo", "systemctl", "enable", "pihole-monitor"], check=True)
            subprocess.run(["sudo", "systemctl", "start", "pihole-monitor"], check=True)

            print("Monitor service deployed successfully!")
            return True
        except subprocess.CalledProcessError as e:
            print(f"Error deploying monitor: {e}")
            return False

    def deploy_monitor_remote(self):
        """Deploy monitor service to remote server via SSH."""
        if not self.config.get("monitor_ssh_user"):
            print("No remote monitor configured, deploying locally...")
            return self.deploy_monitor()

        host = self.config["monitor_ip"]
        user = self.config["monitor_ssh_user"]
        port = self.config["monitor_ssh_port"]
        password = self.config.get("monitor_ssh_pass")
        S = self._s(user)
        staging_dir = None

        try:
            print(f"\nDeploying monitor to {host} via SSH...")

            # Install system dependencies first (keepalived excluded — monitor does not participate in VRRP)
            if not self.install_remote_dependencies(host, user, port, password, role="monitor"):
                return False

            # Configure timezone and NTP
            self.configure_timezone_and_ntp(host, user, port, password)

            # Pre-deployment checks and directory setup
            print("Running pre-deployment checks...")
            print("├─ Creating required directories...")
            # Older monitors wrote a second copy of the notification secrets to
            # /etc/pihole-sentinel/notify.conf for a script nothing called.
            self.remote_exec(host, user, port, f"{S}rm -f /etc/pihole-sentinel/notify.conf", password)

            # Create remote temp directory
            print("├─ Preparing deployment staging area...")
            staging_dir = self.create_remote_staging_dir(host, user, port, password)

            # Copy necessary files
            print("Copying files...")
            files_to_copy = [
                ("dashboard/monitor.py", f"{staging_dir}/monitor.py"),
                ("dashboard/index.html", f"{staging_dir}/index.html"),
                (
                    "dashboard/settings.html",
                    f"{staging_dir}/settings.html",
                ),
                ("dashboard/login.html", f"{staging_dir}/login.html"),
                ("dashboard/chart.min.js", f"{staging_dir}/chart.min.js"),
                (
                    "generated_configs/monitor.env",
                    f"{staging_dir}/monitor.env",
                ),
                (
                    "systemd/pihole-monitor.service",
                    f"{staging_dir}/pihole-monitor.service",
                ),
                ("requirements.txt", f"{staging_dir}/requirements.txt"),
                ("VERSION", f"{staging_dir}/VERSION"),
            ]
            files_to_copy += self.monitor_updater_files(staging_dir)

            total_files = len(files_to_copy)
            for idx, (local, remote) in enumerate(files_to_copy, 1):
                progress = int((idx / total_files) * 20)
                bar = "█" * progress + "░" * (20 - progress)
                percent = int((idx / total_files) * 100)
                filename = os.path.basename(local)
                print(f"├─ [{bar}] {percent:3d}% {filename:30s}", end="\r")
                self.remote_copy(local, host, user, port, remote, password)
            print(f"├─ [████████████████████] 100% All files copied{' ' * 30}")

            # Execute installation commands
            print("Installing monitor service...")
            print("├─ Creating service user...")
            self.remote_exec(
                host,
                user,
                port,
                f"{S}useradd -r -s /bin/false pihole-monitor 2>/dev/null || true",
                password,
            )

            print("├─ Setting up directories...")
            self.remote_exec(host, user, port, f"{S}mkdir -p /opt/pihole-monitor", password)

            print(
                "├─ [░░░░░░░░░░░░░░░░░░░░] 0%   Creating virtual environment...",
                end="\r",
            )
            self.remote_exec(
                host,
                user,
                port,
                f"{S}python3 -m venv /opt/pihole-monitor/venv",
                password,
            )
            print("├─ [████░░░░░░░░░░░░░░░░] 20%  Virtual environment created      ")

            print(
                "├─ [████░░░░░░░░░░░░░░░░] 20%  Installing Python packages (this may take 1-2 minutes)...",
                end="\r",
            )
            if VERBOSE:
                self.remote_exec(
                    host,
                    user,
                    port,
                    f"cd {staging_dir} && {S}/opt/pihole-monitor/venv/bin/pip install -r requirements.txt",
                    password,
                )
                print("├─ [████████████████████] 100% Python packages installed                              ")
            else:
                self.remote_exec(
                    host,
                    user,
                    port,
                    f"cd {staging_dir} && {S}/opt/pihole-monitor/venv/bin/pip install -q -r requirements.txt >/dev/null 2>&1",
                    password,
                )
                print("├─ [████████████████████] 100% Python packages installed                              ")

            print("├─ Copying application files...")
            commands = [
                f"{S}cp {staging_dir}/monitor.py /opt/pihole-monitor/",
                f"{S}cp {staging_dir}/index.html /opt/pihole-monitor/",
                f"{S}cp {staging_dir}/settings.html /opt/pihole-monitor/",
                f"{S}cp {staging_dir}/login.html /opt/pihole-monitor/",
                f"{S}cp {staging_dir}/chart.min.js /opt/pihole-monitor/",
                f"{S}cp {staging_dir}/monitor.env /opt/pihole-monitor/.env",
                f"{S}cp {staging_dir}/pihole-monitor.service /etc/systemd/system/",
                f"{S}cp {staging_dir}/VERSION /opt/VERSION",
                # monitor.py reads VERSION from its own directory first; keep that
                # copy in sync so a stale file there cannot shadow /opt/VERSION.
                f"{S}cp {staging_dir}/VERSION /opt/pihole-monitor/VERSION",
            ]
            for cmd in commands:
                self.remote_exec(host, user, port, cmd, password)

            # Deploy the monitor's own restricted SSH key for the DHCP push.
            # Never the installer key: that one has full root on every node.
            ssh_key_src = self.ensure_monitor_key()
            if ssh_key_src:
                print("├─ Setting up SSH key for monitor service...")
                self.remote_copy(
                    ssh_key_src,
                    host,
                    user,
                    port,
                    f"{staging_dir}/id_pihole_sentinel",
                    password,
                )
                # Immediately restrict permissions on the temp copy
                self.remote_exec(
                    host,
                    user,
                    port,
                    f"{S}chmod 600 {staging_dir}/id_pihole_sentinel",
                    password,
                )
                self.remote_exec(
                    host,
                    user,
                    port,
                    f"{S}mkdir -p /opt/pihole-monitor/.ssh && "
                    f"{S}cp {staging_dir}/id_pihole_sentinel /opt/pihole-monitor/.ssh/id_pihole_sentinel && "
                    f"{S}rm -f {staging_dir}/id_pihole_sentinel",
                    password,
                )
                # Verified node host keys for the monitor's strict SSH checks
                known = " ".join(shlex.quote(line) for line in self.node_known_hosts_lines())
                self.remote_exec(
                    host,
                    user,
                    port,
                    f"{S}bash -c " + shlex.quote(f"printf '%s\\n' {known} > {MONITOR_KNOWN_HOSTS}"),
                    password,
                )

            # Write initial DHCP state to system settings (merge, never overwrite)
            if not self.config.get("dhcp_enabled", True):
                print("├─ Configuring initial DHCP state (disabled)...")
                import tempfile

                # Read existing remote settings to preserve notification config (Telegram/Discord/etc)
                existing = {}
                try:
                    result = subprocess.run(
                        [
                            "ssh",
                            "-i",
                            self.config.get("ssh_key_path", ""),
                            "-p",
                            str(port),
                            *self._ssh_opts(host, port),
                            f"{user}@{host}",
                            "cat /opt/pihole-monitor/notify_settings.json 2>/dev/null || echo '{}'",
                        ],
                        capture_output=True,
                        text=True,
                        timeout=10,
                    )
                    if result.returncode == 0 and result.stdout.strip():
                        existing = json.loads(result.stdout.strip())
                except (json.JSONDecodeError, Exception):
                    pass
                if not isinstance(existing, dict):
                    existing = {}
                system = existing.get("system")
                if not isinstance(system, dict):
                    system = {}
                    existing["system"] = system
                system["dhcp_failover"] = False
                settings_json = json.dumps(existing, indent=2)
                with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as tmp:
                    tmp.write(settings_json)
                    tmp_path = tmp.name
                try:
                    self.remote_copy(
                        tmp_path,
                        host,
                        user,
                        port,
                        f"{staging_dir}/notify_settings.json",
                        password,
                    )
                    self.remote_exec(
                        host,
                        user,
                        port,
                        f"{S}cp {staging_dir}/notify_settings.json /opt/pihole-monitor/notify_settings.json",
                        password,
                    )
                finally:
                    os.unlink(tmp_path)

            print("├─ Setting permissions...")
            perms_commands = [
                f"{S}chown -R pihole-monitor:pihole-monitor /opt/pihole-monitor",
                f"{S}chmod 755 /opt/pihole-monitor",
                f"{S}chmod 644 /opt/pihole-monitor/*.py /opt/pihole-monitor/*.html /opt/pihole-monitor/*.js",
                f"{S}chmod 600 /opt/pihole-monitor/.env",
                f"{S}chmod 755 -R /opt/pihole-monitor/venv",
                f"{S}chmod 700 /opt/pihole-monitor/.ssh",
                f"{S}chmod 600 /opt/pihole-monitor/.ssh/id_pihole_sentinel",
                # Root-owned: the service reads the verified host keys but cannot add any
                f"if [ -f {MONITOR_KNOWN_HOSTS} ]; then {S}chown root:root {MONITOR_KNOWN_HOSTS} && "
                f"{S}chmod 644 {MONITOR_KNOWN_HOSTS}; fi",
                f"{S}chown root:root /etc/systemd/system/pihole-monitor.service",
                f"{S}chmod 644 /etc/systemd/system/pihole-monitor.service",
                # The monitor no longer writes here. Keep the directory root-owned:
                # on a shared host it holds sync.conf, which root's sync job reads.
                f"if [ -d /etc/pihole-sentinel ]; then {S}chown root:root /etc/pihole-sentinel; fi",
                f"{S}chmod 644 /opt/VERSION",
                f"{S}chmod 644 /opt/pihole-monitor/VERSION",
            ]
            for cmd in perms_commands:
                self.remote_exec(host, user, port, cmd, password)

            print("├─ Installing the one-click updater...")
            for cmd in self.monitor_updater_commands(staging_dir, S):
                self.remote_exec(host, user, port, cmd, password)
            for cmd in self.monitor_updater_enable_commands(S):
                self.remote_exec(host, user, port, cmd, password)
            if not self.release_pubkey_available():
                print(
                    f"{Colors.YELLOW}│  ⚠ {self.RELEASE_PUBKEY_SRC} missing: one-click updates stay disabled{Colors.END}"
                )

            print("└─ Starting service...")
            self.remote_exec(host, user, port, f"{S}systemctl daemon-reload", password)
            self.remote_exec(
                host,
                user,
                port,
                f"{S}systemctl enable pihole-monitor >/dev/null 2>&1",
                password,
            )
            self.remote_exec(host, user, port, f"{S}systemctl restart pihole-monitor", password)

            print(f"✓ Monitor deployed successfully to {host}!")
            return True

        except subprocess.CalledProcessError as e:
            print(f"✗ Error deploying monitor to {host}: {e}")
            return False
        finally:
            # Always clean up staging files (which may contain an SSH key).
            if staging_dir:
                self.cleanup_remote_staging_dir(host, user, port, staging_dir, password)

    def deploy_keepalived(self, node_type="primary"):
        """Deploy keepalived configuration to a node."""
        try:
            print(f"\nDeploying {node_type} keepalived configuration...")

            # Install keepalived if not present
            if subprocess.run(["which", "keepalived"], capture_output=True).returncode != 0:
                print("Installing required packages...")
                subprocess.run(["sudo", "apt-get", "update"], check=True)
                subprocess.run(
                    ["sudo", "apt-get", "install", "-y", "keepalived", "arping"],
                    check=True,
                )

            # Create directories with correct permissions
            print("Creating directories...")
            subprocess.run(["sudo", "mkdir", "-p", "/etc/keepalived"], check=True)
            subprocess.run(["sudo", "chmod", "755", "/etc/keepalived"], check=True)
            subprocess.run(["sudo", "mkdir", "-p", "/usr/local/bin"], check=True)
            subprocess.run(["sudo", "chmod", "755", "/usr/local/bin"], check=True)

            # Copy and set permissions for configuration files
            print("Setting up configuration files...")
            config_suffix = "primary" if node_type == "primary" else "secondary"

            # keepalived.conf: 644 root:root
            subprocess.run(
                [
                    "sudo",
                    "cp",
                    f"generated_configs/{config_suffix}_keepalived.conf",
                    "/etc/keepalived/keepalived.conf",
                ],
                check=True,
            )
            subprocess.run(
                ["sudo", "chown", "root:root", "/etc/keepalived/keepalived.conf"],
                check=True,
            )
            subprocess.run(["sudo", "chmod", "644", "/etc/keepalived/keepalived.conf"], check=True)

            # .env file: 600 root:root (contains secrets)
            subprocess.run(
                [
                    "sudo",
                    "cp",
                    f"generated_configs/{config_suffix}.env",
                    "/etc/keepalived/.env",
                ],
                check=True,
            )
            subprocess.run(["sudo", "chown", "root:root", "/etc/keepalived/.env"], check=True)
            subprocess.run(["sudo", "chmod", "600", "/etc/keepalived/.env"], check=True)

            # Copy and set permissions for scripts
            print("Setting up monitoring scripts...")
            with tempfile.TemporaryDirectory(prefix="pihole-sentinel-") as staging_dir:
                for script in [
                    "check_pihole_service.sh",
                    "check_dhcp_service.sh",
                    "dhcp_control.sh",
                    "keepalived_notify.sh",
                ]:
                    # Scripts: 755 root:root (executable by root only)
                    staged_script = os.path.join(staging_dir, script)
                    subprocess.run(
                        ["cp", f"keepalived/scripts/{script}", staged_script],
                        check=True,
                    )
                    # Convert CRLF to LF (fix Windows line endings)
                    subprocess.run(["sed", "-i", "s/\r$//", staged_script], check=True)
                    subprocess.run(
                        ["sudo", "mv", staged_script, f"/usr/local/bin/{script}"],
                        check=True,
                    )
                    subprocess.run(
                        ["sudo", "chown", "root:root", f"/usr/local/bin/{script}"],
                        check=True,
                    )
                    subprocess.run(["sudo", "chmod", "755", f"/usr/local/bin/{script}"], check=True)

            # Enable and start keepalived
            print("Starting keepalived service...")
            subprocess.run(["sudo", "systemctl", "enable", "keepalived"], check=True)
            subprocess.run(["sudo", "systemctl", "restart", "keepalived"], check=True)

            print(f"Keepalived {node_type} configuration deployed successfully!")
            return True
        except subprocess.CalledProcessError as e:
            print(f"Error deploying keepalived: {e}")
            return False

    def deploy_keepalived_remote(self, node):
        """Deploy keepalived configuration to a remote Pi-hole node via SSH.

        Args:
            node: node dict from self.config['nodes'] (keys: index, ip,
                  ssh_user, ssh_port, name) — or a legacy node_type string
                  ("primary"/"secondary") for backward compatibility.
        """
        # Backward compatibility: accept "primary"/"secondary" strings
        if isinstance(node, str):
            node_type = node
            idx = 1 if node_type == "primary" else 2
            node = {
                "index": idx,
                "ip": self.config[f"{node_type}_ip"],
                "ssh_user": self.config[f"{node_type}_ssh_user"],
                "ssh_port": self.config[f"{node_type}_ssh_port"],
                "name": f"{node_type.capitalize()} Pi-hole",
            }

        host = node["ip"]
        user = node["ssh_user"]
        port = node["ssh_port"]
        password = node.get("ssh_pass") or self.config.get("ssh_pass")
        node_type = node["name"]
        config_basename = f"node{node['index']}"
        S = self._s(user)
        staging_dir = None

        try:
            print(f"\nDeploying {node_type} keepalived to {host} via SSH...")

            # Install system dependencies first (keepalived included — Pi-hole nodes run VRRP)
            if not self.install_remote_dependencies(host, user, port, password, role="pihole"):
                return False

            # Configure timezone and NTP
            self.configure_timezone_and_ntp(host, user, port, password)

            # Pre-deployment checks and directory setup
            print("Running pre-deployment checks...")
            # Create remote temp directory
            print("├─ Preparing deployment staging area...")
            staging_dir = self.create_remote_staging_dir(host, user, port, password)

            # Copy necessary files
            print("Copying files...")
            files_to_copy = [
                (
                    f"generated_configs/{config_basename}_keepalived.conf",
                    f"{staging_dir}/keepalived.conf",
                ),
                (
                    f"generated_configs/{config_basename}.env",
                    f"{staging_dir}/.env",
                ),
                (
                    "keepalived/scripts/check_pihole_service.sh",
                    f"{staging_dir}/check_pihole_service.sh",
                ),
                (
                    "keepalived/scripts/check_dhcp_service.sh",
                    f"{staging_dir}/check_dhcp_service.sh",
                ),
                (
                    "keepalived/scripts/dhcp_control.sh",
                    f"{staging_dir}/dhcp_control.sh",
                ),
                (
                    "keepalived/scripts/keepalived_notify.sh",
                    f"{staging_dir}/keepalived_notify.sh",
                ),
                (
                    "keepalived/scripts/sentinel-monitor-cmd.sh",
                    f"{staging_dir}/sentinel-monitor-cmd",
                ),
                (
                    "keepalived/scripts/sentinel-update.sh",
                    f"{staging_dir}/sentinel-update",
                ),
                ("bin/pisen", f"{staging_dir}/pisen"),
                ("VERSION", f"{staging_dir}/node-version"),
            ]
            if self.release_pubkey_available():
                files_to_copy.append((self.RELEASE_PUBKEY_SRC, f"{staging_dir}/release-signing.pub"))

            total_files = len(files_to_copy)
            for idx, (local, remote) in enumerate(files_to_copy, 1):
                progress = int((idx / total_files) * 20)
                bar = "█" * progress + "░" * (20 - progress)
                percent = int((idx / total_files) * 100)
                filename = os.path.basename(local)
                print(f"├─ [{bar}] {percent:3d}% {filename:30s}", end="\r")
                self.remote_copy(local, host, user, port, remote, password)
            print(f"├─ [████████████████████] 100% All files copied{' ' * 30}")

            # Execute installation commands
            print("Installing keepalived...")
            commands = [
                f"command -v keepalived >/dev/null 2>&1 || ({S}env DEBIAN_FRONTEND=noninteractive apt-get update -qq && {S}env DEBIAN_FRONTEND=noninteractive apt-get install -y keepalived arping)",
                f"{S}mkdir -p /etc/keepalived",
                f"{S}chmod 755 /etc/keepalived",
                f"{S}mkdir -p /usr/local/bin",
                f"{S}chmod 755 /usr/local/bin",
                f"{S}cp {staging_dir}/keepalived.conf /etc/keepalived/keepalived.conf",
                f"{S}chown root:root /etc/keepalived/keepalived.conf",
                f"{S}chmod 644 /etc/keepalived/keepalived.conf",
                # Auto-detect actual network interface on this host and patch keepalived.conf.
                # The config was generated on the installer machine (which may use eno1/wlan0/etc.)
                # but this Pi-hole may use a completely different interface name (eth0, enp3s0, …).
                # We use the interface of the default IPv4 route — that is always the correct one
                # for VRRP to run on.
                "REMOTE_IFACE=$(ip route get 8.8.8.8 2>/dev/null "
                "| awk '{for(i=1;i<=NF;i++) if($i==\"dev\") print $(i+1)}' "
                "| head -1 | tr -d '[:space:]') && "
                '[ -n "$REMOTE_IFACE" ] && '
                f'{S}sed -i "s/^    interface .*/    interface $REMOTE_IFACE/" /etc/keepalived/keepalived.conf && '
                'echo "Auto-configured VRRP interface: $REMOTE_IFACE" || '
                "echo 'Warning: could not auto-detect interface, keeping installer value'",
                f"{S}cp {staging_dir}/.env /etc/keepalived/.env",
                f"{S}chown root:root /etc/keepalived/.env",
                f"{S}chmod 600 /etc/keepalived/.env",
                # Copy and fix line endings for scripts
                "for script in check_pihole_service.sh check_dhcp_service.sh dhcp_control.sh keepalived_notify.sh sentinel-monitor-cmd sentinel-update; do "
                + f"sed -i 's/\\r$//' {staging_dir}/$script && "
                + f"{S}cp {staging_dir}/$script /usr/local/bin/$script && "
                + f"{S}chown root:root /usr/local/bin/$script && "
                + f"{S}chmod 755 /usr/local/bin/$script; done",
                # Install pisen CLI tool
                f"{S}cp {staging_dir}/pisen /usr/local/bin/pisen && "
                f"{S}sed -i 's/\\r$//' /usr/local/bin/pisen && "
                f"{S}chown root:root /usr/local/bin/pisen && "
                f"{S}chmod 755 /usr/local/bin/pisen",
                f"{S}systemctl enable keepalived",
            ]
            # Verified one-click updates: signing key, installed version, state dir
            commands += self.node_updater_commands(staging_dir, S)

            for cmd in commands:
                self.remote_exec(host, user, port, cmd, password)

            # Let the monitor's restricted key in (DHCP push only, from the monitor IP)
            print("├─ Authorizing the monitor's restricted SSH key...")
            self.install_monitor_key_on_node(host, user, port, password)

            # Validate config before starting — surfacing errors early
            print("├─ Validating keepalived configuration...")
            self.remote_exec(
                host,
                user,
                port,
                f"{S}keepalived --config-test 2>&1 || "
                f"(echo ''; echo '=== keepalived config test output ===' && "
                f"{S}keepalived --config-test 2>&1; "
                "echo '=== keepalived.conf content ===' && "
                "cat /etc/keepalived/keepalived.conf; exit 1)",
                password,
            )

            # Start service and show diagnostics on failure
            print("├─ Starting keepalived service...")
            self.remote_exec(
                host,
                user,
                port,
                f"{S}systemctl stop keepalived 2>/dev/null || true && "
                f"{S}systemctl restart keepalived 2>&1 || ("
                "echo '' && "
                "echo '=== keepalived failed to start — diagnostic output ===' && "
                f"{S}systemctl status keepalived --no-pager -l 2>&1 || true && "
                "echo '' && "
                "echo '=== last 40 journal lines ===' && "
                f"{S}journalctl -xeu keepalived --no-pager -n 40 2>&1 || true && "
                "echo '' && "
                "echo '=== keepalived.conf ===' && "
                "cat /etc/keepalived/keepalived.conf && "
                "exit 1)",
                password,
            )

            print(f"✓ Keepalived {node_type} deployed successfully to {host}!")
            return True

        except subprocess.CalledProcessError as e:
            print(f"\n{Colors.RED}✗ Error deploying keepalived to {host}: {e}{Colors.END}")
            print(f"\n{Colors.YELLOW}Config files are deployed to {host} but the service failed to start.{Colors.END}")
            print(f"{Colors.YELLOW}Diagnose manually:{Colors.END}")
            print(f"  ssh root@{host} 'systemctl status keepalived --no-pager -l'")
            print(f"  ssh root@{host} 'journalctl -xeu keepalived --no-pager -n 50'")
            print(f"  ssh root@{host} 'keepalived --config-test'")
            return False
        finally:
            if staging_dir:
                self.cleanup_remote_staging_dir(host, user, port, staging_dir, password)

    def deploy_sync_remote(self, sync_interval=10, sync_options=None):
        """Deploy the sync script and systemd timer to the primary Pi-hole.

        Args:
            sync_interval: Sync interval in minutes (default: 10)
            sync_options: Dict of sync toggles (SYNC_GRAVITY, SYNC_CUSTOM_DNS, etc.)
        """
        host = self.config["primary_ip"]
        user = self.config.get("primary_ssh_user", "root")
        port = self.config.get("primary_ssh_port", "22")
        password = self.config.get("primary_ssh_pass")
        staging_dir = None

        if sync_options is None:
            sync_options = {}

        try:
            print(f"\nDeploying sync service to primary Pi-hole ({host})...")

            # Keep the user's existing sync choices on a reinstall
            existing_sync = self._parse_sync_conf(
                self._ssh_capture(host, user, port, f"{self._s(user)}cat /etc/pihole-sentinel/sync.conf")
            )
            if existing_sync:
                print("├─ Keeping settings from the existing sync.conf")

            # DNS-only mode: nothing DHCP-related may be synced, whatever the old file said
            dns_only = not self.config.get("dhcp_enabled", False)
            forced = {"SYNC_DHCP_LEASES": "false", "SYNC_CONFIG_DHCP": "false"} if dns_only else {}

            def opt(option_key, conf_key, default):
                """Explicit option > DNS-only override > existing sync.conf > default."""
                if option_key in sync_options:
                    return sync_options[option_key]
                if conf_key in forced:
                    return forced[conf_key]
                return existing_sync.get(conf_key, default)

            # Generate sync config
            nodes = self.config.get("nodes", [])
            # Star topology: node 1 (hub) syncs to every other node.
            peer_ips = " ".join(n["ip"] for n in nodes[1:]) if nodes else self.config["secondary_ip"]
            sync_conf_lines = [
                "# Pi-hole Sentinel Sync Configuration",
                "# Auto-generated by install.py",
                "",
                f"PRIMARY_IP={self.config['primary_ip']}",
                f"SECONDARY_IP={self.config['secondary_ip']}",
                f"# Star topology: hub pushes to all peers (nodes 2..N)",
                f'SYNC_PEER_IPS="{peer_ips}"',
                f"SYNC_INTERVAL_MINUTES={sync_interval}",
                f"SYNC_GRAVITY={opt('gravity', 'SYNC_GRAVITY', 'true')}",
                f"SYNC_CUSTOM_DNS={opt('custom_dns', 'SYNC_CUSTOM_DNS', 'true')}",
                f"SYNC_CNAME={opt('cname', 'SYNC_CNAME', 'true')}",
                f"SYNC_DHCP_LEASES={opt('dhcp_leases', 'SYNC_DHCP_LEASES', 'true')}",
                f"SYNC_CONFIG_DHCP={opt('config_dhcp', 'SYNC_CONFIG_DHCP', 'true')}",
                f"SYNC_CONFIG_DHCP_EXCLUDE_ACTIVE={opt('dhcp_exclude_active', 'SYNC_CONFIG_DHCP_EXCLUDE_ACTIVE', 'true')}",
                f"SYNC_CONFIG_DNS={opt('config_dns', 'SYNC_CONFIG_DNS', 'true')}",
                f"SYNC_CONFIG_DNS_EXCLUDE_UPSTREAMS={opt('dns_exclude_upstreams', 'SYNC_CONFIG_DNS_EXCLUDE_UPSTREAMS', 'true')}",
                f"SYNC_RESTART_FTL={opt('restart_ftl', 'SYNC_RESTART_FTL', 'true')}",
                f"SYNC_MAX_BACKUPS={opt('max_backups', 'SYNC_MAX_BACKUPS', '3')}",
            ]
            sync_conf = "\n".join(sync_conf_lines) + "\n"

            # Generate timer with custom interval
            timer_content = f"""[Unit]
Description=Pi-hole Configuration Sync Timer
Requires=pihole-sync.service

[Timer]
OnCalendar=*:0/{sync_interval}
OnBootSec=2min
Persistent=true

[Install]
WantedBy=timers.target
"""

            # Write temp files
            os.makedirs("generated_configs", mode=0o700, exist_ok=True)
            with open("generated_configs/sync.conf", "w") as f:
                f.write(sync_conf)
            with open("generated_configs/pihole-sync.timer", "w") as f:
                f.write(timer_content)

            # Prepare staging area
            print("├─ Preparing deployment staging area...")
            staging_dir = self.create_remote_staging_dir(host, user, port, password)

            # Copy files
            print("├─ Copying sync files...")
            files_to_copy = [
                (
                    "sync-pihole-config.sh",
                    f"{staging_dir}/sync-pihole-config.sh",
                ),
                (
                    "systemd/pihole-sync.service",
                    f"{staging_dir}/pihole-sync.service",
                ),
                (
                    "generated_configs/pihole-sync.timer",
                    f"{staging_dir}/pihole-sync.timer",
                ),
                (
                    "generated_configs/sync.conf",
                    f"{staging_dir}/sync.conf",
                ),
            ]
            for local, remote in files_to_copy:
                self.remote_copy(local, host, user, port, remote, password)

            # Install
            print("├─ Installing sync service...")
            commands = [
                # Install sync script
                f"cp {staging_dir}/sync-pihole-config.sh /usr/local/bin/sync-pihole-config.sh",
                "chown root:root /usr/local/bin/sync-pihole-config.sh",
                "chmod 755 /usr/local/bin/sync-pihole-config.sh",
                # Install sync config
                "mkdir -p /etc/pihole-sentinel",
                f"cp {staging_dir}/sync.conf /etc/pihole-sentinel/sync.conf",
                "chmod 600 /etc/pihole-sentinel/sync.conf",
                # Install systemd units
                f"cp {staging_dir}/pihole-sync.service /etc/systemd/system/pihole-sync.service",
                f"cp {staging_dir}/pihole-sync.timer /etc/systemd/system/pihole-sync.timer",
                "systemctl daemon-reload",
                "systemctl enable --now pihole-sync.timer",
            ]
            for cmd in commands:
                self.remote_exec(host, user, port, cmd, password)

            # Verify
            print("├─ Verifying sync timer...")
            self.remote_exec(host, user, port, "systemctl is-active pihole-sync.timer", password)

            print(f"✓ Sync service deployed to {host}!")
            print(f"  Interval: every {sync_interval} minutes")
            enabled = [k for k, v in sync_options.items() if v == "true" or v is True]
            if enabled:
                print(f"  Syncing: {', '.join(enabled)}")
            else:
                print("  Syncing: all (default)")
            return True

        except subprocess.CalledProcessError as e:
            print(f"\n{Colors.RED}✗ Error deploying sync to {host}: {e}{Colors.END}")
            return False
        finally:
            if staging_dir:
                self.cleanup_remote_staging_dir(host, user, port, staging_dir, password)

    def show_next_steps(self):
        """Show next steps for manual deployment."""
        print(f"""
{Colors.YELLOW}{Colors.BOLD}═══════════════════════════════════════════════════════════════════════════════{Colors.END}
{Colors.CYAN}{Colors.BOLD}                            Next Steps{Colors.END}
{Colors.YELLOW}{Colors.BOLD}═══════════════════════════════════════════════════════════════════════════════{Colors.END}

{Colors.BOLD}1. Copy configuration files to their respective locations:{Colors.END}

   {Colors.GREEN}On Primary Pi-hole:{Colors.END}
   - Copy primary_keepalived.conf to /etc/keepalived/keepalived.conf
   - Copy primary.env to /etc/keepalived/.env

   {Colors.GREEN}On Secondary Pi-hole:{Colors.END}
   - Copy secondary_keepalived.conf to /etc/keepalived/keepalived.conf
   - Copy secondary.env to /etc/keepalived/.env

   {Colors.GREEN}On Monitor Server:{Colors.END}
   - Copy monitor.env to /opt/pihole-monitor/.env

{Colors.BOLD}2. Restart services:{Colors.END}
   {Colors.CYAN}On both Pi-holes:{Colors.END} systemctl restart keepalived
   {Colors.CYAN}On monitor:{Colors.END} systemctl restart pihole-monitor

{Colors.BOLD}3. Verify the setup:{Colors.END}
   - Check keepalived status: {Colors.CYAN}systemctl status keepalived{Colors.END}
   - Monitor logs: {Colors.CYAN}tail -f /var/log/keepalived-notify.log{Colors.END}
   - Access monitor dashboard: {Colors.CYAN}http://<monitor-ip>:8080{Colors.END}

{Colors.BOLD}4. Test failover:{Colors.END}
   - Stop pihole-FTL on primary: {Colors.CYAN}systemctl stop pihole-FTL{Colors.END}
   - Watch the dashboard for failover
   - Check that DNS still works

{Colors.RED}{Colors.BOLD}⚠ SECURITY WARNING:{Colors.END}
{Colors.RED}The generated_configs directory contains SENSITIVE information:{Colors.END}
{Colors.RED}  • Pi-hole web passwords (plaintext){Colors.END}
{Colors.RED}  • Keepalived authentication passwords{Colors.END}
{Colors.RED}{Colors.BOLD}DELETE this directory immediately after deployment!{Colors.END}
{Colors.CYAN}Command: rm -rf generated_configs/{Colors.END}
""")

    def cleanup_sensitive_files(self):
        """Securely remove generated config files containing sensitive data."""
        print(f"\n{Colors.YELLOW}{Colors.BOLD}Security Cleanup{Colors.END}")

        if os.path.exists("generated_configs"):
            print(f"{Colors.CYAN}Removing generated configuration files with sensitive data...{Colors.END}")
            try:
                # Overwrite files with random data before deletion (basic secure delete)
                for root, dirs, files in os.walk("generated_configs"):
                    for file in files:
                        filepath = os.path.join(root, file)
                        size = os.path.getsize(filepath)
                        with open(filepath, "wb") as f:
                            f.write(os.urandom(size))

                # Now remove the directory
                import shutil

                shutil.rmtree("generated_configs")
                print(f"{Colors.GREEN}✓ Sensitive configuration files securely deleted{Colors.END}")
            except Exception as e:
                print(f"{Colors.RED}✗ Failed to cleanup: {e}{Colors.END}")
                print(f"{Colors.YELLOW}Please manually delete: rm -rf generated_configs/{Colors.END}")
        else:
            print(f"{Colors.GREEN}✓ No sensitive files to cleanup{Colors.END}")

    def backup_existing_configs(self, host, user, port, password=None, config_type="monitor"):
        """Backup existing configuration files on remote server.

        Returns the backup timestamp string so callers can pass it to
        rollback_deployment() if they need to undo this backup later.
        Returns None when nothing was backed up.
        """
        import datetime

        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")

        files_to_backup = []

        if config_type == "monitor":
            files_to_backup = [
                (
                    "/opt/pihole-monitor/.env",
                    f"/opt/pihole-monitor/.env.backup_{timestamp}",
                ),
                (
                    "/opt/pihole-monitor/monitor.py",
                    f"/opt/pihole-monitor/monitor.py.backup_{timestamp}",
                ),
                (
                    "/opt/pihole-monitor/index.html",
                    f"/opt/pihole-monitor/index.html.backup_{timestamp}",
                ),
                (
                    "/opt/pihole-monitor/settings.html",
                    f"/opt/pihole-monitor/settings.html.backup_{timestamp}",
                ),
            ]
        elif config_type in ["primary", "secondary"]:
            files_to_backup = [
                (
                    "/etc/keepalived/keepalived.conf",
                    f"/etc/keepalived/keepalived.conf.backup_{timestamp}",
                ),
                ("/etc/keepalived/.env", f"/etc/keepalived/.env.backup_{timestamp}"),
            ]

        backed_up = []
        for source, backup in files_to_backup:
            try:
                # Check if file exists and backup
                check_cmd = f"[ -f {source} ] && cp {source} {backup} && echo 'backed_up' || echo 'not_found'"

                if self.config.get("ssh_key_path") and not password:
                    result = subprocess.run(
                        [
                            "ssh",
                            "-i",
                            self.config["ssh_key_path"],
                            "-p",
                            port,
                            *self._ssh_opts(host, port),
                            f"{user}@{host}",
                            check_cmd,
                        ],
                        capture_output=True,
                        text=True,
                        timeout=10,
                    )
                elif password:
                    env = os.environ.copy()
                    env["SSHPASS"] = password
                    result = subprocess.run(
                        [
                            "sshpass",
                            "-e",
                            "ssh",
                            "-p",
                            port,
                            *self._ssh_opts(host, port),
                            f"{user}@{host}",
                            check_cmd,
                        ],
                        capture_output=True,
                        text=True,
                        timeout=10,
                        env=env,
                    )
                else:
                    result = subprocess.run(
                        [
                            "ssh",
                            "-p",
                            port,
                            *self._ssh_opts(host, port),
                            "-o",
                            "BatchMode=yes",
                            f"{user}@{host}",
                            check_cmd,
                        ],
                        capture_output=True,
                        text=True,
                        timeout=10,
                    )

                if "backed_up" in result.stdout:
                    backed_up.append((source, backup))
            except:
                pass

        if backed_up:
            print(f"\n{Colors.GREEN}{Colors.BOLD}📦 Existing Configuration Backup{Colors.END}")
            print(f"{Colors.CYAN}The following existing files have been backed up on {host}:{Colors.END}")
            for source, backup in backed_up:
                print(f"  {Colors.GREEN}✓{Colors.END} {source} → {backup}")
            print(f"\n{Colors.YELLOW}💡 You can restore these backups if needed.{Colors.END}")
            return timestamp

        return None

    def rollback_deployment(self, deployed_hosts):
        """Restore all servers from their backups.

        deployed_hosts is a list of dicts created during mode-2 deployment:
          [
            {"type": "monitor",   "host": ip, "user": user, "port": port,
             "backup_ts": "20260328_101648"},
            {"type": "primary",   "host": ip, "user": user, "port": port,
             "backup_ts": "20260328_101659"},
            {"type": "secondary", "host": ip, "user": user, "port": port,
             "backup_ts": "20260328_101707"},
          ]
        Servers are rolled back in reverse deployment order.
        """
        if not deployed_hosts:
            return

        print(f"\n{Colors.YELLOW}{Colors.BOLD}═══ Rolling Back Deployment ═══{Colors.END}")
        print(f"{Colors.YELLOW}Restoring previous configuration on all touched servers…{Colors.END}\n")

        restore_map = {
            "monitor": [
                ("/opt/pihole-monitor/.env", "/opt/pihole-monitor/.env"),
                ("/opt/pihole-monitor/monitor.py", "/opt/pihole-monitor/monitor.py"),
                ("/opt/pihole-monitor/index.html", "/opt/pihole-monitor/index.html"),
                (
                    "/opt/pihole-monitor/settings.html",
                    "/opt/pihole-monitor/settings.html",
                ),
            ],
            "keepalived": [
                ("/etc/keepalived/keepalived.conf", "/etc/keepalived/keepalived.conf"),
                ("/etc/keepalived/.env", "/etc/keepalived/.env"),
            ],
        }
        restart_cmd = {
            "monitor": "systemctl restart pihole-monitor 2>/dev/null || true",
            "primary": "systemctl restart keepalived    2>/dev/null || true",
            "secondary": "systemctl restart keepalived    2>/dev/null || true",
        }

        for entry in reversed(deployed_hosts):
            host = entry["host"]
            user = entry["user"]
            port = entry["port"]
            node_type = entry["type"]
            ts = entry.get("backup_ts")
            label = f"{node_type} ({host})"

            print(f"  Rolling back {label}…")

            if not ts:
                print(f"    {Colors.YELLOW}⚠ No backup timestamp — skipping file restore{Colors.END}")
            else:
                file_list = restore_map.get("monitor" if node_type == "monitor" else "keepalived", [])
                for _dest, target in file_list:
                    backup_path = f"{target}.backup_{ts}"
                    cmd = (
                        f"[ -f {backup_path} ] "
                        f"&& cp {backup_path} {target} "
                        f"&& echo 'restored' "
                        f"|| echo 'no backup'"
                    )
                    try:
                        self.remote_exec(host, user, port, cmd)
                    except Exception:
                        pass

            # Restart service so the restored config takes effect
            try:
                self.remote_exec(host, user, port, restart_cmd[node_type])
                print(f"    {Colors.GREEN}✓ Restored and restarted {node_type}{Colors.END}")
            except Exception as e:
                print(f"    {Colors.YELLOW}⚠ Restart failed: {e}{Colors.END}")

        print(f"\n{Colors.GREEN}Rollback complete.{Colors.END}")

    def collect_minimal_config(self):
        """Collect only the SSH+server details needed for uninstall/rollback.

        Does not ask for Pi-hole passwords, DHCP settings, or VIP.
        """
        print(f"\n{Colors.CYAN}{Colors.BOLD}=== Which servers should be uninstalled? ==={Colors.END}")
        print(f"{Colors.CYAN}Enter the IP addresses of your Pi-hole servers.{Colors.END}\n")

        def _valid_node_count(v):
            return v.isdigit() and int(v) >= 2

        num_nodes = int(
            self._ask_required(
                f"{Colors.BOLD}Number of Pi-hole nodes [2]:{Colors.END} ",
                _valid_node_count,
                "Must be a number >= 2",
                default="2",
            )
        )

        node_ips = []
        for i in range(1, num_nodes + 1):
            label = self._node_label(i, num_nodes)
            node_ips.append(
                self._ask_required(
                    f"{Colors.BOLD}{label} IP:{Colors.END} ",
                    self.validate_ip,
                    "Invalid IP address",
                )
            )

        has_monitor = (
            input(f"\n{Colors.BOLD}Is the monitor on a separate server? (Y/n):{Colors.END} ").strip().lower() != "n"
        )
        self.config["separate_monitor"] = has_monitor
        if has_monitor:
            self.config["monitor_ip"] = self._ask_required(
                f"{Colors.BOLD}Monitor server IP:{Colors.END} ",
                self.validate_ip,
                "Invalid IP address",
            )
            self.config["monitor_ssh_user"] = (
                input(f"Monitor SSH user [{Colors.CYAN}root{Colors.END}]: ").strip() or "root"
            )
            self.config["monitor_ssh_port"] = input(f"Monitor SSH port [{Colors.CYAN}22{Colors.END}]: ").strip() or "22"
        else:
            self.config["monitor_ip"] = None
            self.config["monitor_ssh_user"] = "root"
            self.config["monitor_ssh_port"] = "22"

        ssh_user = input(f"\nSSH user for Pi-holes [{Colors.CYAN}root{Colors.END}]: ").strip() or "root"
        ssh_port = input(f"SSH port for Pi-holes [{Colors.CYAN}22{Colors.END}]: ").strip() or "22"

        # Build node list + legacy aliases
        nodes = []
        for i, ip in enumerate(node_ips, start=1):
            nodes.append(
                {
                    "index": i,
                    "ip": ip,
                    "name": self._node_name(i, num_nodes),
                    "ssh_user": ssh_user,
                    "ssh_port": ssh_port,
                    "priority": 150 - (i - 1) * 10,
                    "state": "MASTER" if i == 1 else "BACKUP",
                }
            )
        self.config["nodes"] = nodes
        self.config["primary_ip"] = nodes[0]["ip"]
        self.config["secondary_ip"] = nodes[1]["ip"]
        self.config["primary_ssh_user"] = ssh_user
        self.config["primary_ssh_port"] = ssh_port
        self.config["secondary_ssh_user"] = ssh_user
        self.config["secondary_ssh_port"] = ssh_port

        # Set up SSH key (reuse existing if present)
        key_path = os.path.expanduser("~/.ssh/id_pihole_sentinel")
        if os.path.exists(key_path):
            self.config["ssh_key_path"] = key_path
        else:
            self.config["ssh_key_path"] = None

    def uninstall(self):
        """Remove Pi-hole Sentinel from the monitor and every configured node.

        Each host runs the same generated script (build_uninstall_script),
        which removes everything in INSTALL_MANIFEST and reports leftovers.
        Pi-hole (apart from Sentinel's own DNS option line) and the keepalived
        package are left alone. When all
        hosts are clean, the installer's own SSH keys and generated configs on
        this machine are removed too, so the next install starts from scratch.
        """
        print(f"\n{Colors.RED}{Colors.BOLD}═══ Uninstall Pi-hole Sentinel ═══{Colors.END}")
        print(f"{Colors.YELLOW}This removes Pi-hole Sentinel from all servers, including the{Colors.END}")
        print(f"{Colors.YELLOW}monitor history, notification settings and Sentinel's SSH keys.{Colors.END}")
        print(f"{Colors.YELLOW}Pi-hole itself will NOT be touched.{Colors.END}\n")

        confirm = input(f"{Colors.RED}{Colors.BOLD}Type 'yes' to confirm uninstall: {Colors.END}").strip().lower()
        if confirm != "yes":
            print("Uninstall cancelled.")
            return

        nodes = [n for n in self._config_nodes() if n.get("ip")]
        peer_ips = [n["ip"] for n in nodes]

        # One entry per host, so a monitor that also runs on a node gets both roles
        hosts = {}
        for node in nodes:
            entry = hosts.setdefault(
                node["ip"],
                {
                    "label": node.get("name", f"Node {node.get('index', '?')}"),
                    "user": node.get("ssh_user", "root"),
                    "port": str(node.get("ssh_port", "22")),
                    "roles": [],
                },
            )
            entry["roles"].append("node")
        if self.config.get("separate_monitor") and self.config.get("monitor_ip"):
            entry = hosts.setdefault(
                self.config["monitor_ip"],
                {
                    "label": "Monitor",
                    "user": self.config.get("monitor_ssh_user", "root"),
                    "port": str(self.config.get("monitor_ssh_port", "22")),
                    "roles": [],
                },
            )
            entry["roles"].append("monitor")

        errors = []
        # Uninstall the monitor first, so it does not raise alarms while the
        # nodes go away.
        for host, entry in sorted(hosts.items(), key=lambda kv: "monitor" not in kv[1]["roles"]):
            print(f"  Uninstalling from {entry['label']} ({host})…")
            script = build_uninstall_script(roles=entry["roles"], peer_ips=peer_ips)
            cmd = f"{self._s(entry['user'])}bash -c {shlex.quote(script)}"
            try:
                self.remote_exec(host, entry["user"], entry["port"], cmd)
                print(f"    {Colors.GREEN}✓ Clean{Colors.END}")
            except Exception as e:
                errors.append(f"{host}: {e}")
                print(f"    {Colors.YELLOW}⚠ Not fully removed (see LEFTOVER lines above){Colors.END}")

        if errors:
            print(f"\n{Colors.YELLOW}The following hosts were not fully cleaned:{Colors.END}")
            for e in errors:
                print(f"  {Colors.YELLOW}⚠{Colors.END}  {e}")
            print(f"{Colors.YELLOW}Run the uninstall again, or run 'sudo python3 install.py --uninstall'")
            print(f"on that host. The installer's SSH keys were kept so you can retry.{Colors.END}")
            return

        self.remove_local_install_files()
        print(f"\n{Colors.GREEN}{Colors.BOLD}✓ Pi-hole Sentinel has been removed from all servers.{Colors.END}")
        print(f"{Colors.CYAN}Pi-hole continues to run; only the HA layer has been removed.{Colors.END}")
        print(f"{Colors.CYAN}The keepalived package stays installed (stopped and disabled).{Colors.END}")

    def remove_local_install_files(self):
        """Remove the installer's SSH keys and generated configs on this machine."""
        for key in (os.path.expanduser("~/.ssh/id_pihole_sentinel"), self.monitor_key_path()):
            for path in (key, f"{key}.pub"):
                if os.path.exists(path):
                    os.remove(path)
        if os.path.exists(SENTINEL_KNOWN_HOSTS):
            os.remove(SENTINEL_KNOWN_HOSTS)
        _verified_hosts.clear()
        self.config["ssh_key_path"] = None
        if os.path.exists("generated_configs"):
            self.cleanup_sensitive_files()

    def show_deployment_success(self):
        """Show successful deployment message with instructions."""
        monitor_ip = self.config.get("monitor_ip", "monitor-ip")
        primary_ip = self.config["primary_ip"]
        secondary_ip = self.config["secondary_ip"]
        sync_disabled = not self.config.get("enable_sync", True)
        dhcp_enabled = self.config.get("dhcp_enabled", False)

        print(f"""
{Colors.GREEN}{Colors.BOLD}
╔═══════════════════════════════════════════════════════════════════════════════╗
║                     ✓ DEPLOYMENT COMPLETED SUCCESSFULLY!                      ║
╚═══════════════════════════════════════════════════════════════════════════════╝
{Colors.END}
{Colors.CYAN}{Colors.BOLD}Dashboard:{Colors.END}  http://{monitor_ip}:8080

{Colors.CYAN}{Colors.BOLD}Check status:{Colors.END}
   systemctl status pihole-monitor keepalived pihole-FTL
   journalctl -u pihole-monitor -f

{Colors.CYAN}{Colors.BOLD}Logs:{Colors.END}
   journalctl -u pihole-monitor
   journalctl -u keepalived
   /var/log/keepalived-notify.log
""")

        if sync_disabled and dhcp_enabled:
            print(f"""{Colors.YELLOW}{Colors.BOLD}⚠  CONFIG SYNC REMINDER{Colors.END}
{Colors.YELLOW}   Built-in sync is disabled, but DHCP is active on your Pi-holes.
   After a failover, DHCP leases and blocklists can diverge between nodes.
   Make sure you keep both Pi-holes in sync using nebula-sync, gravity-sync,
   or a similar tool.{Colors.END}
""")

        print(f"{Colors.YELLOW}Need help? https://github.com/JBakers/pihole-sentinel{Colors.END}\n")


class Uninstaller:
    """Uninstall Pi-hole Sentinel from this machine or one remote host.

    Used by `install.py --uninstall`. Runs the same generated script as the
    full uninstall from the setup menu (build_uninstall_script), so every
    route removes exactly the same files.
    """

    def __init__(self, keep_configs=False, dry_run=False):
        self.keep_configs = keep_configs
        self.dry_run = dry_run

    def script(self, peer_ips=()):
        """The uninstall script for a host that may be monitor, node or both."""
        return build_uninstall_script(
            roles=("monitor", "node"),
            keep_configs=self.keep_configs,
            peer_ips=peer_ips,
        )

    @staticmethod
    def local_peer_ips():
        """Node IPs from this host's Sentinel config, for sync-key cleanup."""
        ips = set()
        for path in ("/etc/keepalived/.env", "/etc/pihole-sentinel/sync.conf", "/opt/pihole-monitor/.env"):
            try:
                with open(path) as f:
                    for line in f:
                        key, _, value = line.partition("=")
                        key = key.strip()
                        if key.endswith("_IP") or key.endswith("_IPS"):
                            for ip in value.strip().strip("\"'").split():
                                if _IPV4_RE.match(ip):
                                    ips.add(ip)
            except OSError:
                continue
        return sorted(ips)

    def uninstall_local(self):
        """Remove every Sentinel component from this machine."""
        print(f"\n{Colors.CYAN}{Colors.BOLD}═══ Uninstalling Pi-hole Sentinel from this machine ═══{Colors.END}\n")
        script = self.script(self.local_peer_ips())
        if self.dry_run:
            print(f"{Colors.YELLOW}[DRY-RUN] Would run this script as root:{Colors.END}\n")
            print(script)
            return True
        cmd = ["bash", "-s"] if os.geteuid() == 0 else ["sudo", "bash", "-s"]
        result = subprocess.run(cmd, input=script, text=True, timeout=300)
        if result.returncode == 0:
            print(f"\n{Colors.GREEN}✓ Removed from this machine{Colors.END}")
            return True
        print(f"\n{Colors.YELLOW}⚠ Some items could not be removed (see LEFTOVER lines above){Colors.END}")
        return False

    def uninstall_remote(self, host, user, port, password=None, ssh_key=None):
        """Remove every Sentinel component from a remote host via SSH."""
        print(f"\n{Colors.CYAN}{Colors.BOLD}═══ Uninstalling from {host} ═══{Colors.END}\n")
        script = self.script()
        if self.dry_run:
            print(f"  [DRY-RUN] Would run the uninstall script on {host}:\n")
            print(script)
            return True

        if not ensure_host_key(host, port):
            print(f"{Colors.RED}⚠️  Not uninstalling from {host}: its SSH host key is not trusted{Colors.END}")
            return False
        ssh_opts = ["-p", port] + host_key_opts()
        env = None
        if ssh_key:
            ssh_cmd = ["ssh", "-i", ssh_key] + ssh_opts
        elif password:
            ssh_cmd = ["sshpass", "-e", "ssh"] + ssh_opts
            env = os.environ.copy()
            env["SSHPASS"] = password
        else:
            ssh_cmd = ["ssh"] + ssh_opts + ["-o", "BatchMode=yes"]
        remote = "bash -s" if user == "root" else "sudo -n bash -s"
        try:
            result = subprocess.run(
                ssh_cmd + [f"{user}@{host}", remote],
                input=script,
                text=True,
                timeout=300,
                env=env,
            )
        except (OSError, subprocess.TimeoutExpired) as e:
            print(f"\n{Colors.RED}⚠️  Failed to uninstall from {host}: {e}{Colors.END}")
            self._show_troubleshooting(host, user)
            return False
        if result.returncode == 0:
            print(f"{Colors.GREEN}✓ Uninstalled from {host}{Colors.END}")
            return True
        print(f"\n{Colors.RED}⚠️  {host} was not fully cleaned (exit code {result.returncode}){Colors.END}")
        self._show_troubleshooting(host, user)
        return False

    def _show_troubleshooting(self, host, user):
        """Show troubleshooting tips for a failed remote uninstall."""
        print(f"""
{Colors.YELLOW}Troubleshooting:
  1. Check SSH access:            ssh {user}@{host}
  2. Check root/sudo permissions for {user}
  3. Or uninstall on the host itself:
       ssh {user}@{host}
       cd pihole-sentinel && sudo python3 install.py --uninstall{Colors.END}
""")

    def run_interactive(self):
        """Run interactive uninstall wizard."""
        print(f"""
{Colors.RED}{Colors.BOLD}
╔═══════════════════════════════════════════════════════════════════════╗
║                    PI-HOLE SENTINEL UNINSTALLER                       ║
╚═══════════════════════════════════════════════════════════════════════╝
{Colors.END}
{Colors.YELLOW}Removes every Pi-hole Sentinel component (monitor, keepalived config,
scripts, sync, updater, logs, Sentinel SSH keys). Pi-hole itself and the
keepalived package are not touched.{Colors.END}
{Colors.YELLOW}Settings are deleted too, unless you started with --keep-configs.{Colors.END}

What would you like to uninstall?

  {Colors.BOLD}1.{Colors.END} Everything on this machine
  {Colors.BOLD}2.{Colors.END} Everything on a remote host via SSH
  {Colors.BOLD}3.{Colors.END} Cancel

{Colors.CYAN}Tip: to remove Sentinel from the whole cluster at once, run
'sudo python3 install.py' and choose "Uninstall" in the menu.{Colors.END}
""")
        choice = input(f"{Colors.BOLD}Enter choice (1-3): {Colors.END}").strip()

        if choice not in ("1", "2"):
            print("Cancelled.")
            return

        if self.dry_run:
            print(f"\n{Colors.YELLOW}═══ DRY-RUN MODE - No changes will be made ═══{Colors.END}")

        if choice == "1":
            ok = self.uninstall_local()
        else:
            host = input("Remote host IP: ").strip()
            if not host:
                print("No host provided. Cancelled.")
                return
            user = input("SSH user [root]: ").strip() or "root"
            port = input("SSH port [22]: ").strip() or "22"
            use_password = input("Use password authentication? (y/N): ").strip().lower() == "y"
            password = getpass("SSH password: ") if use_password else None
            ok = self.uninstall_remote(host, user, port, password=password)

        if ok:
            print(f"\n{Colors.GREEN}{Colors.BOLD}Uninstallation complete!{Colors.END}")


def check_command_exists(cmd):
    """Check if a command exists on the system."""
    try:
        result = subprocess.run(["which", cmd], capture_output=True, text=True)
        return result.returncode == 0
    except:
        return False


def check_package_available(pkg):
    """Check if a package is available in apt cache."""
    try:
        result = subprocess.run(["apt-cache", "show", pkg], capture_output=True, text=True, timeout=5)
        return result.returncode == 0
    except:
        return False


def resolve_package_name(pkg):
    """Resolve package name with version-specific fallbacks.

    For Python packages, tries version-specific names first, then generic.
    E.g., python3-dev -> python3.13-dev (if available) -> python3-dev
    """
    py_version = f"{sys.version_info.major}.{sys.version_info.minor}"

    # Packages that might have version-specific variants or Debian-version renames
    versioned_packages = {
        "python3-dev": [f"python{py_version}-dev", "python3-dev", "libpython3-dev"],
        "python3-venv": [f"python{py_version}-venv", "python3-venv"],
        # Debian 12+ renamed dnsutils → bind9-dnsutils (dnsutils is now transitional)
        "dnsutils": ["dnsutils", "bind9-dnsutils"],
    }

    if pkg not in versioned_packages:
        return pkg

    alternatives = versioned_packages[pkg]
    for alt in alternatives:
        if check_package_available(alt):
            return alt

    # Fallback to original (will fail gracefully)
    return pkg


def resolve_all_packages(packages):
    """Resolve all packages in list to available versions."""
    resolved = []
    for pkg in packages:
        resolved_pkg = resolve_package_name(pkg)
        if resolved_pkg != pkg:
            print(f"  ℹ {pkg} → {resolved_pkg}")
        resolved.append(resolved_pkg)
    return resolved


def check_package_installed(pkg, pkg_manager="apt"):
    """Check if a package is installed.

    Uses dpkg-query for reliable status checking.
    Falls back to checking the command the package provides
    (e.g. dnsutils → dig) for transitional packages on Debian 12+/13
    where `dpkg -l` may return 'un' even when the tools are present.
    """
    # Packages that are considered satisfied when a command exists
    cmd_fallbacks = {
        "dnsutils": "dig",
        "bind9-dnsutils": "dig",
        "iputils-ping": "ping",
        "iproute2": "ip",
        "arping": "arping",
        "curl": "curl",
    }
    try:
        if pkg_manager == "apt":
            result = subprocess.run(
                ["dpkg-query", "-W", "-f=${Status}", pkg],
                capture_output=True,
                text=True,
            )
            if result.returncode == 0 and "install ok installed" in result.stdout:
                return True
            # Fallback: if the command this package provides exists, treat as installed
            fallback_cmd = cmd_fallbacks.get(pkg)
            if fallback_cmd:
                return subprocess.run(["which", fallback_cmd], capture_output=True).returncode == 0
            return False
        elif pkg_manager == "yum":
            result = subprocess.run(["rpm", "-q", pkg], capture_output=True, text=True)
            return result.returncode == 0
        elif pkg_manager == "pacman":
            result = subprocess.run(["pacman", "-Q", pkg], capture_output=True, text=True)
            return result.returncode == 0
    except:
        return False
    return False


def check_dependencies():
    """Check all required dependencies and report missing ones."""
    import platform

    print("\n=== Checking Dependencies ===\n")

    missing_system = []
    missing_commands = []
    missing_python = []

    # Check system packages from system-requirements.txt
    if os.path.exists("system-requirements.txt"):
        with open("system-requirements.txt") as f:
            sys_pkgs = [line.strip() for line in f if line.strip() and not line.startswith("#")]

        # Detect package manager
        pkg_manager = None
        if os.path.exists("/usr/bin/apt-get"):
            pkg_manager = "apt"
        elif os.path.exists("/usr/bin/yum"):
            pkg_manager = "yum"
        elif os.path.exists("/usr/bin/pacman"):
            pkg_manager = "pacman"

        if pkg_manager and platform.system() == "Linux":
            print("Checking system packages...")
            for pkg in sys_pkgs:
                # Resolve to version-specific package name if needed
                resolved_pkg = resolve_package_name(pkg) if pkg_manager == "apt" else pkg

                if not check_package_installed(resolved_pkg, pkg_manager):
                    missing_system.append(resolved_pkg)
                    if resolved_pkg != pkg:
                        print(f"  ✗ {pkg} ({resolved_pkg}) - NOT INSTALLED")
                    else:
                        print(f"  ✗ {pkg} - NOT INSTALLED")
                else:
                    if resolved_pkg != pkg:
                        print(f"  ✓ {pkg} ({resolved_pkg}) - installed")
                    else:
                        print(f"  ✓ {pkg} - installed")

    # Check required commands
    print("\nChecking required commands...")
    required_commands = {
        "python3": "Python 3 interpreter",
        "pip3": "Python package manager (pip)",
        "systemctl": "Systemd service manager",
        "useradd": "User management utility",
        "ping": "Network connectivity tool",
    }

    for cmd, description in required_commands.items():
        if not check_command_exists(cmd):
            missing_commands.append(f"{cmd} ({description})")
            print(f"  ✗ {cmd} - NOT FOUND")
        else:
            print(f"  ✓ {cmd} - found")

    # Check Python version
    print("\nChecking Python version...")
    py_version = sys.version_info
    if py_version.major < 3 or (py_version.major == 3 and py_version.minor < 8):
        missing_python.append("Python 3.8+ required")
        print(f"  ✗ Python {py_version.major}.{py_version.minor} - TOO OLD (need 3.8+)")
    else:
        print(f"  ✓ Python {py_version.major}.{py_version.minor} - OK")

    # Check Python packages from requirements.txt (system-wide)
    # Note: These are installed in virtual environments during deployment
    print("\nChecking Python packages (system-wide)...")
    print("  ℹ Note: Python packages will be installed in virtual environments during deployment")
    if os.path.exists("requirements.txt"):
        with open("requirements.txt") as f:
            py_pkgs = [line.strip().split("==")[0] for line in f if line.strip() and not line.startswith("#")]

        installed_count = 0
        for pkg in py_pkgs:
            try:
                __import__(pkg.replace("-", "_"))
                print(f"  ✓ {pkg} - installed system-wide")
                installed_count += 1
            except ImportError:
                # This is OK - packages will be installed in venv
                pass

        if installed_count == 0:
            print(f"  ℹ No packages installed system-wide (will be installed in venv during deployment)")
        else:
            print(f"  ℹ {installed_count}/{len(py_pkgs)} packages installed system-wide")

    # Report summary
    print("\n" + "=" * 50)
    if not missing_system and not missing_commands:
        print("✓ All system dependencies are satisfied!")
        print("\nPython packages will be automatically installed in virtual environments during deployment.")
        return True
    else:
        print("✗ Missing system dependencies detected:\n")

        if missing_system:
            print("System packages (required):")
            for pkg in missing_system:
                print(f"  - {pkg}")

        if missing_commands:
            print("\nRequired commands:")
            for cmd in missing_commands:
                print(f"  - {cmd}")

        return False


def main():
    global VERBOSE

    import argparse
    import platform

    # Parse command-line arguments
    parser = argparse.ArgumentParser(description="Pi-hole Sentinel High Availability Setup")
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Show verbose output including all command details",
    )
    parser.add_argument("--uninstall", action="store_true", help="Uninstall Pi-hole Sentinel components")
    parser.add_argument(
        "--keep-configs",
        action="store_true",
        help="Back up settings to /root/pihole-sentinel-config-<timestamp>/ before uninstalling",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be done without making changes",
    )
    args = parser.parse_args()

    VERBOSE = args.verbose

    # Handle uninstall mode
    if args.uninstall:
        uninstaller = Uninstaller(keep_configs=args.keep_configs, dry_run=args.dry_run)
        uninstaller.run_interactive()
        sys.exit(0)

    if VERBOSE:
        print("═══ VERBOSE MODE ENABLED ═══\n")

    def is_root():
        if platform.system() == "Windows":
            # On Windows, check for admin
            try:
                import ctypes

                return ctypes.windll.shell32.IsUserAnAdmin() != 0
            except Exception:
                return False
        else:
            return os.geteuid() == 0

    def run_with_sudo(cmd, check=True):
        if is_root():
            return subprocess.run(cmd, check=check)
        else:
            return subprocess.run(["sudo"] + cmd, check=check)

    try:
        # Show logo
        print(LOGO)

        # Pause to let user see the logo
        print(
            f"{Colors.YELLOW}This script will guide you through setting up High Availability for your Pi-holes.{Colors.END}"
        )
        print(
            f"{Colors.YELLOW}We'll check system dependencies, collect your network configuration, and deploy the setup.{Colors.END}\n"
        )
        input(f"{Colors.BOLD}Press ENTER to begin...{Colors.END} ")

        # Check for root/sudo
        if not is_root():
            print(
                f"\n{Colors.RED}{Colors.BOLD}ERROR:{Colors.END} This setup script must be run as root or with sudo privileges!"
            )
            print(f"Please run: {Colors.CYAN}sudo python3 install.py{Colors.END}")
            sys.exit(1)

        # Check all dependencies
        print(f"\n{Colors.CYAN}{Colors.BOLD}═══ Checking System Dependencies ═══{Colors.END}\n")
        deps_ok = check_dependencies()

        if not deps_ok:
            print("\n" + "=" * 50)
            print("Do you want to install missing dependencies automatically?")
            print("This will use your system's package manager (apt/yum/pacman).")
            choice = input("\nInstall missing dependencies? (y/N): ").lower()

            if choice != "y":
                print("\nSetup cancelled. Please install missing dependencies manually.")
                print("\nSystem packages can be installed with:")
                if os.path.exists("/usr/bin/apt-get"):
                    print("  sudo apt-get install <package-name>")
                elif os.path.exists("/usr/bin/yum"):
                    print("  sudo yum install <package-name>")
                elif os.path.exists("/usr/bin/pacman"):
                    print("  sudo pacman -S <package-name>")
                print("\nPython packages can be installed with:")
                print("  pip3 install -r requirements.txt")
                sys.exit(1)

            # Install system requirements
            print("\n┌─ Installing system packages")
            sysreq_file = "system-requirements.txt"
            if os.path.exists(sysreq_file):
                with open(sysreq_file) as f:
                    pkgs = [line.strip() for line in f if line.strip() and not line.startswith("#")]

                print(f"│  Packages: {len(pkgs)} total")

                # Detect package manager
                if platform.system() == "Linux":
                    if os.path.exists("/usr/bin/apt-get"):
                        apt_env = os.environ.copy()
                        apt_env["DEBIAN_FRONTEND"] = "noninteractive"
                        apt_env["NEEDRESTART_MODE"] = "a"
                        try:
                            print(
                                f"│  [░░░░░░░░░░░░░░░░░░░░] 0%   Updating package lists...",
                                end="\r",
                            )
                            result = subprocess.run(
                                [
                                    "apt-get",
                                    "update",
                                    "-o",
                                    "Acquire::Retries=3",
                                    "-qq",
                                ],
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                                check=True,
                                timeout=300,
                                env=apt_env,
                            )
                            print(f"│  [████░░░░░░░░░░░░░░░░] 20%  Package lists updated     ")

                            # Resolve version-specific package names
                            print(
                                f"│  [████░░░░░░░░░░░░░░░░] 20%  Resolving packages...",
                                end="\r",
                            )
                            resolved_pkgs = resolve_all_packages(pkgs)
                            print(f"│  [██████░░░░░░░░░░░░░░] 30%  Packages resolved        ")

                            print(
                                f"│  [██████░░░░░░░░░░░░░░] 30%  Installing packages...",
                                end="\r",
                            )
                            print(f"\n│  ℹ apt output enabled to prevent silent hangs")
                            result = subprocess.run(
                                [
                                    "apt-get",
                                    "install",
                                    "-y",
                                    "-o",
                                    "Dpkg::Use-Pty=0",
                                    "-o",
                                    "DPkg::Lock::Timeout=120",
                                    "-o",
                                    "Acquire::Retries=3",
                                ]
                                + resolved_pkgs,
                                check=True,
                                timeout=1800,
                                env=apt_env,
                            )
                            print(f"│  [████████████████████] 100% Installation complete!    ")
                        except subprocess.TimeoutExpired:
                            print("\n│  ✗ Package installation timed out (30 minutes)")
                            print("│  ℹ Check apt lock/network, then rerun setup with --verbose")
                            print("└─")
                            sys.exit(1)

                    elif os.path.exists("/usr/bin/yum"):
                        print(
                            f"│  [░░░░░░░░░░░░░░░░░░░░] 0%   Installing packages...",
                            end="\r",
                        )
                        result = subprocess.run(
                            ["yum", "install", "-y", "-q"] + pkgs,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            check=True,
                        )
                        print(f"│  [████████████████████] 100% Installation complete!")
                    elif os.path.exists("/usr/bin/pacman"):
                        print(
                            f"│  [░░░░░░░░░░░░░░░░░░░░] 0%   Syncing databases...",
                            end="\r",
                        )
                        result = subprocess.run(
                            ["pacman", "-Sy", "--quiet"],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            check=True,
                        )
                        print(
                            f"│  [██████████░░░░░░░░░░] 50%  Installing packages...",
                            end="\r",
                        )
                        result = subprocess.run(
                            ["pacman", "-S", "--noconfirm", "--quiet"] + pkgs,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            check=True,
                        )
                        print(f"│  [████████████████████] 100% Installation complete!")
                    else:
                        print("│  ✗ ERROR: No supported package manager found.")
                        print("└─")
                        sys.exit(1)
                elif platform.system() == "Windows":
                    print("│  ⚠ WARNING: System requirements must be installed manually on Windows.")

            print("└─ ✓ Dependencies installed successfully!\n")
        else:
            print("\n✓ All dependencies already satisfied, continuing with setup...")

        # Continue with interactive setup
        setup = SetupConfig()
        verbose_hint = (
            f" {Colors.YELLOW}(use --verbose for detailed output){Colors.END}"
            if not VERBOSE
            else f" {Colors.GREEN}(verbose mode active){Colors.END}"
        )
        print(f"""
{Colors.CYAN}{Colors.BOLD}═══════════════════════════════════════════════════════════════════════════════
                    High Availability Setup Configuration{verbose_hint}
═══════════════════════════════════════════════════════════════════════════════{Colors.END}

{Colors.BOLD}This script will help you set up:{Colors.END}
{Colors.GREEN}✓{Colors.END} Automatic failover between your Pi-holes
{Colors.GREEN}✓{Colors.END} Configuration sync (replaces nebula-sync)
{Colors.GREEN}✓{Colors.END} Optional DHCP failover
{Colors.GREEN}✓{Colors.END} Real-time monitoring dashboard

{Colors.BOLD}Requirements:{Colors.END}
{Colors.CYAN}•{Colors.END} Two working Pi-holes
{Colors.CYAN}•{Colors.END} Network information ready
{Colors.CYAN}•{Colors.END} Pi-hole web interface passwords
{Colors.CYAN}•{Colors.END} SSH root access to all servers (passwords will be asked once)

{Colors.GREEN}{Colors.BOLD}✓ SSH keys will be automatically generated and distributed{Colors.END}
{Colors.GREEN}  No manual SSH setup required!{Colors.END}
""")
        # ...existing code...
        setup.collect_network_config()
        setup.collect_dhcp_config()
        setup.collect_monitor_config()
        setup.collect_pihole_config()
        setup.verify_configuration()

        print(f"""

{Colors.CYAN}{Colors.BOLD}Choose deployment mode:{Colors.END}
{Colors.CYAN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━{Colors.END}
{Colors.BOLD}1.{Colors.END} Full deploy via SSH {Colors.GREEN}(recommended — deploys everything to all servers){Colors.END}
{Colors.BOLD}2.{Colors.END} Generate configuration files only (manual deployment)
{Colors.BOLD}3.{Colors.END} Advanced: deploy single component (monitor/primary/secondary only)
{Colors.RED}{Colors.BOLD}4.{Colors.END} Uninstall Pi-hole Sentinel from all servers
{Colors.CYAN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━{Colors.END}
""")

        mode = input(f"{Colors.BOLD}Enter your choice (1-4):{Colors.END} ").strip()

        # Uninstall path: IPs already collected above, just run uninstall
        if mode == "4":
            setup.uninstall()
            return

        # Collect Pi-hole passwords (needed for monitoring)
        print(f"\n{Colors.CYAN}{Colors.BOLD}═══ Pi-hole Web Interface Passwords ═══{Colors.END}")
        setup.collect_pihole_passwords()
        setup.collect_dashboard_password()

        # Pre-flight: validate all credentials before touching any server
        setup.preflight_checks()

        # Generate configurations
        print(f"\n{Colors.CYAN}{Colors.BOLD}═══ Generating Configuration Files ═══{Colors.END}")
        setup.generate_configs()

        if mode == "2":
            setup.show_next_steps()
        elif mode == "1":
            print(f"\n{Colors.CYAN}{Colors.BOLD}═══ Remote Deployment via SSH ═══{Colors.END}")
            print("This will deploy to all configured servers via SSH.\n")

            # Track which servers have been touched so we can roll back on error
            deployed_hosts = []
            deploy_failed = False

            try:
                # Deploy monitor
                if setup.config["separate_monitor"]:
                    print(f"\n{Colors.BOLD}[1/4] Deploying monitor to {setup.config['monitor_ip']}...{Colors.END}")
                    ts = setup.backup_existing_configs(
                        setup.config["monitor_ip"],
                        setup.config["monitor_ssh_user"],
                        setup.config["monitor_ssh_port"],
                        config_type="monitor",
                    )
                    ok = setup.deploy_monitor_remote()
                    deployed_hosts.append(
                        {
                            "type": "monitor",
                            "host": setup.config["monitor_ip"],
                            "user": setup.config["monitor_ssh_user"],
                            "port": setup.config["monitor_ssh_port"],
                            "backup_ts": ts,
                        }
                    )
                    if not ok:
                        raise RuntimeError(f"Monitor deployment failed on {setup.config['monitor_ip']}")
                else:
                    print(f"\n{Colors.BOLD}[1/4] Deploying monitor locally on primary...{Colors.END}")
                    setup.deploy_monitor()

                # Deploy keepalived to every Pi-hole node
                nodes = setup.config.get("nodes", [])
                total = len(nodes)
                for n_idx, node in enumerate(nodes, start=1):
                    print(
                        f"\n{Colors.BOLD}[2/4] Deploying keepalived to {node['name']} "
                        f"({node['ip']}) [{n_idx}/{total}]...{Colors.END}"
                    )
                    ts = setup.backup_existing_configs(
                        node["ip"],
                        node["ssh_user"],
                        node["ssh_port"],
                        config_type=f"node{node['index']}",
                    )
                    ok = setup.deploy_keepalived_remote(node)
                    deployed_hosts.append(
                        {
                            "type": f"node{node['index']}",
                            "host": node["ip"],
                            "user": node["ssh_user"],
                            "port": node["ssh_port"],
                            "backup_ts": ts,
                        }
                    )
                    if not ok:
                        raise RuntimeError(f"Keepalived deployment failed on {node['ip']} ({node['name']})")

                # Deploy sync service to node 1 / primary (optional)
                if setup.config.get("enable_sync", True):
                    print(f"\n{Colors.BOLD}[4/4] Deploying config sync to {setup.config['primary_ip']}...{Colors.END}")
                    sync_interval = setup.config.get("sync_interval", 10)
                    ok = setup.deploy_sync_remote(sync_interval=sync_interval)
                    if not ok:
                        # Sync failure is non-fatal — warn but continue
                        print(
                            f"{Colors.YELLOW}⚠ Sync deployment failed — you can deploy it later with pisen sync{Colors.END}"
                        )
                else:
                    print(f"\n{Colors.BOLD}[4/4] Skipping config sync (disabled by user).{Colors.END}")

            except Exception as deploy_err:
                deploy_failed = True
                print(f"\n{Colors.RED}{Colors.BOLD}Deployment error: {deploy_err}{Colors.END}")
                setup.cleanup_sensitive_files()
                setup.rollback_deployment(deployed_hosts)
                sys.exit(1)

            # Cleanup sensitive files
            setup.cleanup_sensitive_files()

            # Show success message
            setup.show_deployment_success()
        elif mode == "3":
            sub = (
                input(
                    f"\n{Colors.BOLD}Which component?{Colors.END}\n  a. Monitor (local)\n  b. Primary keepalived (local)\n  c. Secondary keepalived (local)\n\n{Colors.BOLD}Choice (a/b/c):{Colors.END} "
                )
                .strip()
                .lower()
            )
            if sub == "a":
                setup.deploy_monitor()
            elif sub == "b":
                setup.deploy_keepalived("primary")
            elif sub == "c":
                setup.deploy_keepalived("secondary")
            else:
                print(f"\n{Colors.RED}Invalid choice!{Colors.END}")
                sys.exit(1)
            setup.cleanup_sensitive_files()
            print(f"\n{Colors.GREEN}✓ Component deployed successfully!{Colors.END}")
        else:
            print(f"\n{Colors.RED}Invalid choice!{Colors.END}")
            sys.exit(1)

    except KeyboardInterrupt:
        print(f"\n\n{Colors.YELLOW}Setup cancelled by user.{Colors.END}")
        # Cleanup on interrupt
        try:
            if "setup" in locals():
                setup.cleanup_sensitive_files()
        except:
            pass
        sys.exit(1)
    except Exception as e:
        print(f"\n{Colors.RED}{Colors.BOLD}Error during setup:{Colors.END} {e}")
        # Cleanup on error
        try:
            if "setup" in locals():
                setup.cleanup_sensitive_files()
        except:
            pass
        sys.exit(1)


if __name__ == "__main__":
    main()
