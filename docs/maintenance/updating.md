# Updating Pi-hole Sentinel

Since 0.30.0 the dashboard can update the monitor and every Pi-hole node with
one button. This page explains how that works, what it changes and how to go
back.

## One-click update

When a new release is out, the green banner at the top of the dashboard shows
**Update all**. Click it and confirm. The
banner then shows the progress of every node and of the monitor.

What happens:

1. The monitor downloads the release and checks it (see
   [Security](#security)). If the check fails, nothing is changed anywhere.
2. Every node reports its version, whether it holds the VIP and whether it is
   healthy. If a node cannot be reached or is unhealthy, the update stops
   before anything is changed.
3. The nodes are updated **one at a time**: first the nodes without the VIP,
   the node with the VIP last. Each node downloads and checks the release
   itself, replaces only the Sentinel scripts and runs its health check. After
   each node the monitor waits 20 seconds, checks the node again and checks
   that some node still holds the VIP. The first problem stops the update.
4. The monitor updates itself last and restarts. You stay logged in (since
   0.31.0 sessions survive a restart). If the new monitor does not come
   up within 90 seconds, the previous version is restored.

What is updated:

| Where   | Files                                                                                      |
| ------- | ------------------------------------------------------------------------------------------ |
| Nodes   | `/usr/local/bin/`: `check_pihole_service.sh`, `check_dhcp_service.sh`, `dhcp_control.sh`,  |
|         | `keepalived_notify.sh`, `sentinel-monitor-cmd`, `sentinel-update`, `pisen`, and            |
|         | `sync-pihole-config.sh` on the node that runs the sync                                     |
| Monitor | `/opt/pihole-monitor/`: `monitor.py`, the HTML pages, `VERSION`; Python packages when     |
|         | `requirements.txt` changed; the systemd units and the updater itself                       |

What is **not** touched: `/etc/keepalived/keepalived.conf`,
`/etc/keepalived/.env`, `/etc/pihole-sentinel/sync.conf`, the monitor `.env`,
notification settings and the database. Keepalived is not restarted, so the
VIP stays where it is. Pi-hole itself and the operating system are not updated.

## Rolling back

After an update (successful or not) the banner offers **Roll back**. Every node
and the monitor go back to the files they had before the last update, the node
with the VIP last. On a node you can also run:

```bash
sudo sentinel-update status
sudo sentinel-update rollback
```

## Security

The monitor runs as the unprivileged user `pihole-monitor`, and its SSH key is
restricted on every node. One-click updates keep it that way:

- Only a logged-in dashboard session can start an update, and only from the
  dashboard itself (same-origin check). The API key cannot start updates.
- The dashboard only writes a small request file
  (`/opt/pihole-monitor/update/request`). A root service
  (`pihole-sentinel-update`, started by a systemd path unit) validates it and
  does the work.
- Every release carries `SHA256SUMS` and a minisign signature
  (`SHA256SUMS.minisig`). The monitor and every node only install a release
  whose signature matches the public key in
  `/etc/pihole-sentinel/release-signing.pub` and whose signed comment names
  exactly that version. Downgrades are refused (going back is only possible
  with the saved backup).
- The monitor never sends files or commands to the nodes. Its restricted key
  allows only `set-dhcp true|false`, `update X.Y.Z`, `update-status` and
  `update-rollback`; each node downloads and verifies the release itself.

Trade-offs, documented on purpose:

- Since 0.31.0 the password is not asked again before an update, and a login
  lasts 90 days. Anyone who can use a logged-in browser can start an update,
  but only to a newer, correctly signed release (or back to the saved
  backup). Log out on shared devices, or set `SESSION_TTL_DAYS` lower.

- The release signing key is stored as the GitHub Actions secret
  `MINISIGN_SECRET_KEY`. Whoever controls the repository and its secrets can
  sign a release. The signature protects against tampered downloads and
  against a compromised monitor, not against a compromised GitHub account.
- Python packages for the monitor come from PyPI through `pip`, which is not
  covered by the release signature.
- The nodes and the monitor need HTTPS access to `github.com` (and
  `objects.githubusercontent.com`) to download releases.

## First time: enable one-click updates

Versions before 0.30.0 have no updater. Install 0.30.0 or newer once with the
installer (see [Manual upgrade](#manual-upgrade-with-the-installer)). The
installer then:

- installs `minisign` on the monitor and on every node
- installs `/usr/local/bin/sentinel-update` and the signing key on every node,
  and extends the restricted key's sudo rule for non-root SSH users
- installs the updater service and path unit on the monitor

From then on every newer release can be installed with the button.

## Manual upgrade with the installer

You can always upgrade by running the installer of the new release, for
example from a version before 0.30.0 or when the dashboard cannot reach GitHub.
`/opt/pihole-monitor` is not a git checkout, so `git pull` there does not work.

```bash
curl -fL --show-error -o pihole-sentinel.tar.gz https://github.com/JBakers/pihole-sentinel/releases/latest/download/pihole-sentinel.tar.gz
tar -xzf pihole-sentinel.tar.gz
cd pihole-sentinel/
sudo python3 install.py
# Choose: 1. Full deploy via SSH
```

The installer asks for the SSH and Pi-hole passwords again, but keeps:

- the dashboard password (you can choose to change it) and the API key
- notification settings and the history database
- your choices in `/etc/pihole-sentinel/sync.conf`
  (in DNS-only mode, DHCP lease and DHCP config sync are always turned off)

## For maintainers: signing releases

`.github/workflows/release.yml` signs every release with the secret
`MINISIGN_SECRET_KEY` and checks the result against `keys/release-signing.pub`.
Without the secret the release job fails on purpose.

To create or rotate the key:

```bash
minisign -G -W -p sentinel-release.pub -s sentinel-release.key
```

Store the contents of `sentinel-release.key` as the repository secret
`MINISIGN_SECRET_KEY`, keep an offline backup and delete the local copy.
Commit `sentinel-release.pub` as `keys/release-signing.pub`. After a rotation,
run the installer once on every host so they trust the new key.
