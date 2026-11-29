<div align="center">

<img src="logo.svg" alt="Pi-hole Sentinel logo" width="160"/>

# Pi-hole Sentinel

**High availability for Pi-hole. When one Pi-hole goes down, your network keeps working.**

[![Release](https://img.shields.io/github/v/release/JBakers/pihole-sentinel?include_prereleases&label=release&color=blue)](https://github.com/JBakers/pihole-sentinel/releases)
[![License](https://img.shields.io/badge/license-GPLv3-blue.svg)](LICENSE)
[![Pi-hole](https://img.shields.io/badge/Pi--hole-v6-96060C)](https://pi-hole.net)

[Quick start](#quick-start) • [Documentation](docs/README.md) • [Changelog](CHANGELOG.md)

</div>

---

## Why Pi-hole Sentinel?

Pi-hole is your network's DNS server. If it stops, every device in the house
loses the internet, even though your connection is fine. A second Pi-hole only
helps if your devices actually switch to it, and most of them don't do that
well.

Pi-hole Sentinel gives your Pi-holes **one shared IP address**. Your devices
use that address for DNS. When the Pi-hole that holds it fails, another one
takes the address over automatically. Nobody notices, and nothing on your
devices has to change.

<p align="center">
  <img src="docs/images/dashboard.png" alt="The Pi-hole Sentinel dashboard with three nodes" width="860"/>
</p>

## Features

- **Automatic failover.** Two or more Pi-holes share a virtual IP (VRRP via
  keepalived). If a node goes down, the next one takes over within seconds.
- **DHCP failover, or DNS only.** Let Sentinel move Pi-hole's DHCP server along
  with the IP, or keep DHCP on your router and use Sentinel for DNS only.
- **Live dashboard.** See every node, who holds the IP, DNS health and the
  failover history. Works on desktop and mobile, with dark mode.
- **Notifications.** Get a message on Telegram, Discord, Pushover, Ntfy or any
  webhook when a failover happens, and again when it is resolved.
- **One-click updates.** Signed releases, installed node by node with automatic
  rollback, straight from the dashboard.
- **Config sync.** Optionally keep blocklists and settings the same on every
  Pi-hole.

## How it works

```
                 Your devices use one DNS address: the virtual IP
                                    │
            ┌───────────────────────┼───────────────────────┐
            ▼                       ▼                       ▼
     ┌─────────────┐         ┌─────────────┐         ┌─────────────┐
     │  Pi-hole 1  │◄──VRRP─►│  Pi-hole 2  │◄──VRRP─►│  Pi-hole N  │
     │ holds the IP│         │   standby   │         │   standby   │
     └──────┬──────┘         └──────┬──────┘         └──────┬──────┘
            └───────────────────────┼───────────────────────┘
                                    ▼
                          ┌───────────────────┐
                          │ Monitor+dashboard │
                          └───────────────────┘
```

Keepalived runs on every Pi-hole and decides which node holds the virtual IP.
A separate monitor checks all nodes every 10 seconds, keeps the history, shows
the dashboard and sends the notifications. Read more in
[Architecture](docs/reference/architecture.md).

## Quick start

You need two or more Pi-holes (v6, Debian or Ubuntu, static IPs), SSH access to
them, and one free IP address in the same network for the virtual IP. The
monitor can run on its own machine (recommended) or on one of the Pi-holes.

**1. Download the latest release and start the installer:**

```bash
curl -fL --show-error -o pihole-sentinel.tar.gz https://github.com/JBakers/pihole-sentinel/releases/latest/download/pihole-sentinel.tar.gz
tar -xzf pihole-sentinel.tar.gz
cd pihole-sentinel/
sudo python3 install.py
```

**2. Answer the questions.** The installer asks for your nodes, the virtual IP,
whether Pi-hole runs DHCP, and a dashboard password. It then sets up SSH keys,
installs everything on every machine and starts the services.

**3. Open the dashboard** at `http://<monitor-ip>:8080` and log in.

**4. Point your network at the virtual IP.** When your router does DHCP, set
the virtual IP as DNS server there. When Pi-hole does DHCP, Sentinel takes care
of this itself ([details](docs/installation/quick-start.md#step-4-point-your-network-at-the-virtual-ip)).

The full walkthrough, with a failover test, is in the
[Quick start guide](docs/installation/quick-start.md).

## Requirements

| Machine     | Needs                                                                      |
| ----------- | -------------------------------------------------------------------------- |
| Pi-holes    | Pi-hole v6.0+, Debian 11+ or Ubuntu 20.04+, static IP, root or sudo access |
| Monitor     | Any Debian/Ubuntu machine, Python 3.10+, 512 MB RAM, 1 GB disk             |
| Network     | All machines in the same subnet, plus one free IP for the virtual IP       |

The installer installs keepalived and the other packages it needs.

## More information

| Topic                                                    | What you'll find                                              |
| -------------------------------------------------------- | ------------------------------------------------------------- |
| [Quick start guide](docs/installation/quick-start.md)    | Step-by-step install, checks and a failover test               |
| [Daily operations](docs/usage/operations.md)             | Logs, service status, testing failover, controlling sync      |
| [Notifications](docs/usage/notifications.md)             | Setting up Telegram, Discord, Pushover, Ntfy and webhooks      |
| [Configuration sync](docs/maintenance/sync.md)           | Keeping blocklists and settings equal on every Pi-hole         |
| [Updating](docs/maintenance/updating.md)                 | One-click updates, rollback and manual upgrades                |
| [Uninstalling](docs/maintenance/uninstalling.md)         | Removing everything Sentinel installed                         |
| [Troubleshooting](docs/troubleshooting.md)               | Common problems and how to fix them                            |
| [Security](docs/reference/security.md)                   | Security model, HTTPS and reverse proxy setup                  |
| [Architecture](docs/reference/architecture.md)           | How failover, health checks and monitoring work                |
| [CLI tool](docs/usage/cli-tool.md) and [API](docs/api/README.md) | The `pisen` command and the REST API                   |

All documentation is listed in the [documentation index](docs/README.md).
Current development version: `0.34.0`, see the [changelog](CHANGELOG.md).

## Contributing

Bug reports and pull requests are welcome. See
[CONTRIBUTING.md](.github/CONTRIBUTING.md) and the
[development guide](docs/development/README.md). Please report security issues
as described in [SECURITY.md](.github/SECURITY.md).

## License

Pi-hole Sentinel is licensed under the [GNU General Public License v3.0](LICENSE).
It is an independent project and is not affiliated with Pi-hole LLC.

<div align="center">

Made with ❤️ by [JBakers](https://github.com/JBakers)

</div>
