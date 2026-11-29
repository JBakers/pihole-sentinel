# Uninstalling

The uninstaller removes everything Pi-hole Sentinel installed, so a later
install always starts clean. Pi-hole itself stays as it is, except that the
DNS option Sentinel added for DHCP failover (see [below](#what-is-removed)) is
removed again.

## Everything at once

Run the installer from the release folder and choose option 4:

```bash
sudo python3 install.py
# Choose: 4. Uninstall Pi-hole Sentinel from all servers
```

It asks for the same machines and SSH details as an install, then cleans the
monitor first and every node after that. Each machine reports any file it could
not remove.

## One machine

Run this on the machine itself:

```bash
sudo python3 install.py --uninstall
```

The menu also offers to clean one remote machine over SSH.

Useful options:

| Option           | Effect                                                                      |
| ---------------- | --------------------------------------------------------------------------- |
| `--keep-configs` | First copy the settings to `/root/pihole-sentinel-config-<timestamp>/`     |
| `--dry-run`      | Show the exact uninstall script without running it                         |

## What is removed

| Where                     | Removed                                                                          |
| ------------------------- | -------------------------------------------------------------------------------- |
| Monitor                   | The `pihole-monitor` service and user, `/opt/pihole-monitor` (dashboard, history database, notification settings), the updater |
| Pi-holes                  | keepalived config and `.env`, the health-check and DHCP scripts, config sync (script, timer, `sync.conf`, backups), the node updater, logs |
| Pi-hole config on nodes   | Only Sentinel's own two lines in `misc.dnsmasq_lines` (the virtual IP as DHCP DNS server) |
| Pi-holes, `/root/.ssh/known_hosts` | Only the host keys of the other nodes, added for config sync |
| Every machine             | `pisen`, `/etc/pihole-sentinel`, the release signing key, Sentinel's lines in `authorized_keys` |
| The machine you install from | The installer's own SSH keys, its verified host keys (`~/.ssh/pihole_sentinel_known_hosts`) and generated configs |

The `keepalived` package and other system packages stay installed, but
keepalived is stopped and disabled.

## After uninstalling

- The virtual IP is gone. If your devices still use it as DNS server, point
  them back to a Pi-hole's own IP, or install Sentinel again.
- If Pi-hole ran DHCP with failover, check that DHCP is enabled on exactly one
  Pi-hole (Settings → DHCP in the Pi-hole web interface).
