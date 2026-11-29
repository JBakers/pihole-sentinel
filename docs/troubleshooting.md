# Troubleshooting

Start with the dashboard: it shows which check fails on which node, and the
**Recent System Events** list usually says why. For the commands below, see
also [Daily operations](usage/operations.md).

## The dashboard does not open

```bash
systemctl status pihole-monitor
journalctl -u pihole-monitor -n 50
ss -tlnp | grep 8080
```

- Is a firewall blocking port 8080? With ufw: `sudo ufw allow 8080/tcp`.
- Is `BIND_HOST=127.0.0.1` set in `/opt/pihole-monitor/.env`? Then the
  dashboard is only reachable through a reverse proxy on the monitor itself.
- Forgot the password? Set a new one:

  ```bash
  sudo /opt/pihole-monitor/venv/bin/python /opt/pihole-monitor/monitor.py --set-password
  sudo systemctl restart pihole-monitor
  ```

## A node shows "FTL" in red but Pi-hole works

The monitor logs in to the Pi-hole API with the password in
`/opt/pihole-monitor/.env`. Look in the monitor log:

- `Pi-hole API login refused ... wrong password` means the password in `.env`
  is wrong. Fix `PIHOLE_N_PASSWORD` and restart the monitor, or run the
  installer again.
- `Pi-hole API login failed ... (HTTP ...)` means the API did not answer. Check
  `systemctl status pihole-FTL` on that node.

## No node has the virtual IP, or more than one

```bash
systemctl status keepalived
journalctl -u keepalived -n 50
ip addr show | grep <VIP>
```

- The nodes must reach each other with VRRP (IP protocol 112, multicast
  224.0.0.18). Allow it in any firewall between them.
- The interface name in `/etc/keepalived/keepalived.conf` must be right for
  each node (for example `eth0` or `ens18`).
- All nodes need the same `virtual_router_id` and password, and a different
  priority (150, 140, 130, ...).
- Is there another keepalived or VRRP setup on the same network with the same
  router ID (51 by default)? Two VRRP groups with the same ID disturb each
  other. Run the installer again and choose a free **VRRP router ID** (1 to 255).

## "Host key verification failed" or "host key has CHANGED"

Sentinel checks SSH host keys strictly. A changed key usually means the machine
was reinstalled, but it can also mean the connection is being intercepted.

1. On the machine itself, show its key:
   `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`.
2. Run the installer again. It shows the fingerprint it sees. When the two
   match, remove the old key with the `ssh-keygen -R` command the installer
   prints, and run the installer once more to confirm the new key.

The monitor logs `its host key is unknown or changed` when it is refused; a
reinstall with the installer gives it the new verified key.

## Failover does not happen

- Stopping FTL only moves the virtual IP after about 30 seconds. That is on
  purpose; see [Architecture](reference/architecture.md#failover-with-vrrp).
- `tail -f /var/log/keepalived-notify.log` on the nodes shows every state
  change.

## DHCP does not move with the virtual IP

```bash
tail -20 /var/log/keepalived-notify.log
ss -ulnp | grep :67
```

- In DNS-only mode (`DHCP_MODE=disabled`) DHCP is never switched, by design.
- The dashboard warns when DHCP runs on more than one node, or on a node
  without the virtual IP. The monitor then sets `DHCP_ENABLED` on every node
  again (every 5 minutes while that fails). Check that the monitor can reach
  the nodes over SSH.
- When Pi-hole does not start listening on port 67 after DHCP is turned on,
  the DHCP script restarts FTL by itself. If the log still says "port 67 not
  yet bound after 25s", check `systemctl status pihole-FTL` on that node.

## Notifications do not arrive

1. Use the **Test** button for that service in Settings.
2. Check the token, key or URL.
3. Check that the monitor can reach the internet:
   `journalctl -u pihole-monitor | grep -i notif`.
4. Is snooze on? Settings shows it at the top of the snooze section.

## Config sync fails

```bash
pisen sync
journalctl -u pihole-sync -n 50
```

Node 1 must reach every other node over SSH as root. Each node is synced on its
own, so one unreachable node does not stop the rest. See
[Configuration sync](maintenance/sync.md).

## Still stuck?

Open an issue on [GitHub](https://github.com/JBakers/pihole-sentinel/issues)
with the output of `pisen health` and the relevant log lines. Remove passwords
and IP addresses you don't want to share.
