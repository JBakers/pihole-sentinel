# Pi-hole Sentinel - Quick Start Guide

## Prerequisites

Before you begin, make sure you have:

- 2 or more working Pi-holes (Pi-hole v6.0+, Debian 11+ or Ubuntu 20.04+, static IPs)
- SSH access as root, or as a user with sudo, to all servers
- The Pi-hole web interface passwords
- A free IP address in the same subnet for the virtual IP (VIP)
- (Optional, recommended) A separate Debian/Ubuntu machine for the monitor

Your Pi-holes can already be in use. The installer adds Sentinel next to your
existing Pi-hole setup and does not change your blocklists or DNS settings.
If you already sync your Pi-holes with another tool, see
[Configuration sync](../maintenance/sync.md#using-nebula-sync-instead).

---

## Installation

### Step 1: Download Pi-hole Sentinel

On your **local machine** or **monitor server**:

```bash
curl -fL --show-error -o pihole-sentinel.tar.gz https://github.com/JBakers/pihole-sentinel/releases/latest/download/pihole-sentinel.tar.gz
tar -xzf pihole-sentinel.tar.gz
cd pihole-sentinel/
```

> **Developers:** use `git clone https://github.com/JBakers/pihole-sentinel.git` to get the full repository including tests and tooling.

### Step 2: Run Setup Script

```bash
sudo python3 install.py
```

The script will interactively ask for:

#### Network Configuration

The installer asks for the network interface, the number of Pi-hole nodes
(2 or more), the IP address of each node, the virtual IP and your gateway. It
can detect your IP range, so you often only type the last number of each
address.

```
Network interface name [eth0]: eth0
Number of Pi-hole nodes [2]: 2
Pi-Hole Node 1 IP: 10.10.100.10
Pi-Hole Node 2 IP: 10.10.100.20
Virtual IP (VIP): 10.10.100.2
Network gateway IP: 10.10.100.1
VRRP router ID [51]:
```

Keep the default VRRP router ID unless another keepalived or VRRP setup on your
network already uses 51. Every VRRP group on a network needs its own ID.

#### DHCP Configuration

```
Do you use DHCP on your Pi-holes? (Y/n): y
```

Answer **n** when DHCP runs elsewhere (for example on your router). Sentinel
then runs as DNS-only HA: keepalived gets `DHCP_ENABLED=false` and the monitor
gets `DHCP_MODE=disabled`, so it skips all DHCP checks and warnings.

#### Monitor Server

```
Run monitor on separate server? [y/N]: y
Monitor server IP: 10.10.100.30
```

#### SSH host keys

Before it sends any password, the installer shows the SSH host key fingerprint
of every machine and asks you to confirm it:

```
New host: 10.10.100.10:22
It presents these SSH host keys:
  ssh-ed25519            SHA256:Nd6Bs/cSjKiIthwsJJDZ7lPNN8tvpb/zQtgYh4VayhI
Do the fingerprints match? (yes/no): yes
```

Compare it with the output of `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`
on that machine. Machines you already trust in `~/.ssh/known_hosts` are not
asked again.

#### SSH & Passwords (one-time)

```
SSH user [root]: root
SSH port [22]: 22
SSH password for root@10.10.100.10: ********
SSH password for root@10.10.100.20: ********
SSH password for root@10.10.100.30: ********
Pi-Hole Node 1 web password: ********
Pi-Hole Node 2 web password: ********
```

### Step 3: Deploy

Select the deployment option:

```
Choose deployment mode:
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
1. Full deploy via SSH (recommended — deploys everything to all servers)
2. Generate configuration files only (manual deployment)
3. Advanced: deploy single component (monitor/primary/secondary only)
4. Uninstall Pi-hole Sentinel from all servers
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Enter your choice (1-4): 1
```

The setup script will **automatically**:

- Generate and distribute SSH keys
- Install dependencies on all servers
- Configure keepalived on every Pi-hole
- Deploy the monitor service with dashboard
- Ask for a dashboard password (stored as a scrypt hash) and generate an API key for scripts
- Start all services
- Configure timezone and NTP
- Clean up sensitive files

**Wait until you see:**

```
┌─────────────────────────────────────────────────────┐
│         DEPLOYMENT COMPLETED SUCCESSFULLY!           │
└─────────────────────────────────────────────────────┘

All services deployed and started successfully!
You can now access the dashboard at: http://10.10.100.30:8080
```

Log in with the dashboard password you chose during setup.

### Step 4: Point your network at the virtual IP

Your devices only benefit from failover when they use the virtual IP as their
DNS server.

**Your router does DHCP (DNS-only mode).** In the router's DHCP settings, set
the DNS server to the virtual IP (`10.10.100.2` in this example). Devices pick
it up when they renew their lease, or after a reconnect.

**Pi-hole does DHCP.** Nothing to do. Pi-hole's DHCP server normally hands
out the node's own IP as DNS server. With DHCP failover on, Sentinel adds this
to `misc.dnsmasq_lines` on every node, so clients get the virtual IP instead:

```
# pihole-sentinel: hand out the virtual IP as DNS server
dhcp-option=option:dns-server,10.10.100.2
```

Devices pick up the new DNS server when they renew their DHCP lease. The
uninstaller removes these two lines again.

> Avoid putting a public DNS server (such as 1.1.1.1) next to the virtual IP.
> Many devices use both at random, and then ads and trackers get through.

---

## Verification

### Check Services

```bash
# Monitor service
ssh root@10.10.100.30 systemctl status pihole-monitor

# Keepalived on every Pi-hole
ssh root@10.10.100.10 systemctl status keepalived
ssh root@10.10.100.20 systemctl status keepalived
```

All services should show **active (running)**.

### Open Dashboard

Open in your browser: `http://10.10.100.30:8080`

The dashboard shows the live status of every Pi-hole, which node holds the
VIP, DHCP status (unless DNS-only) and the event history.

### VIP Check

```bash
# Check which Pi-hole has the VIP
ssh root@10.10.100.10 "ip addr show | grep 10.10.100.2"
ssh root@10.10.100.20 "ip addr show | grep 10.10.100.2"
```

The VIP should be visible on exactly one Pi-hole (the MASTER).

### Failover Test

```bash
# Stop FTL on the MASTER (the one with VIP)
ssh root@10.10.100.10 systemctl stop pihole-FTL

# Watch the dashboard — within ~30 seconds:
# - The next node becomes MASTER
# - The VIP moves to that node
# - DHCP moves along (if enabled)

# Restore
ssh root@10.10.100.10 systemctl start pihole-FTL

# Node 1 takes the VIP back within ~30 seconds
```

---

## Next steps

- **[Notifications](../usage/notifications.md)** — get a message on failover
- **[Daily operations](../usage/operations.md)** — logs, checks and sync control
- **[Troubleshooting](../troubleshooting.md)** — when something does not work
- **[Security](../reference/security.md)** — HTTPS and the security model
- **[CLI tool](../usage/cli-tool.md)** and **[API](../api/README.md)**
