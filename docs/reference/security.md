# Security

Pi-hole Sentinel controls the DNS of your whole network, so it is built to
give every part only the access it needs. This page describes what is
protected and how, and how to put the dashboard behind HTTPS.

To report a vulnerability, see [SECURITY.md](../../.github/SECURITY.md).

## Dashboard and API

- **Login.** The dashboard needs a password. It is stored as a scrypt hash
  (`DASHBOARD_PASSWORD_HASH` in the monitor `.env`), never in plain text. A
  login gives an HttpOnly, `SameSite=Strict` session cookie that lasts
  `SESSION_TTL_DAYS` (90 days by default). Sessions survive a restart; only
  their hashes are stored. Login is limited to 5 attempts per 5 minutes.
- **API key.** Scripts and the `pisen` CLI use the `X-API-Key` header instead.
  The API key can read status and change notification settings, but it cannot
  start an update.
- **Changing the password:**

  ```bash
  sudo /opt/pihole-monitor/venv/bin/python /opt/pihole-monitor/monitor.py --set-password
  sudo systemctl restart pihole-monitor
  ```

- **Headers.** The monitor sends a Content Security Policy and other security
  headers. CORS does not let other websites call the API from a browser.

## SSH keys

The installer uses three kinds of SSH keys, each with a fixed comment so the
uninstaller can find and remove them:

| Key                                       | Lives on                 | Can do                                                    |
| ----------------------------------------- | ------------------------ | --------------------------------------------------------- |
| Installer key (`pihole-sentinel-setup`)   | The machine you install from | Full access, used only while installing or uninstalling |
| Monitor key (`pihole-sentinel-monitor`)   | The monitor              | Only `sentinel-monitor-cmd`, only from the monitor's IP   |
| Sync key (`pihole-sentinel-sync`)         | Node 1                   | Accepted only from node 1's IP, no port/agent/X11 forwarding |

The monitor key is a forced command. On every node it can only run:

- `set-dhcp true|false` (write `DHCP_ENABLED` to `/etc/keepalived/.env`; with
  `true` it also sets the virtual IP as DHCP DNS server)
- `update X.Y.Z`, `update-status` and `update-rollback` (the signed updater)

It cannot copy files or run anything else, so a compromised monitor cannot take
over your Pi-holes. Updates only install releases signed with the project's
release key; see [Updating](../maintenance/updating.md#security).

### Host key verification

Every SSH connection checks the server's host key strictly
(`StrictHostKeyChecking=yes`), so a man-in-the-middle cannot pose as one of
your machines:

- **Installer.** Before it sends any password, the installer shows the host key
  fingerprints of every machine and asks you to confirm them. Check them on the
  machine itself with `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`. Keys
  you already trust in `~/.ssh/known_hosts` are accepted without asking. The
  confirmed keys are stored in `~/.ssh/pihole_sentinel_known_hosts`.
- **Monitor and one-click updater.** They only accept the node keys the
  installer verified, from `/opt/pihole-monitor/.ssh/known_hosts` (owned by
  root, so the monitor service cannot add keys itself).
- **Config sync.** Node 1 gets the verified keys of the other nodes in
  `/root/.ssh/known_hosts`, and the other way around.

A changed host key is refused everywhere. After you reinstall a machine (which
gives it a new host key), run the installer again: it shows the new
fingerprint and the command to remove the old key once you have checked it.

## Secrets on disk

- Pi-hole passwords, the API key and the password hash are in
  `/opt/pihole-monitor/.env` (mode 600, owned by `pihole-monitor`).
- The keepalived VRRP password is in `/etc/keepalived/keepalived.conf` (mode 600).
- Config sync keeps each node's own `pwhash`, upstream DNS servers, listening
  mode, web domain and TLS certificate when it copies `pihole.toml`.
- The installer writes deployment files to private per-run directories and
  removes them after deployment.

## Recommendations

- Put the Pi-holes and the monitor on a network you trust (a separate VLAN is
  even better). VRRP and the dashboard should not be reachable from the internet.
- Use strong Pi-hole passwords and a strong dashboard password.
- Allow port 8080 on the monitor only from your admin devices, or use a
  reverse proxy (below).
- Keep the operating system up to date with `apt update && apt upgrade`.

## HTTPS with a reverse proxy

The monitor speaks plain HTTP on port 8080. For access over HTTPS, put a
reverse proxy in front of it.

### Nginx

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

### Caddy

```caddy
sentinel.example.lan {
   reverse_proxy 127.0.0.1:8080 {
      header_up X-Forwarded-For {remote_host}
      header_up X-Forwarded-Proto {scheme}
   }
}
```

### Settings for the monitor

Add these to `/opt/pihole-monitor/.env` and restart the monitor:

```bash
# Only listen on localhost, so the dashboard is reachable only through the proxy
BIND_HOST=127.0.0.1
# Trust X-Forwarded-For from the proxy (used for the login rate limit)
TRUST_PROXY_HEADERS=true
```

Only set `TRUST_PROXY_HEADERS=true` when every request comes through your own
proxy. Otherwise a client could fake its IP address and get around the login
rate limit.
