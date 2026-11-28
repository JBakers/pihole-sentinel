# Pi-hole Sentinel Documentation

**Latest version:** `0.31.0` — **Last Updated:** 2026-11-28

> [!WARNING]
> **Beta Software:** Pi-hole Sentinel is in active development. While stable enough for testing, expect potential breaking changes before v1.0.0. See [main README](../README.md) for details.

---

## 📚 Documentation Index

### 🚀 Installation

- **[Quick Start Guide](installation/quick-start.md)** - Fast deployment with defaults
- **[Existing Pi-hole Setup](installation/existing-setup.md)** - Add HA to existing Pi-holes
- **System Requirements** — See [main README](../README.md#system-requirements)

### 📊 Usage

- **[CLI Tool](usage/cli-tool.md)** - Command-line interface usage
- **[API Documentation](api/README.md)** - REST API reference
- **Notifications** — See [main README](../README.md#notifications)

### ⚙️ Configuration

- **[HTTPS / Reverse Proxy](../README.md#https--reverse-proxy)** - Nginx/Caddy setup and proxy header guidance

### 🔧 Maintenance

- **[Configuration Sync](maintenance/sync.md)** - Keep Pi-holes synchronized
- **[Updating](maintenance/updating.md)** - One-click updates, rollback and release signing
- **Updating** — See [main README](../README.md#upgrading)
- **Uninstalling** — See [main README](../README.md#uninstalling)

### 🔍 Troubleshooting

- **[Common Issues](../CLAUDE.md#common-pitfalls)** - Most frequent problems and solutions
- **Failover Problems** — See [main README](../README.md#troubleshooting)

### 👨‍💻 Development

- **[Development Guide](development/README.md)** - Setup dev environment
- **[Testing Guide](development/testing.md)** - Unified testing guide (manual + automated + coverage plan)
- **[Release Test Report](development/release-test-report-template.md)** - Release sign-off template
- **[Container Architecture PoC](development/container-architecture-poc.md)** - Archived v2 design work
- **[Contributing](../README.md#contributing)** - How to contribute

---

## 🗺️ Documentation Map

```
docs/
├── README.md (you are here)
├── installation/
│   ├── quick-start.md
│   └── existing-setup.md
├── maintenance/
│   ├── sync.md
│   └── updating.md
├── development/
│   ├── README.md
│   ├── testing.md
│   ├── release-test-report-template.md
│   └── container-architecture-poc.md
├── usage/
│   └── cli-tool.md
└── api/
    └── README.md
```

---

## 📖 Quick Links

| Resource                                             | Description                      |
| ---------------------------------------------------- | -------------------------------- |
| [Main README](../README.md)                          | Project overview and quick start |
| [Changelog](../CHANGELOG.md)                         | Version history                  |
| [License](../LICENSE)                                | GPLv3 License                    |
| [GitHub](https://github.com/JBakers/pihole-sentinel) | Source code and issues           |

---

**Maintained by:** [JBakers](https://github.com/JBakers)
