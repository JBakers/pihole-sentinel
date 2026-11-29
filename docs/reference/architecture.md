# Architecture

This page explains how Pi-hole Sentinel keeps DNS (and optionally DHCP)
available, and what runs where.

## Components

```
              VIP (VRRP, priority 150 ► 140 ► 130 ► ...)
┌──────────────┐    ┌──────────────┐    ┌──────────────┐
│  Pi-hole     │    │  Pi-hole     │    │  Pi-hole     │
│  node 1      │◄──►│  node 2      │◄──►│  node N      │   ...
│  priority 150│    │  priority 140│    │  priority 130│
│  + FTL       │    │  + FTL       │    │  + FTL       │
│  + keepalived│    │  + keepalived│    │  + keepalived│
└──────┬───────┘    └──────┬───────┘    └──────┬───────┘
       │                   │                   │
       │                   ▼                   │
       │          ┌──────────────┐             │
       └─────────►│   Monitor    │◄────────────┘
                  │  + FastAPI   │
                  │  + SQLite    │
                  │  + dashboard │
                  └──────────────┘
```

| Where         | What                                                                                   |
| ------------- | -------------------------------------------------------------------------------------- |
| Every Pi-hole | keepalived, health-check scripts, the DHCP switch script, the node updater, `pisen`    |
| Node 1        | Optionally the config sync script and its systemd timer                                 |
| Monitor       | The FastAPI service `pihole-monitor`, its SQLite database, the dashboard and updater   |

The monitor can run on its own machine (recommended, so it sees failures from
the outside) or on one of the Pi-holes.

## Failover with VRRP

Keepalived runs on every node and speaks VRRP with the other nodes. The node
with the highest effective priority holds the virtual IP (VIP). Node 1 starts
at priority 150 and every next node is 10 lower (140, 130, ...), so when a
node fails the VIP moves to the next healthy node in line.

Two health checks run on each node every 5 seconds:

| Check                      | Fails when                                    | Effect               |
| -------------------------- | --------------------------------------------- | -------------------- |
| `check_pihole_service.sh`  | Pi-hole FTL is not running or not answering   | priority -60         |
| `check_dhcp_service.sh`    | DHCP should run on this node but does not     | priority -40         |

What this means in practice:

- **A node goes down completely** (power, network): the other nodes stop
  hearing its VRRP adverts and take over within about 3 seconds.
- **Only Pi-hole FTL stops**: the FTL check must fail 5 times in a row before
  the priority drops, so the VIP moves after about 25 to 30 seconds. This
  avoids failovers during short FTL restarts, such as a gravity update.
- **The node recovers**: its priority returns and it takes the VIP back
  (preemption), so node 1 is the normal home of the VIP.

### DHCP failover

When Pi-hole runs DHCP, only the node that holds the VIP may hand out leases.
`keepalived_notify.sh` runs on every state change and calls `dhcp_control.sh`:

- **MASTER**: enable DHCP in Pi-hole and send a gratuitous ARP for the VIP.
- **BACKUP** or **FAULT**: disable DHCP.

On every node it also makes sure that Pi-hole's DHCP server hands out the
virtual IP as DNS server, instead of the node's own IP. It does this with two
lines in Pi-hole's `misc.dnsmasq_lines`, a marker comment and
`dhcp-option=option:dns-server,<VIP>`, and never changes other lines there.

The monitor sets `DHCP_ENABLED` in `/etc/keepalived/.env` on every node, over
its restricted SSH key, so the nodes know whether DHCP failover is wanted. With
`DHCP_MODE=disabled` (DNS-only, for example when your router does DHCP) the
nodes never change Pi-hole's DHCP settings and the dashboard hides all DHCP
information.

## The monitor

The monitor is a FastAPI service (`/opt/pihole-monitor/monitor.py`, running as
the unprivileged user `pihole-monitor`). Every 10 seconds it checks each node:

| Check     | How                                                                  |
| --------- | -------------------------------------------------------------------- |
| Online    | TCP connection to the node                                           |
| Pi-hole   | Login to the Pi-hole v6 API and read `/api/stats/summary`            |
| DNS       | A `dig` query against the node, including the response time         |
| DHCP      | Pi-hole's DHCP setting through the API (unless DNS-only)             |
| VIP       | Which node's MAC address answers for the VIP in the ARP table       |

It stores every poll and every event in SQLite (30 and 90 days by default),
detects failovers and faults, and sends notifications. Short interruptions are
debounced, so a quick FTL restart does not cause an alert.

The dashboard is a static page served by the same service. It reads
`/api/status`, `/api/history` and `/api/events`. See the
[API reference](../api/README.md).

## Updates and sync

- **One-click updates** are described in [Updating](../maintenance/updating.md).
- **Config sync** is described in [Configuration sync](../maintenance/sync.md).
