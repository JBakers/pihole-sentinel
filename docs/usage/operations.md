# Daily operations

Most of the time you only need the dashboard at `http://<monitor-ip>:8080`.
This page lists the commands for when you want to look closer. The `pisen`
command is installed on every machine; see the [CLI tool](cli-tool.md).

## Quick checks

```bash
pisen status      # monitor and keepalived services
pisen vip         # which node holds the virtual IP
pisen health      # full health check of all components
```

The **System Commands** panel at the bottom of the dashboard runs the same
kind of checks from your browser: service status, logs, VIP check and recent
events.

## Services and logs

On the monitor:

```bash
systemctl status pihole-monitor
journalctl -u pihole-monitor -f
```

On a Pi-hole:

```bash
systemctl status keepalived
journalctl -u keepalived -f
tail -f /var/log/keepalived-notify.log   # state changes and DHCP switching
```

## Test a failover

Do this once after installing, and again after big changes.

1. Open the dashboard and see which node is **MASTER**.
2. On that node, stop Pi-hole:

   ```bash
   sudo systemctl stop pihole-FTL
   ```

3. Within about 30 seconds the next node becomes MASTER and takes the virtual
   IP. The dashboard logs the failover and, if set up, you get a notification.
   DNS through the virtual IP keeps working: `dig @<VIP> example.com`.
4. Start Pi-hole again:

   ```bash
   sudo systemctl start pihole-FTL
   ```

   The node takes the virtual IP back and you get a recovery notification.

`pisen test` walks you through the same steps.

## Config sync

When you enabled config sync during setup, a systemd timer on node 1 copies
its configuration to the other nodes (every 10 minutes by default). See
[Configuration sync](../maintenance/sync.md) for what is copied.

```bash
pisen sync                                   # status, settings and last run
sudo systemctl start pihole-sync.service     # sync now
sudo systemctl stop pihole-sync.timer        # pause until the next reboot
sudo systemctl disable --now pihole-sync.timer   # stop for good
sudo systemctl enable --now pihole-sync.timer    # turn back on
```

## Monitor settings

The monitor reads `/opt/pihole-monitor/.env`. Restart it after a change with
`sudo systemctl restart pihole-monitor`. Useful settings:

| Setting                  | Default | Meaning                                                    |
| ------------------------ | ------- | ---------------------------------------------------------- |
| `CHECK_INTERVAL`         | `10`    | Seconds between checks                                     |
| `DHCP_MODE`              | `auto`  | `disabled` for DNS-only (DHCP runs elsewhere)               |
| `DNS_LATENCY_WARN_MS`    | `500`   | DNS response time that counts as slow                      |
| `RETENTION_DAYS_HISTORY` | `30`    | Days of status history to keep                             |
| `RETENTION_DAYS_EVENTS`  | `90`    | Days of events to keep                                     |
| `SESSION_TTL_DAYS`       | `90`    | How long a browser stays logged in                         |
| `BIND_HOST`, `BIND_PORT` | `0.0.0.0`, `8080` | Address and port of the dashboard                |
| `TRUST_PROXY_HEADERS`    | `false` | See [Security](../reference/security.md#https-with-a-reverse-proxy) |

The full list with comments is in `dashboard/.env.example`.
