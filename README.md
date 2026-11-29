<div align="center">

<img src="logo.svg" alt="Pi-hole Sentinel Logo" width="200"/>

# Pi-hole Sentinel

**High Availability for Pi-hole**

_Automatic failover • Real-time monitoring • Seamless DNS/DHCP redundancy_

**Current development version:** `0.32.0`

[![Version](https://img.shields.io/github/v/release/JBakers/pihole-sentinel?include_prereleases&label=version&color=blue)](https://github.com/JBakers/pihole-sentinel/releases)
[![License](https://img.shields.io/badge/license-GPLv3-blue.svg)](LICENSE)
[![GitHub Issues](https://img.shields.io/github/issues/JBakers/pihole-sentinel)](https://github.com/JBakers/pihole-sentinel/issues)
[![GitHub Stars](https://img.shields.io/github/stars/JBakers/pihole-sentinel)](https://github.com/JBakers/pihole-sentinel/stargazers)
[![Made by JBakers](https://img.shields.io/badge/Made%20by-JBakers-667eea)](https://github.com/JBakers)

[Features](#features) • [Quick Start](#quick-start) • [Installation](#installation) • [Documentation](docs/README.md)

</div>

---

<!-- markdownlint-disable MD028 -->

> [!TIP]
> **✨ NEW: Multi-Node Support (N-node HA)**
>
> Pi-hole Sentinel is no longer limited to a single primary/secondary pair. You can now run
> **2 or more Pi-hole nodes** in one VRRP failover ring, with a dynamic dashboard, per-node
> health checks, and star-topology config sync (one hub syncs to every peer). Two nodes are
> still fully supported and remain the default. See [What's New: Multi-Node](#-whats-new-multi-node-support) below.

> [!WARNING]
> **🚧 ACTIVE DEVELOPMENT - BETA STATUS**
>
> Pi-hole Sentinel is currently in **active beta development**.
>
> While the codebase has passed quality audits (89/100 - Excellent) and is well-tested, it is **still in beta** and may receive breaking changes before the v1.0.0 stable release.
>
> **Recommended for:**
>
> - ✅ Home labs and testing environments
> - ✅ Tech enthusiasts who want to contribute feedback
> - ✅ Non-critical production environments (with testing first)
>
> **Not recommended for:**
>
> - ❌ Critical production environments without thorough testing
> - ❌ Users who need guaranteed stability
>
> **Your feedback and testing help make Pi-hole Sentinel production-ready!** Please [report any issues](https://github.com/JBakers/pihole-sentinel/issues) you encounter.

> [!NOTE]
> See [CHANGELOG.md](CHANGELOG.md) for the latest release notes and version history.

<!-- markdownlint-enable MD028 -->

---

## Introduction

Pi-hole Sentinel brings enterprise-grade high availability to your Pi-hole DNS infrastructure. When one of your Pi-holes fails, another node takes over instantly using a Virtual IP (VIP) that seamlessly switches between servers - no manual intervention, no DNS changes on your devices.

**Built for home networks and small businesses** that need reliability without complexity. Works with your existing Pi-hole setup - no special configuration required. Runs with **2 nodes** (classic HA pair) or **N nodes** (extra redundancy) — you choose during setup.

### Why Pi-hole Sentinel?

- 🆕 **Multi-node HA** - run 2, 3, or more Pi-holes in a single VRRP failover ring
- 🚫 **No more network outages** when a Pi-hole fails
- ⚡ **Instant automatic failover** (< 3 seconds)
- 📊 **Beautiful web dashboard** with real-time monitoring, dynamic per-node cards
- 🔔 **Smart notifications** via Telegram, Discord, Pushover, Ntfy, webhooks
- 🔧 **Simple setup** with an interactive N-node wizard
- 🔄 **Works with existing Pi-holes** - no reconfiguration needed

---

## ✨ What's New: Multi-Node Support

Pi-hole Sentinel now supports **N-node high availability** instead of a fixed primary/secondary pair:

- **Any number of nodes (2+)** - the setup wizard asks "How many Pi-hole nodes do you want to
  configure?" and generates a full VRRP ring for however many you choose
- **Descending VRRP priority** - node 1 = priority 150, each following node -10
  (node 2 = 140, node 3 = 130, ...), so failover always falls through to the next healthy node
- **Dynamic dashboard** - node cards, the Master State History chart, and failover history are
  generated from the live `nodes[]` API response instead of hardcoded primary/secondary fields
- **Unified naming** - every node is labeled `Pi-Hole Node N` consistently across the dashboard,
  settings, and notifications (previously mixed "Primary"/"Secondary"/"Pi-hole 3")
- **Star-topology config sync** - `sync-pihole-config.sh` now reads a `SYNC_PEER_IPS` list and
  pushes gravity.db/config from the hub (node 1) to every peer, each synced independently so one
  failing peer doesn't block the rest
- **Backward compatible** - existing 2-node deployments keep working unchanged; the legacy
  `PRIMARY_IP`/`SECONDARY_IP` environment format is still read as a fallback
- **N-node test environment** - a dedicated 3-node Docker Compose stack
  (`docker-compose.test-nnode.yml`) and integration test suite validate failover/recovery
  across 3+ nodes

See [CHANGELOG.md](CHANGELOG.md) for the full release history.

---

## Features

### 🆕 Multi-Node HA

- **N-node VRRP ring** - configure 2 or more Pi-hole nodes, not just a fixed pair
- **Descending priority failover** - each extra node is a lower-priority backup, so the ring
  keeps failing over to the next healthy node
- **Dynamic node cards** - dashboard renders one card per configured node from the `nodes[]` API
- **Star-topology sync** - one hub node pushes config to every peer via `SYNC_PEER_IPS`

### 🔄 Automatic Failover

- **Virtual IP (VIP)** that switches automatically between Pi-hole nodes
- **DNS failover** - always enabled, zero downtime
- **Optional DHCP failover** - automatic activation/deactivation
- **DHCP misconfiguration detection** - warns about split-brain scenarios
- **Compatible** with existing sync solutions (Nebula-sync, Gravity-sync, etc.)

### 📊 Real-time Monitoring

- **Live web dashboard** - desktop and mobile responsive
- **Service health checks** - connectivity, DNS resolution, DHCP status
- **VIP detection** - knows which node has the VIP at all times
- **Historical data** - event timeline and failover history, including which node took over
- **Dark mode support** - easy on the eyes

### 🔔 Smart Notifications

- **Web-based configuration** - no config file editing
- **Multiple services** - Telegram, Discord, Pushover, Ntfy, custom webhooks
- **Event-based alerts** - failover, recovery, fault, startup
- **Fault debounce** - brief service restarts (< 60 s) suppressed; real faults only
- **Always-paired** - every fault notification is followed by a recovery notification
- **Resilient DNS** - notifications delivered even when all Pi-hole nodes are offline (uses 1.1.1.1/8.8.8.8)
- **Test notifications** - verify before saving settings

### ⌨️ Built-in Diagnostics

- **System Commands panel** - run diagnostics directly from the browser
- **Service status** - `systemctl status` output with full ANSI colour rendering
- **Log viewer** - last 200 lines of monitor and keepalived logs in one click
- **VIP check** - live ARP table and interface output
- **Event history** - last 500 database events at a glance
- **Offline-aware indicators** - sub-checks grey out when server unreachable (no false positives)

---

## Quick Start

### Prerequisites

- ✅ **2 or more Pi-holes** - v6.0+, Debian/Ubuntu, static IPs (any number of nodes ≥ 2)
- ✅ **SSH root access** - passwords asked once for SSH key setup
- ✅ **Pi-hole passwords** - for web interface API access
- ✅ **Monitor server** - separate server recommended (or install on node 1)
- ✅ **Free IP address** - for the Virtual IP (VIP)

### Installation

**1. Download Pi-hole Sentinel and run the setup:**

```bash
curl -fL --show-error -o pihole-sentinel.tar.gz https://github.com/JBakers/pihole-sentinel/releases/latest/download/pihole-sentinel.tar.gz
tar -xzf pihole-sentinel.tar.gz
cd pihole-sentinel/
sudo python3 install.py
```

> **Developers:** use `git clone https://github.com/JBakers/pihole-sentinel.git` to get the full repository including tests and tooling.

**2. Follow the interactive wizard:**

The script will guide you through:

- **How many Pi-hole nodes** to configure (minimum 2, no upper limit)
- Network configuration (IP, name, SSH details per node, VIP, interface name)
- DHCP failover setup (optional)
- SSH key generation and distribution
- Automated deployment to all nodes
- Service startup and verification

**3. Access the dashboard:**

```
http://<monitor-ip>:8080
```

Log in with the dashboard password you chose during setup. To change it later:

```bash
sudo /opt/pihole-monitor/venv/bin/python /opt/pihole-monitor/monitor.py --set-password
sudo systemctl restart pihole-monitor
```

That's it! Your Pi-hole infrastructure now has automatic failover.

### What Gets Installed

**On each Pi-hole node:**

- Keepalived (VRRP failover daemon, priority set per node: 150, 140, 130, ...)
- Health check scripts (FTL monitoring, DHCP control)
- Notification scripts (state change alerts)

**On monitor server:**

- FastAPI monitoring service
- SQLite database (status history)
- Web dashboard (HTML/CSS/JS)

---

## Documentation

### 📚 [Complete Documentation](docs/README.md)

- **[Quick Start Guide](docs/installation/quick-start.md)** - Fast deployment with defaults
- **[Existing Pi-hole Setup](docs/installation/existing-setup.md)** - Add HA to existing Pi-holes
- **[Configuration Sync](docs/maintenance/sync.md)** - Keep Pi-holes synchronized
- **[Development Guide](docs/development/README.md)** - Setup dev environment
- **[Testing Guide](docs/development/testing.md)** - Testing procedures & Docker integration tests
- **[API Documentation](docs/api/README.md)** - REST API reference

### 📖 Additional Guides

- **[CLAUDE.md](CLAUDE.md)** - Comprehensive guide for AI assistants and advanced users
- **[CHANGELOG.md](CHANGELOG.md)** - Version history
- **[CLI Tool](docs/usage/cli-tool.md)** - `pisen` command-line interface
- **[LICENSE](LICENSE)** - GPLv3 License

---

## System Requirements

### Pi-hole Servers

- **Pi-hole:** v6.0+ (2024+)
- **OS:** Debian 11+/Ubuntu 20.04+
- **Access:** Root/sudo
- **Network:** Static IP addresses
- **Compatibility:** Works with existing configuration

**Auto-installed packages:** `keepalived`, `arping`, `iproute2`, `dnsutils`, `build-essential`

### Monitor Server

- **OS:** Any Linux (Debian/Ubuntu recommended)
- **Python:** 3.10+ (tested with 3.11-3.13)
- **RAM:** 512MB minimum
- **Disk:** 1GB free space
- **Network:** Access to all Pi-hole nodes

**Auto-installed packages:** Python packages via pip (`fastapi`, `uvicorn`, `aiohttp`, `aiosqlite`, etc.)

---

## Management

### Daily Operations

**Check monitor status:**

```bash
systemctl status pihole-monitor
journalctl -u pihole-monitor -f
```

**Check keepalived (on Pi-holes):**

```bash
systemctl status keepalived
tail -f /var/log/keepalived-notify.log
```

**Access dashboard:**

```
http://<monitor-ip>:8080
```

### Logs

**Monitor logs:**

```bash
journalctl -u pihole-monitor -f
```

**Keepalived logs (on Pi-holes):**

```bash
tail -f /var/log/keepalived-notify.log
journalctl -u keepalived -f
```

### Testing Failover

**Stop Pi-hole on current MASTER:**

```bash
systemctl stop pihole-FTL
```

**Monitor dashboard** will show:

- VIP moving to the next healthy node
- Failover event logged
- Notification sent (if configured)

**Start Pi-hole to restore:**

```bash
systemctl start pihole-FTL
```

### Configuration Sync

If you enabled the built-in config sync during setup, it runs automatically via a systemd timer on the hub node (node 1). In an N-node setup the hub pushes configuration to every peer listed in `SYNC_PEER_IPS`; each peer is synced independently, so one unreachable node doesn't block the rest.

**Check sync timer status:**

```bash
systemctl status pihole-sync.timer
```

**Stop sync (temporarily):**

```bash
systemctl stop pihole-sync.timer
```

**Stop sync (permanently, survives reboot):**

```bash
systemctl stop pihole-sync.timer && systemctl disable pihole-sync.timer
```

**Re-enable sync:**

```bash
systemctl enable pihole-sync.timer && systemctl start pihole-sync.timer
```

**Run sync manually:**

```bash
systemctl start pihole-sync.service
```

See **[Configuration Sync](docs/maintenance/sync.md)** for full details.

### Upgrading

From 0.30.0 on, click **Update all** in the green "new version available"
banner of the dashboard. The monitor and every node then install the signed
release one at a time, with the VIP holder last and automatic rollback. See
**[Updating](docs/maintenance/updating.md)**.

To get to 0.30.0 the first time (or without the button), run the installer of
the new release. `/opt/pihole-monitor` is not a git checkout, so `git pull`
there does not work:

```bash
curl -fL --show-error -o pihole-sentinel.tar.gz https://github.com/JBakers/pihole-sentinel/releases/latest/download/pihole-sentinel.tar.gz
tar -xzf pihole-sentinel.tar.gz
cd pihole-sentinel/
sudo python3 install.py
# Choose: 1. Full deploy via SSH
```

The installer asks for SSH and Pi-hole web passwords again, but keeps:

- the dashboard password (you can choose to change it) and the API key
- notification settings and the event/history database
- your choices in `/etc/pihole-sentinel/sync.conf`
  (in DNS-only mode, DHCP lease and DHCP config sync are always turned off)

### Uninstalling

**Run the setup wizard and choose option 4:**

```bash
sudo python3 install.py
# Choose: 4. Uninstall Pi-hole Sentinel from all servers
```

The uninstaller removes **everything** Pi-hole Sentinel installed, so a later
install always starts clean:

- Monitor: service, dashboard, history database, notification settings, updater
- Nodes: keepalived config, health-check scripts, config sync (script, timer,
  `sync.conf`), node updater, `pisen`, logs and backups
- Sentinel's SSH keys in `authorized_keys` on every host, and the installer's own
  keys and generated configs on the machine you run it from

Pi-hole itself is never touched. The `keepalived` package stays installed but is
stopped and disabled. Each host reports any file it could not remove.

To clean a single machine, run `sudo python3 install.py --uninstall` on it. Add
`--keep-configs` to save your settings to `/root/pihole-sentinel-config-<timestamp>/`
first, or `--dry-run` to see the exact script without running it.

---

## Notifications

### Setup

1. **Open dashboard:** `http://<monitor-ip>:8080`
2. **Click Settings** in navigation
3. **Configure services:**
    - Telegram: Bot token + Chat ID
    - Discord: Webhook URL
    - Pushover: User key + App token
    - Ntfy: Topic name (optional: custom server)
    - Webhook: Custom endpoint URL

4. **Test notifications** before saving
5. **Save settings**

### Supported Services

- **Telegram** - Bot API with HTML formatting
- **Discord** - Webhooks with rich embeds
- **Pushover** - Priority-based notifications
- **Ntfy** - Self-hosted or ntfy.sh
- **Custom Webhooks** - JSON POST to any endpoint

### Notification Events

- **Failover** - Another node becomes MASTER (previous MASTER failed)
- **Recovery** - The highest-priority node becomes MASTER again (back online)
- **Fault** - Service issue persisting > 60 s (e.g. Pi-hole FTL down)
- **Recovery (fault)** - Fault resolved; confirmation sent automatically
- **Startup** - Monitoring service started (optional, disabled by default)

> **Note:** Brief service interruptions under 60 s (e.g. keepalived DHCP config apply) are suppressed automatically — no noise for transient restarts.

---

## Architecture

Pi-hole Sentinel scales from a classic 2-node pair to an N-node VRRP ring. Every node runs
Pi-hole + FTL + Keepalived; priority descends per node (150, 140, 130, ...) so the VIP always
falls through to the next healthy node.

```
        VIP (VRRP ring, priority 150 ► 140 ► 130 ► ...)
┌──────────────┐    ┌──────────────┐    ┌──────────────┐
│  Pi-hole     │    │  Pi-hole     │    │  Pi-hole     │
│  Node 1      │◄──►│  Node 2      │◄──►│  Node N      │   ...
│  (MASTER,    │    │  (BACKUP,    │    │  (BACKUP,    │
│   prio 150)  │    │   prio 140)  │    │   prio 130)  │
│  + FTL       │    │  + FTL       │    │  + FTL       │
│  + Keepalived│    │  + Keepalived│    │  + Keepalived│
└──────┬───────┘    └──────┬───────┘    └──────┬───────┘
       │                   │                   │
       │                   ▼                   │
       │          ┌──────────────┐             │
       └─────────►│   Monitor    │◄────────────┘
                   │   Server     │
                   │              │
                   │  + FastAPI   │
                   │  + SQLite    │
                   │  + Dashboard │
                   └──────────────┘
```

A minimal deployment still works with exactly 2 nodes (node 1 + node 2) - N-node is opt-in via
the number you give the setup wizard, not a requirement.

### How It Works

1. **Keepalived (VRRP)** - Runs on every node, manages VIP assignment across the whole ring
2. **Health Checks** - Monitors each node's Pi-hole FTL service every 2 seconds
3. **Automatic Failover** - VIP moves to the next highest-priority healthy node (< 3s)
4. **Monitor Service** - Polls all configured nodes every 10 seconds, exposes them via the `nodes[]` API
5. **Web Dashboard** - Real-time status, history, and notifications for every node, rendered dynamically

---

## Troubleshooting

### Monitor Issues

**Service won't start:**

```bash
# Check logs
journalctl -u pihole-monitor -n 50

# Verify environment
cat /opt/pihole-monitor/.env

# Test manually
cd /opt/pihole-monitor
source venv/bin/activate
python monitor.py
```

**Dashboard not accessible:**

- Check firewall: `sudo ufw allow 8080/tcp`
- Verify service: `systemctl status pihole-monitor`
- Check binding: `ss -tlnp | grep 8080`

### Keepalived Issues

**VIP not assigned:**

```bash
# Check keepalived status
systemctl status keepalived
journalctl -u keepalived -n 50

# Check VIP
ip addr show | grep <VIP>

# Check VRRP state
tail -f /var/log/keepalived-notify.log
```

**Split-brain (multiple nodes report MASTER):**

- Check network connectivity between all nodes
- Verify interface name in `/etc/keepalived/keepalived.conf`
- Check firewall allows VRRP (protocol 112)
- Verify each node has a unique, descending VRRP priority (150, 140, 130, ...)

### Notification Issues

**Notifications not working:**

1. **Test in dashboard** - Settings → Test notification
2. **Check credentials** - Verify tokens/keys are correct
3. **Check logs** - `tail -f /var/log/keepalived-notify.log`
4. **Network access** - Ensure Pi-holes can reach notification services

---

## Security Considerations

- **Dashboard Login** - Password login (scrypt hash, HttpOnly `SameSite=Strict`
  session cookie, 5 attempts per 5 minutes). Scripts and `pisen` use the API key
- **Restricted Monitor Key** - The monitor gets its own SSH key. Each Pi-hole only
  accepts it from the monitor's IP and only for one command
  (`/usr/local/bin/sentinel-monitor-cmd set-dhcp true|false`). The installer's
  own key, which has full access, never leaves the installer machine
- **Node-to-Node Sync Keys** - Accepted only from the other node's IP, without
  port, agent or X11 forwarding
- **Pi-hole Passwords** - Stored in `.env` files (chmod 600)
- **SSH Keys** - Ed25519 keys generated automatically
- **VRRP Auth** - Keepalived uses password authentication
- **File Permissions** - Secrets stored with restrictive permissions (600)
- **Private Deployment Staging** - Sensitive deployment files use unique,
  per-run private directories and are removed after deployment
- **Network Security** - Deploy on trusted network (isolated VLAN recommended)

**Best Practices:**

- Use strong Pi-hole passwords (16+ characters)
- Restrict dashboard access (firewall rules)
- Set `BIND_HOST=127.0.0.1` when the dashboard is only accessed through a
  reverse proxy
- Regular system updates (`apt update && apt upgrade`)
- Monitor logs weekly
- Backup configurations

---

## HTTPS / Reverse Proxy

Running the dashboard behind HTTPS is recommended for remote/admin access.

### Nginx Example

```nginx
server {
   listen 443 ssl http2;
   server_name sentinel.example.lan;

   ssl_certificate /etc/letsencrypt/live/sentinel.example.lan/fullchain.pem;
   ssl_certificate_key /etc/letsencrypt/live/sentinel.example.lan/privkey.pem;

   location / {
      proxy_pass http://127.0.0.1:8080;
      proxy_set_header Host $host;
      proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
      proxy_set_header X-Forwarded-Proto $scheme;
   }
}
```

### Caddy Example

```caddy
sentinel.example.lan {
   reverse_proxy 127.0.0.1:8080 {
      header_up X-Forwarded-For {remote_host}
      header_up X-Forwarded-Proto {scheme}
   }
}
```

### Important: Proxy Header Trust

By default, Pi-hole Sentinel ignores `X-Forwarded-For` to prevent spoofing.
If you run behind a trusted reverse proxy, set this in monitor `.env`:

```bash
TRUST_PROXY_HEADERS=true
```

Only enable this when requests are guaranteed to come through your own proxy.
For a reverse-proxy-only deployment, also set `BIND_HOST=127.0.0.1` so the
dashboard is not directly reachable on the network.

---

## Contributing

Contributions welcome! Please:

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Run tests: `make test` (unit) and `make docker-integration` (integration)
5. Submit a pull request

**See:** [Development Guide](docs/development/README.md) for dev environment setup.

---

## License

This project is licensed under the **GNU General Public License v3.0 (GPLv3)** - see the [LICENSE](LICENSE) file for details.

---

## Acknowledgments

- **Pi-hole Team** - For the amazing DNS/ad-blocking software
- **Keepalived** - For robust VRRP implementation
- **Community** - For feedback, testing, and contributions

---

<div align="center">

**Made with ❤️ by [JBakers](https://github.com/JBakers)**

[⬆ Back to Top](#pi-hole-sentinel)

</div>
