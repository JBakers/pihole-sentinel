# Configuration sync

A failover only helps if the other Pi-holes block the same things. Config sync
copies the configuration of node 1 to every other node, so you only have to
change settings in one place.

Sync is optional. The installer asks about it. Skip it if you already use
another sync tool such as nebula-sync (see [below](#using-nebula-sync-instead)).

## How it works

- A systemd timer on node 1 runs `/usr/local/bin/sync-pihole-config.sh --auto`,
  every 10 minutes by default.
- Node 1 pushes its configuration to every other node over SSH (star topology).
  Each node is synced on its own, so one unreachable node does not stop the rest.
- Before changing a node, the script makes a backup on it in
  `/root/pihole-sync-backup/` (the last 3 are kept).
- Pi-hole on the receiving node is stopped during the copy and started again
  afterwards. This does not cause a failover; see
  [Architecture](../reference/architecture.md#failover-with-vrrp).

**Always make changes on node 1.** Changes made on another node are overwritten
at the next sync.

## What is copied

| Item                                                        | Setting in `sync.conf`   | Default |
| ----------------------------------------------------------- | ------------------------ | ------- |
| Gravity database: blocklists, allow/deny lists, regex, groups, clients | `SYNC_GRAVITY` | on |
| Custom DNS records                                          | `SYNC_CUSTOM_DNS`        | on      |
| CNAME records                                               | `SYNC_CNAME`             | on      |
| DHCP leases                                                 | `SYNC_DHCP_LEASES`       | on      |
| DHCP settings from `pihole.toml` (range, router, static leases) | `SYNC_CONFIG_DHCP`   | on      |
| DNS settings from `pihole.toml` (local records, options)    | `SYNC_CONFIG_DNS`        | on      |

In DNS-only mode the installer always turns off the two DHCP items.

These values are never copied, so each node keeps its own:

- the web interface password (`pwhash`)
- whether DHCP is active (keepalived decides that)
- the upstream DNS servers (unless `SYNC_CONFIG_DNS_EXCLUDE_UPSTREAMS=false`)
- the DNS listening mode, the web domain and the TLS certificate
- query logs and statistics

## Settings

The settings are in `/etc/pihole-sentinel/sync.conf` on node 1 (mode 600). A
reinstall keeps your choices. Other settings:

| Setting                             | Default | Meaning                                              |
| ----------------------------------- | ------- | ---------------------------------------------------- |
| `SYNC_PEER_IPS`                     |         | The nodes to sync to, separated by spaces            |
| `SYNC_INTERVAL_MINUTES`             | `10`    | The interval the installer set up (for reference)    |
| `SYNC_CONFIG_DHCP_EXCLUDE_ACTIVE`   | `true`  | Keep each node's own DHCP on/off state               |
| `SYNC_CONFIG_DNS_EXCLUDE_UPSTREAMS` | `true`  | Keep each node's own upstream DNS servers            |
| `SYNC_RESTART_FTL`                  | `true`  | Stop and start Pi-hole on the receiving node         |
| `SYNC_MAX_BACKUPS`                  | `3`     | How many backups to keep on each node (1 to 100)     |

To change the interval, run the installer again, or edit `OnCalendar` in
`/etc/systemd/system/pihole-sync.timer` and run `systemctl daemon-reload`.

## Commands

```bash
pisen sync                                         # status, settings and last run
sudo systemctl start pihole-sync.service           # sync now
sudo /usr/local/bin/sync-pihole-config.sh --diff   # show differences, change nothing
journalctl -u pihole-sync -n 50                    # log of the last runs
systemctl list-timers pihole-sync.timer            # next planned run
sudo systemctl disable --now pihole-sync.timer     # turn sync off
sudo systemctl enable --now pihole-sync.timer      # turn sync on again
```

## Restoring a backup

Every node keeps its last backups in `/root/pihole-sync-backup/` as
`pihole-backup-<date>-<time>.tar.gz`. To restore one by hand:

```bash
sudo systemctl stop pihole-FTL
sudo tar -xzf /root/pihole-sync-backup/pihole-backup-YYYYMMDD-HHMMSS.tar.gz -C /
sudo systemctl start pihole-FTL
```

Turn the sync timer off first, or the next sync overwrites the restored files.

## Using nebula-sync instead

Pi-hole Sentinel works next to [nebula-sync](https://github.com/lovelaze/nebula-sync)
or a similar tool. Answer **no** to config sync in the installer. If Pi-hole
runs DHCP with failover, make sure the other tool does not copy the DHCP
`active` flag, because keepalived switches that per node. For nebula-sync:

```yaml
SYNC_CONFIG_DHCP=true
SYNC_CONFIG_DHCP_EXCLUDE=active
```

## Troubleshooting

- **Sync fails to connect:** node 1 must reach every other node over SSH as
  root with the sync key. Test with `sudo ssh root@<node-ip> true` on node 1.
  Running the installer again sets up the keys again.
- **A node does not start after a sync:** look at `journalctl -u pihole-FTL` on
  that node and restore the last backup (above).
- **Nodes block different things:** a change was probably made on another node
  than node 1. Make it on node 1 and sync now.
