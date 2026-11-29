## [0.35.0] - 2026-11-29

### Security

- **SSH host keys are verified (audit item S4).** Until now every SSH
  connection accepted an unknown host key on first contact
  (`StrictHostKeyChecking=accept-new`), and the installer sent SSH passwords
  to those hosts. Someone who could intercept the connection during the
  install could have posed as a node and caught the password.
  - The installer now shows the host key fingerprints of every machine and
    asks you to confirm them, before it sends any password. Keys you already
    trust in `~/.ssh/known_hosts` are accepted without asking. Confirmed keys
    are stored in `~/.ssh/pihole_sentinel_known_hosts`, and every installer
    SSH/SCP call checks against that file with `StrictHostKeyChecking=yes`.
  - A changed host key is refused, with the fingerprint to check and the
    command to remove the old key after a legitimate reinstall.
  - The installer writes the verified node keys to the monitor
    (`/opt/pihole-monitor/.ssh/known_hosts`, root-owned, so the service
    cannot add keys) and to the config sync nodes (`/root/.ssh/known_hosts`),
    instead of letting them accept whatever key answers first.
  - The monitor's DHCP push and the one-click updater now use
    `StrictHostKeyChecking=yes` against that file. The DHCP push used to point
    at a known_hosts file in the service user's home directory, which does not
    exist, so it never stored a key and accepted any host key every time.
  - The uninstaller removes the peer keys it added from `/root/.ssh/known_hosts`
    on the nodes, and the installer's own known_hosts file.

### New

- **Configurable VRRP router ID (audit item S10).** The installer asks for the
  VRRP router ID (1 to 255, default 51, the value every earlier install used).
  Choose another one when a second keepalived or VRRP setup on the same network
  already uses 51; two groups with the same ID disturb each other.

### Upgrading

- Updating with **Update all** keeps working: the rollout from the previous
  version stores the node keys it sees in `/opt/pihole-monitor/.ssh/known_hosts`
  (accept-new, as before), and the new monitor checks against them from then
  on. Run the installer once to replace them with keys you verified yourself.
- After reinstalling a node, the monitor refuses its new host key and logs
  "host key is unknown or changed". Run the installer again to verify it.
- The VRRP router ID of existing installs stays 51 until you run the installer
  and pick another one.

## [0.34.0] - 2026-11-29

### New

- **Pi-hole's DHCP now hands out the virtual IP as DNS server.** Before, it
  handed out the IP of the node itself, so clients lost DNS when that node went
  down, despite the failover. With DHCP failover on, every node now gets two
  lines in Pi-hole's `misc.dnsmasq_lines`: a marker comment and
  `dhcp-option=option:dns-server,<VIP>`. `dhcp_control.sh` sets them on every
  VRRP state change (only when missing or when the VIP changed) and never
  changes other lines there. Devices pick up the virtual IP at their next DHCP
  lease renewal.
- `sentinel-monitor-cmd set-dhcp true` sets the option right away, and the
  monitor sends `set-dhcp true` once at startup when DHCP failover is on. So
  existing installs get the option after the one-click update, which restarts
  the monitor last.
- The uninstaller removes Sentinel's two lines again (and nothing else from
  Pi-hole's config), so DHCP clients are not sent to a virtual IP that no
  longer exists.

### Documentation

- The README is rewritten: short, with why to use Pi-hole Sentinel first, a
  dashboard screenshot, a four-step quick start and links to the details.
- The details moved to new pages in `docs/`: daily operations, notifications,
  uninstalling, troubleshooting, architecture and security (including HTTPS
  with a reverse proxy).
- The configuration sync guide is rewritten in English and matches the
  current star-topology sync.
- The quick start guide covers any number of nodes and explains how clients
  get the virtual IP as DNS server, with router DHCP and with Pi-hole DHCP.
- The outdated manual two-node guide `docs/installation/existing-setup.md` is
  removed; the installer covers existing Pi-holes.
- Corrected failover times (about 3 seconds when a node goes down, about 30
  seconds when only Pi-hole FTL stops) and the description of the restricted
  monitor key, which now also covers updates.

## [0.33.0] - 2026-11-29

### Fixed

- **The dashboard showed no Pi-hole nodes at all when the browser could not
  reach the Chart.js CDN** (no internet on the monitor's network, a blocked
  CDN, or a privacy extension): it waited for the chart library forever
  before loading anything. The node cards now load first, and the dashboard
  waits at most 5 seconds for the chart.
- The chart legend could show "Pi-Hole Node 1/2" and leave out the third
  node, because the chart was drawn before the node names were known.
- The settings page threw an error and did not show the right theme icon
  when dark mode was on before the page finished loading.
- The event checkboxes on the settings page were drawn above their labels
  instead of next to them.
- The failover table no longer runs off the screen on phones; it scrolls
  sideways.
- "Fault Events" said "both nodes down"; it now says "all nodes down".
- Dutch texts in the English interface ("Laden...", "Geen recente events")
  and the fixed Dutch number and date format: numbers and dates now follow
  the browser's language.
- The monitor log said "Check password" every poll when a Pi-hole's FTL was
  down. It now says "login refused ... wrong password?" only on HTTP 401 and
  "FTL may be down" otherwise.

### Improved

- Chart.js 3.9.1 is bundled with the monitor (`dashboard/chart.min.js`,
  served at `/static/chart.min.js`), so the dashboard works without internet.
  The installer and the one-click update install it. The jsdelivr copy,
  pinned with the same SRI hash, is only a fallback for a monitor updated
  from an older release.
- **DNS-only mode** (or auto mode without DHCP on the Pi-holes): the DHCP
  lease and DHCP status pills, the DHCP row on every node card and the DHCP
  lease line in the history chart are hidden instead of showing "N/A".
- Dashboard, settings and login follow the system dark-mode setting until
  you pick a theme with the toggle.
- The settings page is now called "Settings" and starts with a read-only
  **System** card: version, DHCP mode, DHCP failover state, and nodes where
  the DHCP setting could not be applied yet.
- Settings header buttons have one size and wrap on phones instead of
  stacking full-width.
- Chart legend without duplicate colour dots; footer links readable on the
  purple background.
- `dashboard/.env.example` documents `DASHBOARD_PASSWORD_HASH` (and how to
  set it), `SESSION_TTL_DAYS` and `BIND_PORT`.

### Security

- The Content-Security-Policy no longer allows scripts from
  `cdnjs.cloudflare.com`; only jsdelivr stays, for the SRI-pinned Chart.js
  fallback and the `/docs` Swagger UI.
- The browser no longer contacts a CDN on every dashboard load.

## [0.32.0] - 2026-11-29

### Improved

- **Uninstall now removes everything**, so a reinstall always starts clean.
  All three uninstall routes (setup menu "Uninstall", `install.py --uninstall`
  on this machine, and on a remote host) run the same script, built from one
  manifest (`INSTALL_MANIFEST` in `install.py`) of every file, directory,
  systemd unit and user that the installer and the updaters create.
- Each host checks afterwards that nothing is left and prints a `LEFTOVER`
  line for anything it could not remove. The installer's own SSH keys and
  `generated_configs/` are only removed once every host is clean, so a failed
  uninstall can be retried.
- `--keep-configs` now saves the settings (monitor `.env`, notification
  settings, history database, keepalived config and `.env`, `sync.conf`) to
  `/root/pihole-sentinel-config-<timestamp>/` (mode 700) and still removes
  the rest. `--dry-run` prints the exact script.
- The uninstall menu of `install.py --uninstall` is simplified to "everything
  on this machine" or "everything on a remote host".

### Fixed

- Uninstall left these behind: `/usr/local/bin/pisen`, the config sync
  (`sync-pihole-config.sh`, `pihole-sync.service`/`.timer`, `sync.conf`,
  `/var/log/pihole-sync.log`, `/root/pihole-sync-backup`), the rest of
  `/etc/pihole-sentinel`, the DHCP lock file, keepalived config backups, and
  the monitor service user when uninstalling from the setup menu.
- Uninstall from the setup menu ran its commands without `sudo` for a
  non-root SSH user.

### Security

- Uninstall removes Sentinel's SSH keys from `authorized_keys` on every host:
  the installer key (`pihole-sentinel-setup`), the restricted monitor key and
  the node-to-node sync keys. Keys you added yourself are left alone.
- New node-to-node sync keys are stored with the comment
  `pihole-sentinel-sync`, so they can be found again; older entries are
  recognised by their `from="<node IP>"` restriction.
- The keepalived config backups that uninstall now removes held the VRRP
  password.

### Removed

- Files no longer relevant to installing or running Sentinel:
  `.github/copilot-instructions.md` (a redirect to `CLAUDE.md`),
  `.github/MERGE_FLOW.md` (merged into `.github/BRANCH_PROTECTION.md`) and
  `docs/development/container-architecture-poc.md` (its content is in the
  "Future v2" section of `PLAN.md`). They remain in the git history.
- The release tarball, which the one-click update installs, no longer
  contains development files: `.github/`, `docs/development/`,
  `docker-compose.test-nnode.yml`, `pyproject.toml`, `.flake8`,
  `.gitattributes` and `.gitignore` are now `export-ignore`.

## [0.31.0] - 2026-11-28

### Improved

- The dashboard remembers your login: sessions now survive a monitor restart
  and a one-click update, so you no longer have to log in again after every
  update. A login lasts 90 days per browser (`SESSION_TTL_DAYS` in the monitor
  `.env`, 1 to 365; was 7 days).
- **Update all** no longer asks for the dashboard password again. A logged-in
  dashboard session from the dashboard's own origin is enough; the API key
  still cannot start updates.

### Security

- Sessions are saved in `/opt/pihole-monitor/sessions.json` with mode 0600.
  The file holds only SHA-256 hashes of the session tokens, never the tokens,
  plus a fingerprint of the password hash: setting a new dashboard password
  logs every browser out. The file is read without following symlinks and
  entries that are malformed, expired or too far in the future are ignored.
- Trade-off (documented in `docs/maintenance/updating.md`): anyone who can use
  a logged-in browser can start an update, but only to a newer, signed release
  or back to the saved backup.

## [0.30.2] - 2026-11-28

### Fixed

- The installer tried to install a package called `curlminisign`: in 0.30.0
  `minisign` was appended to `system-requirements.txt` without a newline
  after `curl`. Both are now separate lines, and a test checks that the file
  ends with a newline and lists both packages.

## [0.30.1] - 2026-11-28

### Fixed

- Release signing failed with "base64 conversion failed" when the
  `MINISIGN_SECRET_KEY` secret was pasted with a wrapped key line, a leading
  blank line, extra spaces, Windows line endings or without the comment line.
  The release job now rebuilds the key file from the base64 part of the
  secret and reports clearly when the secret holds no minisign key. 0.30.0
  was never published because of this; 0.30.1 is the first signed release.

### Security

- New release signing key (`keys/release-signing.pub`, key ID
  1DB13447697E2E9C). The 0.30.0 key was never used for a published release
  and its secret half no longer exists.

## [0.30.0] - 2026-11-28

One-click update: the green "new version available" banner in the dashboard
gets an **Update all** button that updates the monitor and every Pi-hole node,
without giving up the access hardening of 0.28.0.

### New

- **Update all** button in the update banner. After the dashboard password is
  entered again, the monitor verifies the release and then updates the nodes
  one at a time (nodes without the VIP first, the VIP holder last) and finally
  itself. The banner shows the progress of every node and of the monitor.
- **Roll back** button after an update: every node and the monitor return to
  the files they had before the last update.
- `sentinel-update` on every node (`apply X.Y.Z`, `status`, `rollback`):
  downloads and verifies the release itself, replaces only the Sentinel
  scripts in `/usr/local/bin`, keeps a backup, runs the health check and rolls
  back automatically when it fails. Keepalived is not restarted, so the VIP
  stays put.
- Root updater on the monitor (`pihole-sentinel-update.service`, started by a
  systemd path unit, `dashboard/sentinel_rollout.py`): verifies the release,
  checks all nodes first, stops at the first failure, checks after each node
  that some node still holds the VIP, and restores the monitor when the new
  version does not come up.
- `GET /api/update/status` and `POST /api/update/start`.
- `docs/maintenance/updating.md`.

### Security

- Releases are signed: `release.yml` publishes `SHA256SUMS` and
  `SHA256SUMS.minisig` (minisign, secret `MINISIGN_SECRET_KEY`). The trusted
  comment binds the signature to the version. The public key is
  `keys/release-signing.pub` and is installed on the monitor and every node.
  Nothing is installed without a valid signature, a matching checksum and a
  version newer than the installed one. The release job fails without the
  secret instead of publishing an unsigned release.
- The dashboard process stays unprivileged: it only writes a request file;
  the root updater validates it (no symlinks, size limit, strict version).
- Only a logged-in session plus the password can start an update; the API key
  cannot. Wrong passwords count towards the login rate limit.
- The monitor still cannot push files or commands to the nodes. Its restricted
  key gains only `update X.Y.Z`, `update-status` and `update-rollback`; the
  node runs `sentinel-update` with an empty environment. The sudoers rule for
  non-root SSH users is extended to exactly these actions.
- SSH from the root updater to the nodes runs as `pihole-monitor`.
- Documented trade-offs: the signing key lives in GitHub Actions secrets, and
  Python packages from PyPI are not covered by the release signature.

### Improved

- The installer installs `minisign` (and `curl`) on all hosts, the node
  updater, the signing key, `/etc/pihole-sentinel/node-version`, and the
  updater service and path unit on the monitor. Uninstall removes them again.

### Upgrade notes

- Install 0.30.0 once with the installer; versions before it have no updater.
  Every later release can be installed with the button.
- Hosts need HTTPS access to github.com to download releases.

## [0.29.0] - 2026-11-28

Cleanup release: removes code, scripts and files that nothing uses any more,
and fixes problems found while checking them.

### Security

- The monitor no longer writes a second copy of all notification secrets
  (bot tokens, webhook URLs) to `/etc/pihole-sentinel/notify.conf`. Only
  `notify.sh` read that file, and nothing ran `notify.sh`. The installer
  deletes the old file on the monitor host.
- The monitor service can no longer write to `/etc/pihole-sentinel`. The
  installer used to make that directory owned by `pihole-monitor`; when the
  monitor runs on a Pi-hole node, the same directory holds `sync.conf`, which
  root's sync job reads. It is now `root:root` and removed from the unit's
  `ReadWritePaths`.

### Fixed

- `pisen` crashed on every command with `NameError: name 'Path' is not
  defined` (missing import since April 2026). `pisen dashboard` now also
  explains the login.
- Reminder notifications ("Repeat Interval" in Settings) were never sent: the
  check existed but was never called from the polling loop.

### Removed

- `keepalived/scripts/notify.sh` and `keepalived/notify.conf.example`. The
  monitor sends all notifications itself.
- `keepalived/pihole1/` and `keepalived/pihole2/` config templates. The
  installer generates these files and never used the templates.
- The archived container proof of concept (`docker/sentinel-node/`,
  `docker/sentinel-installer/`, `docker-compose.poc.yml`, `make poc*`). It is
  preserved in the tag `archive/container-architecture-poc-2026-08-31`.
- The legacy `status_history` table is no longer written on every poll (it was
  never read). Old rows remain for migration and age out through the normal
  retention cleanup.
- Unused exception classes and request models in `monitor.py`.
- `.github/scripts/test-failover.sh`, `test-dashboard.sh`, `nightly-tests.sh`
  and `generate-test-summary.sh`: not used by CI or the Makefile, and
  `test-dashboard.sh` took the API key as a command-line argument.
- `dashboard/.env.test` (unused, tracked despite `.gitignore`).
- `tests/test_error_handling.py` and four other placeholder tests that only
  contained `pass` and tested nothing.

### Documentation

- `CLAUDE.md` codebase map, monitor functions and database schema match the
  code. `docs/development/testing.md` lists the real test files and coverage.

## [0.28.0] - 2026-11-28

### Security

- **Dashboard login.** The dashboard and settings page now need a password.
  Logging in sets an HttpOnly, `SameSite=Strict` session cookie (7 days,
  `Secure` over HTTPS). The password is stored only as a scrypt hash
  (`DASHBOARD_PASSWORD_HASH`), failed logins are limited to 5 per 5 minutes
  per IP, and writes with the cookie must come from the same origin.
- **The API key is no longer sent to the browser.** Before, anyone who could
  open the dashboard got the key from the HTML. `/api/client-config` now
  returns only the version. Scripts and `pisen` keep using `X-API-Key`.
- `/api/docs`, `/api/redoc` and `/api/openapi.json` need a login or the API key.
- **Restricted monitor SSH key.** The monitor gets its own key
  (`id_pihole_sentinel_monitor`). Each Pi-hole accepts it only from the
  monitor's IP and only for `/usr/local/bin/sentinel-monitor-cmd set-dhcp
  true|false` (`restrict,from=...,command=...`). Before, the monitor held the
  installer's key with full SSH access to every node. Non-root SSH users get
  a sudoers rule for exactly that command.
- Node-to-node sync keys are accepted only from the other node's IP, without
  port, agent or X11 forwarding.

### New

- `dashboard/login.html` and `/api/auth/login`, `/api/auth/logout`,
  `/api/auth/status`. Log out from the dashboard header or settings page.
- The installer asks for a dashboard password (minimum 8 characters) and
  offers to keep an existing one on a reinstall.
- `monitor.py --set-password [--env-file PATH]` sets or changes the password.
- `keepalived/scripts/sentinel-monitor-cmd.sh`, installed on every node.

### Changed

- **Upgrade note:** run the installer again for all nodes and the monitor.
  Until a dashboard password is set, the login page shows how to set one.
  Scripts that call the API with `X-API-Key` keep working.

### Documentation

- README, quick start and API docs describe the login and the restricted key.

## [0.27.3] - 2026-11-28

### Security

- `notify.sh` no longer `source`s `/etc/pihole-sentinel/notify.conf`. The
  file is parsed as `KEY="value"` data with an allowlist of keys, so its
  contents can never run commands as root. This matters when the monitor and
  a Pi-hole share a host: the monitor service user writes that file, while
  keepalived runs `notify.sh` as root. Symlinked or world-writable files are
  refused; the old check also wrongly refused world-readable files.
- `sync-pihole-config.sh` no longer uses fixed paths in `/tmp`. Temporary
  files go to a private `mktemp -d` directory on the hub and on each peer,
  which rules out symlink attacks on files that hold `pwhash`.
- `sync-pihole-config.sh` keeps the original owner and mode of
  `pihole.toml` instead of forcing `root:root 644` after a sync.

### Fixed

- The installer reuses the dashboard API key of an existing monitor install
  (read from `/opt/pihole-monitor/.env` over SSH, never printed). Before, every
  run made a new key and open dashboard tabs failed with 403.
- The installer keeps the choices in an existing
  `/etc/pihole-sentinel/sync.conf`. In DNS-only mode it always writes
  `SYNC_DHCP_LEASES=false` and `SYNC_CONFIG_DHCP=false`; before, it wrote
  `true` for both on every install.
- The dashboard and settings page reload once (at most every 60 seconds) when
  the API key was rotated, instead of failing every call with 403.
- The installer points to `pihole setpassword` (Pi-hole v6) instead of the v5
  command `pihole -a -p`.

### Documentation

- README: the upgrade section was wrong (`/opt/pihole-monitor` is not a git
  checkout). It now describes upgrading by running the new release's
  installer and lists what is kept.
- Quick start and existing-setup guides: "2 or more" Pi-holes and the same
  download command as the README.

## [0.27.2] - 2026-11-28

### Fixed

- `check_pihole_service.sh` now reads the DHCP state with
  `pihole-FTL --config dhcp.active` instead of a `sed` range over
  `pihole.toml`. The range could run on into later tables with their own
  `active = true`, so the health check failed on nodes with DHCP disabled.
  On a DNS-only cluster this dropped the primary's priority by 60 and kept
  the VIP on a lower-priority node.
- The installer now also copies `VERSION` to `/opt/pihole-monitor/VERSION`.
  The monitor reads that file first, so a stale copy there made the
  dashboard show an old version and a false "update available" banner.

## [0.27.1] - 2026-11-28

### Fixed

- The installer now writes `DHCP_MODE` to the monitor `.env`: `disabled` when
  "Do you use DHCP on your Pi-holes?" is answered with no, `auto` otherwise.
  New DNS-only installs no longer need a manual `.env` edit.

### Documentation

- Quick start explains the DNS-only answer to the DHCP question.

## [0.27.0] - 2026-11-28

### New

- Added an explicit DNS-only mode via `DHCP_MODE=disabled` in the monitor
  `.env` for setups where DHCP runs elsewhere (e.g. on the router). In this
  mode the monitor no longer queries the DHCP config or lease endpoints, skips
  DHCP auto-detection and misconfiguration warnings, and sets
  `DHCP_ENABLED=false` on every node once at startup. The default
  (`DHCP_MODE=auto`) keeps the existing auto-detection behaviour.
- `GET /api/settings/system` now also returns `dhcp_mode` and
  `dhcp_push_pending` (nodes whose last DHCP config push failed).

### Fixed

- DHCP config push (`DHCP_ENABLED` in `/etc/keepalived/.env`) now targets all
  configured nodes instead of only the first two, so a third node can no longer
  keep `DHCP_ENABLED=true` and start a second DHCP server after a failover.
- Failed DHCP config pushes are now retried every 5 minutes instead of only on
  the next detection change.
- The DHCP push now fails visibly when `/etc/keepalived/.env` is missing and
  appends `DHCP_ENABLED` when the key is absent, instead of reporting success
  without changing anything.
- DHCP auto-detection now considers every node, not only primary and
  secondary.
- DHCP lease counts are only collected from nodes where DHCP is active. Pi-hole
  keeps serving a stale `dhcp.leases` file after DHCP is disabled, which showed
  outdated lease counts on the dashboard.
- The Failover History badge now shows the node that became MASTER instead of
  a hardcoded "Primary (LXC)" / "Secondary (RPi)" label.
- Registered the `error_handling` pytest marker so the test suite collects
  under `--strict-markers` again.

### Security

- A stale `DHCP_ENABLED=true` on an unreached node could cause a rogue DHCP
  server after failover; all nodes are now kept in sync and failures are
  retried and surfaced as warning events.

## [0.26.2] - 2026-09-01

### Improved

- Added consistent active-version metadata to the README and documentation
  index, and refreshed the technical dependency reference.
- Strengthened CI version validation across `VERSION`, `pyproject.toml`,
  `CHANGELOG.md`, `README.md`, `PLAN.md`, and `CLAUDE.md`.

## [0.26.1] - 2026-09-01

### Improved

- Normalized `install.py` and its test suite with the configured Black style
  and resolved the resulting Pylint style warnings.

## [0.26.0] - 2026-08-31

### Changed

- Raised the minimum supported Python version from 3.8 to 3.10. The current
  patched Starlette and aiohttp dependency ranges require Python 3.10+.

### Fixed

- Updated protected-branch merge messages to resolve `MERGE_HEAD` as a branch
  name when possible, with a short commit SHA fallback.
- Made the local Safety target skip with an explicit message when no API key is
  configured, matching the CI behavior.
- Blocked pull requests into `main` unless their source branch is `develop`.
- Made remote deployment staging cleanup best-effort so SSH cleanup failures
  cannot hide the original deployment outcome, while verbose mode reports a
  failed cleanup for manual follow-up.
- Aligned merge-direction workflow messages with the rules it enforces.

## [0.25.8] - 2026-08-31

### Fixed

- Isolated the three-node Docker test harness with its own Compose project so
  it can run alongside the two-node harness without replacing its monitor.
- Updated both Docker startup targets to wait for healthy services before
  running integration tests, eliminating startup-race test skips.
- Allowed only validated `localhost:<port>` API targets for the local Docker
  harness while preserving strict validation for deployed Pi-hole IP addresses.

### Documentation

- Recorded successful release-candidate Docker integration evidence: 18
  two-node and 8 three-node tests passed locally.

## [0.25.7] - 2026-08-31

### Security

- Added patched lower bounds for FastAPI's Starlette dependency, aiohttp, IDNA,
  setuptools, pip, and Safety's vulnerable transitive dependencies.
- Upgraded the development dependency set and verified it with `pip check` and
  Safety: no known vulnerabilities are reported.
- Replaced deprecated `safety check` automation with `safety scan`; CI runs the
  scan when the `SAFETY_API_KEY` repository secret is configured.

## [0.25.6] - 2026-08-31

### Improved

- Added `pyproject.toml` with project metadata and shared Black, isort, and
  Pylint settings.
- Added an explicit Flake8 baseline that preserves useful defect checks while
  accommodating the established formatter, test-fixture, and dynamic runtime
  patterns. Pylint and Flake8 now complete successfully on `develop`.

### Security

- Replaced predictable remote and local `/tmp` deployment staging paths with
  private, per-run directories and guaranteed cleanup on deployment failures.
- Validated Pi-hole API hosts before making preflight requests and documented
  the intentionally configurable dashboard LAN binding for static analysis.

### Documentation

- Documented private deployment staging and `BIND_HOST` hardening for
  reverse-proxy-only dashboard deployments.

## [0.25.5] - 2026-08-31

### Improved

- Simplified the permanent branch model to `develop` and `main`. Development
  now integrates on `develop`; only the repository owner promotes validated
  changes to `main`.
- Updated CI merge-direction checks and local hooks for the two-branch model.
- Consolidated all active work into `PLAN.md` and retired the stale
  `TODO_USER.md` session tracker.
- Archived the container sidecar proof of concept by tag and documented its
  proven components, open design work, and restoration path.
- Consolidated release validation guidance under `docs/development/`.

### Documentation

- Replaced stale multi-node phase handovers with an updated v1.0 readiness,
  repository maintenance, product, and future v2 backlog.
- Updated branch protection, contribution, testing, hook, and agent guidance
  to remove the retired `testing` branch.

## [0.25.4] - 2026-06-08

### Fixed

- **Missing/delayed failover notifications in multi-node outages** — the failover
  notification trigger required a previously-known MASTER (`previous_vip_owner is
not None`). During a multi-node outage the VIP owner is briefly undetectable via
  ARP, which set the previous owner to "none" and then suppressed the notification
  when the next node (e.g. node 3) became MASTER. The alert only fired later when
  ARP refreshed (typically when a downed node restarted).
- The trigger now fires whenever a new node becomes MASTER and differs from the
  previous owner — including the "no MASTER" → node transition — while still
  avoiding a spurious failover alert on the first poll (startup).
- Failover reason text now explains when a node took over after no MASTER was
  detected, instead of an "unknown" placeholder.

### Documentation

- Updated installer prompt labels and all docs (API reference, quick-start,
  existing-setup, CLI tool, LOCAL_SETUP) to the unified "Pi-Hole Node N" naming
  scheme for consistency with the dashboard and notifications.

## [0.25.3] - 2026-06-08

### Fixed

- **Failover history UI for multi-node** — corrected JavaScript fallback node name mappings
  in failover event table; previously showed "Secondary" label for node 3+.
- **Inconsistent node display naming** — renamed all instances from mixed naming
  ("Primary Pi-hole", "Secondary Pi-hole", "Pi-hole 3") to standardized "Pi-Hole Node 1",
  "Pi-Hole Node 2", etc. throughout dashboard, settings panel, and all notifications.
- **Notification template examples** — updated generic failover/recovery examples to use
  dynamic template variables instead of hardcoded primary/secondary labels.

### Improved

- **Dashboard UI consistency** — all UI text on index.html and settings.html now uses
  generic "Pi-hole nodes" terminology instead of primary/backup references.
- **Chart legend & tooltips** — Master State History chart now dynamically renders all node
  names from API response; fallback defaults corrected to "Pi-Hole Node X" pattern.

## [0.25.2] - 2026-06-08

### Fixed

- **VRRP failback regression (multi-node)** — corrected
  `keepalived/scripts/check_dhcp_service.sh` so BACKUP nodes are no longer
  penalized when DHCP is intentionally disabled. The check now fails only when
  the node currently owns the VIP and DHCP is off, restoring expected preempt
  behavior where node 1 can reclaim MASTER after recovery.

### Improved

- **Consistent node naming (N-node)** — unified default node names to numbered
  labels (`Pi-hole 1`, `Pi-hole 2`, `Pi-hole 3`, ...).
- Updated installer naming defaults and generated monitor aliases
  (`PRIMARY_NAME` / `SECONDARY_NAME`) to reflect configured node names.
- Updated monitor environment fallback defaults for both new (`PIHOLE_N_NAME`)
  and legacy (`PRIMARY_NAME`/`SECONDARY_NAME`) paths to keep dashboard labels
  synchronized.

## [0.25.1] - 2026-06-08

### Documentation

- Completed a full post-R1 audit to remove remaining active `setup.py`
  references in user-facing and contributor-facing files.
- Updated issue template, security policy, test automation guide, and test
  documentation template to consistently reference `install.py`.

### Improved

- Updated GitHub Actions code-quality workflow checks to target `install.py`
  (Black, Flake8, py_compile, Bandit, required-files check).
- Updated `.gitattributes` production note and refreshed `PLAN.md` header
  metadata to current date/version.

## [0.25.0] - 2026-06-08

### Changed

- **R1 — Renamed `setup.py` → `install.py`** (breaking) — the production
  deployment script is now invoked as `sudo python3 install.py`. The name
  better reflects that it installs and deploys Pi-hole Sentinel rather than
  being a Python packaging `setup.py`. File history is preserved via `git mv`.
  The internal `SetupConfig` class name is unchanged.
- **Renamed test file** `tests/test_setup.py` → `tests/test_install.py`
  (`from setup import SetupConfig` → `from install import SetupConfig`).
- **Updated all active references** — `Makefile` (lint/format/security/test
  targets), `Dockerfile.dev`, `.github/scripts/run-syntax-checks.sh`,
  `.githooks/pre-commit` (print() exclusion), `bin/pisen`, README, CLAUDE.md,
  CODEOWNERS, BRANCH_PROTECTION.md and the docs under `docs/`.

### Migration

- Anyone running `python3 setup.py` must now run `python3 install.py`.
  No configuration or data format changed.

## [0.24.0] - 2026-06-08

### New

- **M1-P5 — N-node config sync** — `sync-pihole-config.sh` now consumes the
  star-topology `SYNC_PEER_IPS` list from `sync.conf`. The hub (node 1) pushes
  configuration to every peer (nodes 2..N) instead of a single hardcoded
  secondary. Each peer is synced in an isolated subshell so one failing node is
  reported without aborting the remaining peers. Falls back to `SECONDARY_IP`
  for legacy 2-node setups.
- **N-node Docker test environment** — new `docker-compose.test-nnode.yml`
  brings up a 3-node mock setup (mocks on ports 8011-8013, monitor on 8090, a
  dedicated `10.99.1.0/24` subnet) so it can run alongside the 2-node
  environment. Drives the monitor through the `PIHOLE_{i}_*` env format.
- **N-node integration tests** — `tests/test_integration_nnode.py` (8 tests)
  validate the `nodes[]` status array, per-node names/fields, backward-compat
  `primary`/`secondary`, third-node failover/recovery detection and the
  `nodes[]` history array.

### Improved

- **`SYNC_PEER_IPS` parsing** — the `sync.conf` parser now preserves internal
  spaces for the space-separated peer-IP list while still trimming surrounding
  whitespace/quotes, and validates every peer IP (octet range checks) to guard
  against injection via malformed config values.
- **Make targets** — added `docker-up-nnode`, `docker-down-nnode`,
  `docker-build-nnode`, `docker-status-nnode`, `docker-test-nnode` and
  `docker-integration-nnode` for the 3-node environment.

### Tests

- Full unit suite: 569 passed, 10 skipped (env-dependent), coverage 71%.

## [0.23.0] - 2026-06-05

### New

- **M1-P4 — N-node setup wizard** — `setup.py` now installs an arbitrary
  number of Pi-hole nodes (minimum 2) instead of a fixed primary/secondary
  pair. The wizard asks "How many Pi-hole nodes?" up front, then collects an
  IP, web password and SSH details for each node.
- **Per-node keepalived generation** — each node gets its own
  `node{i}_keepalived.conf` with a VRRP priority that descends by 10
  (node 1 = 150/MASTER, node 2 = 140/BACKUP, node 3 = 130/BACKUP, …) and a
  unique `router_id PIHOLE{i}`.
- **N-node `monitor.env`** — generated config now writes the new
  `PIHOLE_{i}_IP/NAME/PASSWORD/SSH_USER/SSH_PORT` format for all nodes, plus
  legacy `PRIMARY_*`/`SECONDARY_*` aliases for backward compatibility.
- **Star-topology cross-node SSH** — node 1 (hub) sets up bidirectional
  passwordless SSH with every other node and pushes config sync to all peers
  (`SYNC_PEER_IPS` in `sync.conf`).

### Improved

- **Deployment loop** — keepalived deployment, preflight credential checks,
  connectivity verification and uninstall now iterate over the full node list
  instead of a hardcoded primary/secondary pair.
- **`_config_nodes()` helper** — centralises node iteration with a legacy
  fallback that synthesises a 2-node list from old `primary_*`/`secondary_*`
  config keys, keeping existing call sites working.

### Tests

- Added `TestNodeHelpers`, `TestGenerateConfigsNNode` and `TestPreflightNNode`
  in `tests/test_setup.py` (10 new tests). Full suite: 574 passed.

## [0.22.0] - 2026-06-05

### New

- **M1-P3 — Dynamic node cards** — `index.html` dashboard now renders
  Pi-hole node cards dynamically from the `nodes[]` array returned by
  `/api/status`. Node cards are created, updated and removed at runtime
  without page reload; supports N nodes (not just Primary/Secondary).
- **`ensureNodeCards(nodes)`** — new JS function that diffs the current DOM
  against the live node list and creates/removes cards as needed.
- **Dynamic chart legend & tooltips** — the Master State History chart legend
  and per-point tooltips now use actual node names from the API response
  instead of hardcoded "Primary" / "Secondary" labels.
- **Per-node color palette in chart** — up to 4+ nodes each get a distinct
  background band color (green, amber, blue, purple, teal for N>4).

### Improved

- **Backward compatibility** — when `nodes[]` is absent (old API), the
  dashboard falls back to `data.primary` / `data.secondary` automatically.

## [0.21.0] - 2026-06-05

### New

- **M1-P2 — Multi-node API responses** — `/api/status` now returns a `nodes[]`
  array with per-node status for all N configured Pi-holes. `/api/history` now
  returns a `nodes[]` array per poll cycle. Both endpoints retain backward-
  compatible `primary`/`secondary` fields for existing dashboard and API clients.
- **`NodeStatusResponse` Pydantic model** — new response model for individual
  node status in the N-node architecture.
- **`.github/SECURITY.md`** — vulnerability disclosure policy added.
- **`.github/CONTRIBUTING.md`** — contributor guide with dev setup, branch
  naming, commit convention, test requirements, and PR checklist.
- **`.github/CODE_OF_CONDUCT.md`** — Contributor Covenant v2.1 added.
- **`.github/SUPPORT.md`** — support guide directing users to Discussions,
  Issues, and docs.

### Improved

- **`_pihole_stats` refactored** — stats dict is now keyed by `node_index`
  (int, 1-based) instead of hardcoded `"primary"`/`"secondary"` strings,
  enabling N-node stat tracking.
- **Test coverage: 71%** on `monitor.py` (was 54%, target was 60%+).
- **Coverage config** — removed `--cov=setup` from `pytest.ini` and `Makefile`;
  coverage now correctly reflects `dashboard/monitor.py` only.
- **README** — removed hardcoded stale version note (`v0.16.8`); replaced with
  a link to `CHANGELOG.md`.
- **PLAN.md** — translated all Dutch content to English (policy: .md files must
  be in English); updated to reflect completed work and new open items.

## [0.20.1] - 2026-05-13

### Fixed

- **Docker test environment healthchecks** — added explicit `healthcheck`
  definitions for the mock Pi-hole services in `docker-compose.test.yml` so
  `depends_on: condition: service_healthy` can resolve reliably during local
  test runs.

## [0.20.0] - 2026-05-13

### New

- **M1-P1 Task 1.1 — Dynamic N-node config loading** — `monitor.py` now loads
  `PIHOLE_1_IP`, `PIHOLE_2_IP`, ... node definitions dynamically, with per-node
  SSH settings and backward-compatible fallback for legacy `PRIMARY_IP`/
  `SECONDARY_IP` variables.
- **M1-P1 Task 1.2 — Normalized database schema + migration** — added
  `poll_cycles` and `node_status` tables, plus automatic migration from the old
  2-node `status_history` layout on startup.

### Improved

- **M1-P1 Task 1.3 — Polling loop refactor** — `monitor_loop()` now iterates
  over the configured node list, while still writing legacy `status_history`
  rows for backward compatibility during this phase.
- **M1-P1 Task 1.4 — VIP detection generalization** — `check_who_has_vip()`
  now accepts a node list and returns one VIP match flag per node, while
  preserving the legacy 2-node call signature for existing tests.
- **M1-P1 Task 1.5 — Fault debounce generalization** — offline and Pi-hole-down
  debounce tracking now uses per-node keys instead of hardcoded primary/
  secondary state.

### Tests

- Added `tests/test_node_config.py` for dynamic node loading and legacy
  compatibility.
- Added `tests/test_database_schema.py` for the normalized schema and migration.
- Full test suite passes: 564 passed, 28 skipped.

## [0.19.0] - 2026-05-10

### Security

- **C1 — StrictHostKeyChecking: MITM prevention (setup.py, 14 locations)** — All SSH/SCP
  calls in `setup.py` replaced `StrictHostKeyChecking=no` with `accept-new`: first connection
  is accepted and the host key stored; subsequent connections with a changed key are rejected,
  blocking MITM attacks after initial deployment.
- **C2 — SYNC_TOKEN enforcement (sync_agent/agent.py)** — When `SYNC_TOKEN` env var is
  unset the sync agent now raises HTTP 503 ("service unavailable") instead of silently
  opening all sync endpoints to unauthenticated callers.
- **H2 — SSRF protection in test_notification (monitor.py)** — Discord, Ntfy server, and
  custom Webhook paths in `test_notification` now call `validate_webhook_url()` before
  making outbound requests, matching the protection already present in the production
  `send_notification` path.
- **H3 — aiohttp session leak in test_notification (monitor.py)** — All five service
  blocks replaced ad-hoc `aiohttp.ClientSession()` (no timeout, no pooling) with the
  global `get_http_session()` pool and explicit `ClientTimeout(total=10)`.
- **I2 — TOCTOU race on config file creation (monitor.py)** — Added `_open_secure(path)`
  helper that uses `os.open(..., 0o600)` to create files with the correct permissions
  atomically, eliminating the brief window where a newly created `notify_settings.json`
  or `notify.conf` was world-readable. Applied to all five write sites.

### Improved

- **M4 — Configurable bind address (monitor.py)** — `uvicorn.run()` now reads
  `BIND_HOST` and `BIND_PORT` environment variables (defaults: `0.0.0.0` / `8080`).
- **L4 — useradd error reporting (setup.py)** — `subprocess.run(..., check=False)` for
  `useradd` replaced with explicit exit-code check: exit 0 (created) and exit 9 (already
  exists) are accepted; any other code emits a warning.
- **L2 — Removed 10 redundant local `import json` statements (monitor.py)** — `json`
  is a top-level import; the function-level duplicates were dead overhead.
- **L3 — Removed dead-code docstring in `test_template_notification` (monitor.py)** —
  A standalone `"""Test a template notification with sample data"""` string inside the
  function body (after the real docstring) was unreachable dead code.
- **M3 — Added `packaging>=23.0` to requirements.txt** — `_is_newer_version()` already
  imported `packaging.version` at runtime; the dependency is now declared explicitly so
  it is installed by pip rather than relying on an accidental transitive dependency.

## [0.18.6] - 2026-04-22

### Tests

- Added 6 new test files covering previously untested functions in `dashboard/monitor.py`
- `test_check_pihole_simple` — 17 tests: TCP connectivity, API auth, stats, DHCP config, lease count, logout
- `test_send_notification` — 29 tests: Telegram, Discord, Pushover, Ntfy, Webhook, template security, snooze, reminders
- `test_cleanup_db` — 7 tests: retention-based database cleanup, error handling
- `test_update_check` — 20 tests: GitHub API, update caching, `_is_newer_version` edge cases
- `test_monitor_helpers` — 46 tests: `validate_webhook_url`, `is_snoozed`, `should_send_reminder`, `collect_node_issues`, `describe_master_transition`, `init_db`, `log_event`, fault debounce helpers
- `test_additional_coverage` — 33 tests: `mask_sensitive_data`, `merge_settings`, snooze API endpoints, `check_and_send_reminders`, `check_who_has_vip`
- Total: 399 tests (153 new), monitor.py unit coverage increased from 24% to 54%
- Added `tests/test_monitor_coverage.py` to consolidate monitor-specific
  coverage scenarios and keep future D2 coverage work focused in one file.

## [0.18.5] - 2026-04-21

### Fixed

- **VIP Check showed "(not configured)" for Primary/Secondary** — `execute_command()`
  used flat keys `CONFIG.get("primary_ip")` but `CONFIG` is nested as
  `CONFIG["primary"]["ip"]`. Fixed in `vip_check`, `keepalived_status`, and
  `keepalived_logs` handlers.
- **Keepalived buttons visible on monitor server despite being non-functional** —
  availability check used `which keepalived` (installed but inactive), now uses
  `systemctl is-active keepalived` (exit 0 only when actually running). CSS
  changed from `opacity: 0.4` to `display: none` so buttons are fully hidden.
- **Keepalived installed on dedicated monitor server by `setup.py`** — monitor
  does not participate in VRRP and has no need for keepalived. Added `role`
  parameter to `install_remote_dependencies()`: `role="monitor"` excludes
  keepalived from the package list; `role="pihole"` keeps it. Both call-sites
  updated accordingly.

## [0.18.4] - 2026-04-21

### Improved

- **System Commands panel: disabled unavailable buttons** — the dashboard now
  calls `GET /api/commands/available` on startup and disables the
  `Keepalived Status` and `Keepalived Logs` buttons (with label _Pi-hole node
  only_) when keepalived is not installed on the monitor server. A new
  backend endpoint checks for the `keepalived` binary and log file.
- **Recent System Events is now scrollable** — the events list is capped at
  420 px with `overflow-y: auto` so long event histories no longer push
  the rest of the page down.

## [0.18.3] - 2026-04-21

### Fixed

- **`dnsWarnMs is not defined` crash in dashboard** — `dnsWarnMs` was declared
  as a local variable inside `updateStatus()` but referenced inside `updateNode()`
  which has a separate scope, causing a `ReferenceError` on every poll cycle and
  leaving the dashboard blank. Fixed by passing `dnsWarnMs` as an explicit
  parameter to `updateNode()`.

## [0.18.2] - 2026-04-21

### Fixed

- **`dns_latency_warn_ms` missing from API response** — added `dns_latency_warn_ms`
  field to `StatusResponse` Pydantic model so FastAPI no longer strips it from
  serialized responses; the frontend now reliably receives the configured threshold.
- **`/api/debug/override/status` returns 200 when DEBUG_MODE is disabled** — endpoint
  no longer raises `HTTPException(403)` during dashboard polling (every 10s), which
  caused continuous error logs and unnecessary traffic. It now always returns 200
  with `{"debug_mode": false, "overrides": {...}}`.
- **`asyncio.get_event_loop()` → `get_running_loop()`** — replaced all deprecated
  `asyncio.get_event_loop().time()` calls inside async functions with
  `asyncio.get_running_loop().time()` to avoid deprecation warnings on Python 3.10+
  and ensure correct loop binding.

## [0.18.1] - 2026-04-21

### Fixed

- **test-mode-banner can't get stuck visible** — when the debug override status
  request returns non-2xx (e.g. 403 when `DEBUG_MODE` is disabled) or throws
  (network error, endpoint not found), the dashboard now explicitly hides the
  `#test-mode-banner` instead of leaving the previous display state in place.
- **DNS slow threshold uses server-side value** — the dashboard no longer
  hard-codes `500 ms` as the "DNS Slow" threshold. The configured
  `DNS_LATENCY_WARN_MS` value is now returned by `/api/status` as
  `dns_latency_warn_ms` and used for all tooltip, status-dot, and label
  comparisons in the frontend.
- **DNS "restored" event no longer fires on failure** — when a node was
  latency-degraded and DNS then goes offline (`dns_ok=False` or
  `latency=None`), the degraded flag is now cleared silently instead of
  logging a misleading "DNS latency restored" success event.
- **Debug overrides gated by `DEBUG_MODE`** — the override-application block
  in the polling loop now only runs when `DEBUG_MODE=True`, preventing stale
  entries in `_debug_overrides` from affecting health state when debug mode
  is disabled.
- **`check_dns()` return type annotation** — return type updated from the
  untyped `tuple` to the concrete `Tuple[bool, Optional[float]]` matching the
  docstring and actual return values.

## [0.18.0] - 2026-04-21

### New

- **`pisen api` command** — new `pisen api` / `pisen -A` subcommand fetches live status
  directly from the monitor API over HTTP, displaying VIP, MASTER/BACKUP state,
  FTL + DNS health, DNS latency, query stats and DHCP lease count per node.
  Reads `API_KEY` automatically from the deployed `.env`. Requires no extra
  dependencies (uses stdlib `urllib` only).
- **DNS latency health check** — `check_dns()` now measures response time in addition
  to success/failure. A configurable threshold (`DNS_LATENCY_WARN_MS`, default 500 ms)
  triggers a `warning` event when DNS is slow but still resolving. The dashboard
  shows a yellow "DNS Slow (X ms)" status dot instead of the normal green dot.
  Latency is also exposed via `dns_latency_ms` in `/api/status` per node.
  Recovery is logged automatically when latency drops back below the threshold.
  Configurable via `DNS_LATENCY_WARN_MS` in `.env`.
- **Test / simulate-outage mode** — new `POST /api/debug/override` endpoint lets
  operators force a node to appear offline without touching real Pi-holes. Useful
  for safely testing failover logic. Gated behind `DEBUG_MODE=true` in `.env`
  (disabled by default), requires API key, and auto-expires after 10 minutes.
  `GET /api/debug/override/status` shows active overrides and remaining TTL.
  Dashboard shows a warning banner while any override is active.

### Improved

- **Dynamic copyright year in `pisen --version`** — copyright string now shows
  `© 2025-YYYY` with the current year instead of a hardcoded static year.

### Fixed

- **curl flags in install docs** — replaced `curl -sL` (silently ignores HTTP errors)
  with `curl -fsSL` / `curl -fL --show-error` across README and installation guides,
  so download failures produce a clear error instead of a confusing tar/gzip message.

### Documentation

- **CLI docs updated** — `docs/usage/cli-tool.md` now lists `pisen api` (`-A`) with
  an example output block.

### Tests

- **`tests/test_dns_latency.py`** — 10 unit tests covering `check_dns()` return type,
  success paths (latency rounded, multiple IPs), and all failure paths (nonzero exit,
  empty stdout, whitespace-only, timeout, OS error, unexpected exception).
- **`tests/test_debug_override.py`** — 12 unit tests covering debug override constants,
  state dict mutation (set, pop, clear, independent nodes), and TTL expiry logic.

## [0.16.9] - 2026-04-21

### Improved

- **Dashboard metric labels clarified** — header lease pill now explicitly
  shows `DHCP Leases (MASTER)` and node metric label now shows
  `Clients Today`, making clear that DHCP lease count and DNS client count
  represent different data sources.

## [0.16.8] - 2026-04-15

### Security

- **DHCP disabled on world-writable .env** — when `keepalived_notify.sh`
  detects a world-writable `/etc/keepalived/.env` and refuses to source it,
  `DHCP_ENABLED` is now explicitly set to `false` instead of falling through
  to the `true` default. Prevents DHCP from running with a potentially
  compromised configuration.

### Fixed

- **Octal-safe IP validation in sync script** — `validate_ip()` now uses
  `10#$octet` to force base-10 arithmetic, preventing bash from interpreting
  leading-zero octets (e.g., `08`, `09`) as invalid octal numbers.
- **SSH known_hosts atomic updates** — `systemd/pihole-monitor.service`
  `ReadWritePaths` now grants write access to the `.ssh` directory (not just
  the `known_hosts` file), allowing OpenSSH’s temp-file + rename pattern to work.
  Private key remains protected via `ReadOnlyPaths`.
- **Defensive JSON parsing for notify_settings.json** — `setup.py` now validates
  that `existing` and `existing["system"]` are dicts before assigning
  `dhcp_failover`, preventing `TypeError` on corrupt but valid JSON files.
  Applied to both local and remote deploy paths.
- **SSH port respected for remote settings read** — the direct `ssh` call
  in remote deploy now includes `-p port` and `StrictHostKeyChecking=no`,
  matching the behavior of `remote_exec()`.
- **Curl failures now logged** — all 5 notification curl calls in
  `keepalived/scripts/notify.sh` now log failures via `logger -t pihole-sentinel`
  instead of silently discarding errors.
- **Test module loader guard** — `test_mock_pihole_dns.py` now asserts that
  `spec_from_file_location` returns a valid spec before using it.
- **Integration test robustness** — `_docker_is_running()` now catches
  `requests.RequestException` (not just `ConnectionError`) and `reset_mocks`
  fixture explicitly depends on `require_docker` to guarantee execution order.

### Documentation

- **TODO_USER.md** version reference updated.
- **Testing docs** — added missing `test_vip_status_present` and
  `test_history_entries_have_fields` to integration test table.
- **API docs full rewrite** — removed duplicate/conflicting `/api/status`,
  `/api/history`, and `/api/events` sections. Fixed response schemas to
  match actual code output. Added missing `/api/settings/system` endpoint.
- **Setup menu options** — corrected quick-start.md (was 5 options, now 4)
  and README.md (uninstall is option 4, not 6) to match actual setup.py.
- **CLAUDE.md endpoint paths** — fixed 3 incorrect API paths
  (`/api/notification_settings` → `/api/notifications/settings`, etc.).
- **testing.md** — fixed curl example using wrong endpoint path.
- **CLI tool docs** — added `pisen sync`, `pisen sync --run`, and short
  flags (`-s`, `-l`, `-v`, `-d`, `-H`, `-t`, `-S`) to cli-tool.md.
- **Download commands** — unified to `git clone` across README, quick-start,
  and existing-setup guides (removed fragile GitHub API tarball method).
- **README.md** — updated version reference from 0.16.6 to 0.16.8.
- **.env.example** — added `TRUST_PROXY_HEADERS`, `EVENT_DEBOUNCE_SECONDS`,
  and `NOTIFY_CONFIG_PATH` advanced settings.
- **API code examples** — fixed Python, Bash, and JavaScript examples to
  use correct field names (`vip` string, `dhcp_leases`, event keys).

## [0.16.7] - 2026-04-15

### Fixed

- **DHCP misconfiguration false positive at startup** — the DHCP warning
  debounce timer now initializes to current time instead of zero, giving
  keepalived 5 minutes after monitor startup to complete VRRP negotiation
  before flagging DHCP misconfigurations. Prevents the spurious
  "DHCP misconfiguration: Primary is MASTER but DHCP is DISABLED" warning
  that appeared in the event list on every fresh start.

## [0.16.6] - 2026-04-15

### New

- **UDP DNS mock responder** — `docker/mock-pihole/mock_pihole.py` now serves
  real DNS A-record responses on UDP:53 via `build_dns_response()`. Monitor
  `dig` checks now pass in the Docker test environment (closes F4).
- **DNS integration tests** — 2 new integration tests validating monitor DNS
  status (resolving + failure) and 3 unit tests for the DNS response builder.

### Fixed

- **`pisen` shell command hardening** — removed dynamic shell interpolation for
  VIP output display and now print matching lines directly from `ip addr`
  command output. This reduces command-injection surface from config-derived values.
- **Notification HTTP failures no longer silently ignored** — all `curl` calls
  in `keepalived/scripts/notify.sh` now use `--fail -sS` so 4xx/5xx responses
  return non-zero status and expose failures to script-level error handling.

### Improved

- **Docker security intent made explicit** — added clear comments in Dockerfiles
  that production `sentinel-node` requires root for keepalived/VRRP networking,
  while mock/fake-client images are test-only.

### Documentation

- **HTTPS / reverse proxy guidance** — Nginx and Caddy example configs added to
  README with `TRUST_PROXY_HEADERS` opt-in explanation (closes D3).
- **Testing guide refreshed** — updated to 243 tests across 12 files, coverage
  targets updated (monitor.py 24%, setup.py 17%, overall 20%).
- **API docs example cleanup** — removed stale beta-style release URL examples
  to keep update-check documentation aligned with current versioning strategy.

## [0.16.5] - 2026-04-15

### Fixed

- **`StatusResponse` missing `dhcp_failover` field** — `/api/status` returned
  `dhcp_failover` in the dict but `StatusResponse` did not define it, causing
  FastAPI to strip it from every response. Dashboard DHCP toggle state now
  persists correctly across page reloads.
- **Rate limiter trusted `X-Forwarded-For` unconditionally** — clients could
  spoof the header to bypass rate limits and cause unbounded memory growth in
  the rate-limit store. Header is now only honoured when `TRUST_PROXY_HEADERS=true`
  is explicitly set in `.env`.
- **`setup.py` overwrote `notify_settings.json` on re-deploy** — existing
  Telegram, Discord, and other notification settings were wiped when re-running
  setup with DHCP disabled. Now merges only `system.dhcp_failover` and preserves
  all other keys (local and remote deploy).
- **SSH `known_hosts` blocked by `ReadOnlyPaths` in systemd unit** — the
  `.ssh` directory was made fully read-only, preventing SSH from writing
  `known_hosts` on first connection. Now only the private key file is protected;
  `known_hosts` has a dedicated `ReadWritePaths` entry.
- **`validate_ip` in `sync-pihole-config.sh` accepted invalid octets** —
  `999.999.999.999` passed validation. Each octet is now checked against the
  0-255 range after the regex match.
- **`DHCP_ENABLED` had no default in `keepalived_notify.sh`** — if
  `/etc/keepalived/.env` was missing or the variable unset (pre-existing
  installs), DHCP control was silently skipped. Default is now `true` for
  backward compatibility.
- **Unconditional "Preserved" log messages in sync script** — `sync-pihole-config.sh`
  logged "Preserved secondary pwhash/domain/cert" even when no matching line was
  found in the live config. Log messages are now gated on actual replacements.
- **Unused `encoded_message` variable in `keepalived/scripts/notify.sh`** —
  the Telegram send function computed a URL-encoded message via an extra `curl`
  call but never used it. Removed; `--data-urlencode` handles encoding already.

### Changed

- **`_get_client_ip()` now requires opt-in for proxy header trust** — set
  `TRUST_PROXY_HEADERS=true` in `.env` if the monitor runs behind a reverse proxy.

### Documentation

- **`requirements-dev.txt`** — added `requests>=2.31.0` for integration tests.

## [0.16.4] - 2026-04-15

### Fixed

- **DHCP failover default changed from `True` to `False`** — new installations
  and upgraded setups without a saved `dhcp_failover` setting no longer assume
  DHCP is in use. This eliminates false "DHCP Misconfigured ⚠️" warnings on
  startup for users who do not use DHCP on their Pi-holes. The auto-detection
  system (3 consecutive polls, ~30s) will automatically enable DHCP monitoring
  when it detects DHCP is active on at least one Pi-hole.

## [0.16.3] - 2026-04-12

### New

- **Docker integration test suite** — 16 end-to-end tests validating the full
  monitoring pipeline (mock Pi-hole → monitor polling → status API → event
  logging). Tests cover: FTL failure/recovery, DHCP state, stats reporting,
  VIP fields, event debounce, DHCP leases, and history endpoint.
- **`make docker-integration` target** — runs integration tests against Docker
  mock environment (`docker-compose.test.yml`).
- **`EVENT_DEBOUNCE_SECONDS` env var** — event debounce delay now configurable
  (default: 30s). Docker test environment uses 5s for faster test cycles.
- **Visual testing checklist** in `docs/development/testing.md` — V1-V5
  verification procedures for Docker test environment.

### Fixed

- **`PiHoleStatus` Pydantic model missing stats fields** — `queries`, `blocked`,
  and `clients` were computed in the status endpoint but stripped by the response
  model. Now included in the schema and visible in `/api/status`.
- **Mock Pi-hole reset incomplete** — `/mock/reset` endpoint did not restore
  `dhcp_enabled` and `dns_working` to their environment defaults, causing state
  bleed between tests.
- **Docker healthcheck used removed endpoint** — `Dockerfile.dev` healthcheck
  called `/api/version` which requires auth; changed to `GET /`.
- **`make test` ran integration tests** — unit test target now excludes
  `@pytest.mark.integration` tests to prevent long waits when Docker is running.

## [0.16.2] - 2026-04-12

### Fixed

- **Critical: DHCP auto-detection disabled failover during Pi-hole outage** —
  When a Pi-hole's API was unreachable (FTL crash, network issue, restart),
  the DHCP status defaulted to `False`, causing the monitor to incorrectly
  conclude "DHCP not in use" after 30 seconds and push `DHCP_ENABLED=false`
  to keepalived — disabling failover exactly when it was needed most.
  Fix: API failures now return `None` (unknown) instead of `False`. The
  auto-detection skips polls with incomplete data and only acts on confirmed
  API responses from both Pi-holes.

## [0.16.1] - 2026-04-12

### Security

- **Shell injection prevention in sync script** — Added `validate_ip()` function
  with regex validation for `PRIMARY_IP` and `SECONDARY_IP` in
  `sync-pihole-config.sh`. Rejects malformed values before they reach rsync/ssh
  commands.
- **Config file permission validation** — `notify.sh`, `keepalived_notify.sh`,
  and `check_dhcp_service.sh` now refuse to source configuration files that are
  world-writable, preventing arbitrary code execution via tampered `.env` or
  `notify.conf` files.
- **Safe curl parameter encoding** — Notification script (`notify.sh`) now uses
  `--data-urlencode` for Telegram and Pushover API calls, and `--data-raw` for
  Ntfy, preventing shell metacharacter injection via notification messages.
- **Template injection prevention** — Notification templates are validated before
  `format_map()` processing. Only simple `{varname}` placeholders are allowed;
  attribute access (`{x.y}`), indexing (`{x[0]}`), and format specs are blocked.
- **Proxy-aware rate limiting** — Rate limiter now checks `X-Forwarded-For`
  header to correctly identify clients behind reverse proxies. Previously all
  proxied requests counted as one IP, making rate limiting ineffective.

## [0.16.0] - 2026-04-12

### New

- **Automatic DHCP failover detection** — Monitor now auto-detects whether DHCP
  is in use by polling both Pi-holes' API. No manual toggle needed. State changes
  require 3 consecutive identical readings (30s debounce) to prevent flip-flopping.
- **SSH push of DHCP config** — When DHCP detection state changes, monitor pushes
  `DHCP_ENABLED=true/false` to `/etc/keepalived/.env` on both Pi-holes via SSH.
  No keepalived restart needed (scripts source .env dynamically).
- **DHCP status indicator** — Dashboard toggle replaced with read-only indicator
  showing "DHCP Active" (green) or "DHCP Not Used" (grey), auto-detected from
  Pi-hole API responses.
- **SSH key deployment** — `setup.py` copies SSH key to monitor server and adds
  SSH environment variables to `.env` for automated DHCP config push.
- **Always include DHCP scripts** — Keepalived config now always includes DHCP
  health check scripts (they exit 0 gracefully when DHCP is disabled), allowing
  DHCP to be enabled later without regenerating keepalived.conf.

### Fixed

- **Bug: Dashboard stats showing 0** — Fixed Pi-hole v5 API field names
  (`dns_queries_today`, `ads_blocked_today`, `unique_clients`) replaced with
  Pi-hole v6 field names (`queries.total`, `queries.blocked`, `clients.total`).

### Security

- **Shell injection in setup.py** — Replaced `bash -c "echo '...'"` patterns in
  both local and remote deploy with safe alternatives (`sudo tee` with stdin,
  `tempfile` + `remote_copy`).
- **SSH key exposure in /tmp/** — SSH key now gets `chmod 600` immediately after
  copy to staging directory, and is removed right after placement in final
  location. Added `finally` block for cleanup on deployment failure.
- **Generated configs world-readable** — Config files containing passwords and
  API keys are now created with `os.open(..., 0o600)` instead of `open()`,
  preventing other system users from reading credentials.
- **DoS via /api/history** — Hours parameter capped to 720 (30 days) to prevent
  memory exhaustion from unbounded database queries.

## [0.15.0] - 2026-04-12

### New

- **DHCP failover toggle on dashboard** — Users who don't run DHCP on their
  Pi-holes can now disable DHCP failover monitoring with a single click on
  the main dashboard. When disabled:
    - No more "DHCP Misconfigured ⚠️" warnings in the event log
    - Node cards show "DHCP N/A" instead of misconfiguration warnings
    - Leases pill is dimmed in the header
    - keepalived stops toggling DHCP on state transitions
    - A banner shows the exact commands to apply the change on the Pi-holes
- **System settings API** — New `GET/POST /api/settings/system` endpoints for
  persistent system-wide settings (currently: `dhcp_failover` toggle).
  Settings are stored in `notify_settings.json` under the `system` key.

### Fixed

- **Bug: `DHCP_ENABLED` missing from keepalived .env** — `setup.py` now writes
  `DHCP_ENABLED=true/false` to the generated keepalived environment files.
  Previously `check_dhcp_service.sh` expected this variable but it was never
  written, causing the DHCP health check to always exit 0.
- **keepalived_notify.sh unconditionally toggling DHCP** — The script now
  reads `DHCP_ENABLED` from `/etc/keepalived/.env` and skips `dhcp_control.sh`
  when DHCP failover is disabled.

## [0.14.3] - 2026-04-12

### Fixed

- **Event debounce for sync-related flapping** — When the config sync timer
  restarts Pi-hole FTL on the secondary (~12-32 s), the monitor no longer
  floods the event log with "went OFFLINE / is back ONLINE / Pi-hole is back
  UP" events. A node must stay offline for 30 seconds before an event is
  logged. Transient outages (< 30 s) are suppressed silently.
- **Orphaned "Pi-hole service is back UP" events** — When a node goes offline,
  `pihole=False` is a side-effect of unreachability. Recovery no longer
  generates a spurious "Pi-hole service is back UP" event unless a
  corresponding "Pi-hole service is DOWN" was actually logged.
- **False pihole/DNS state transitions** — `previous_pihole` and
  `previous_dns` tracking variables are now only updated when the node is
  online, preventing false transitions from offline→online recovery.

### Improved

- **Unified event + notification debounce** — Events and notifications now
  share the same debounce pipeline: 30 s event debounce + 30 s notification
  delay = ~60 s total (previously: events were immediate, notifications
  delayed 60 s). This eliminates dashboard event spam while keeping the
  same total notification delay.

## [0.14.2] - 2026-03-30

### Security

- **Sync: secrets no longer exposed in process args** — pwhash, domain, cert,
  and upstreams preserve blocks now read values directly from the live TOML file
  via python3 heredocs instead of passing them as command-line arguments
  (previously visible in `ps` output and audit logs on the secondary host)

### Fixed

- **port67_bound() false positive** — tightened grep from `:67` to `:67\b` to
  avoid matching ports like 6700 or 6789
- **SYNC_MAX_BACKUPS validation** — now validated as numeric with sane range
  (1–100, default 3); prevents arithmetic errors under `set -e`
- **Stale version references** — updated PLAN.md and TODO_USER.md from
  v0.12.5-beta.7 to current version
- **validate_ip test comment** — corrected "rejected by regex" to
  "rejected by ipaddress.ip_address()"
- **Changelog --auto wording** — changed "nonexistent" to "undocumented" since
  the flag exists in the script but was missing from user docs

## [0.14.1] - 2026-03-30

### Fixed

- **Critical: DHCP active state not preserved during sync** — sed patterns used
  `^active = ` anchor which failed on Pi-hole v6 TOML files where keys are
  indented with 2 spaces. Fixed all 10 sed patterns in sync-pihole-config.sh to
  use `^[[:space:]]*` prefix for `active`, `listeningMode`, and `upstreams` keys.
  This caused the secondary Pi-hole's DHCP to be set to active after every sync,
  creating a dual-DHCP conflict.

## [0.14.0] - 2026-03-30

### New

- **Pi-hole Stats** — node cards now show Queries, Blocked (%), and Clients
  from Pi-hole API (in-memory, no DB overhead)
- **Chart redesign** — mixed chart with colored background bands (green=Primary
  MASTER, orange=Secondary MASTER) and DHCP lease line overlay; custom Canvas
  plugin for smooth rendering
- **Header redesign** — compact single-row header with inline SVG logo, pill
  badges for VIP/Leases/Updated, and settings icon

### Improved

- **Status labels** — clearer dashboard terminology: FTL Running/Down, VIP
  Assigned/—, DHCP Active/Standby/Misconfigured, DNS Resolving/Failing
- **Dark mode** — fixed low-contrast text in status items, events, chart, header,
  and footer elements
- **Time selector** — logical intervals: 15m, 1h, 6h, 24h, 7d, 30d (was 15m,
  30m, 24h, 7d, 30d)
- **System Commands** — Recent Events shows newest first; VIP Check returns
  summary instead of full dump; Keepalived Status/Logs explain when service runs
  on Pi-holes not monitor
- **Social preview** — redesigned as dashboard mockup with dark theme, node
  cards, chart, and feature list; updated version and Pi-hole 6.0+ requirement

### Fixed

- **History API** — now returns online, pihole, dns, dhcp_leases per node
  (was only primary/secondary state)

## [0.13.0] - 2026-03-29

### Improved

- **Documentation overhaul** — quick-start.md fully rewritten: removed obsolete
  manual API key steps (setup.py handles this automatically), added DHCP
  troubleshooting, corrected endpoint references.
- **API docs** — added `/api/commands/{command_name}` endpoint with all 6
  available system commands. Updated API key section (auto-generated by setup.py).
- **Sync docs** — removed undocumented `--auto` flag from user guide, updated IP configuration to
  reference `/etc/pihole-sentinel/sync.conf` instead of `/etc/environment`.
- **CLI tool docs** — expanded with command table, example output, and install
  instructions.
- **README.md** — fixed `pisen sync --run` (doesn't exist) → `systemctl start
pihole-sync.service`.

### Fixed

- **pisen CLI** — removed hardcoded development path from
  version file lookup; now uses `Path(__file__)` relative resolution with
  production fallback.

### Documentation

- **Versioning rule** — PATCH ceiling: after `x.y.9`, bump to `x.(y+1).0`.
  Never use double-digit patch numbers to avoid sorting/readability confusion.

## [0.12.9] - 2026-03-29

### Fixed

- **DHCP failover: port 67 now reliably binds/unbinds** — `dhcp_control.sh` now
  checks both TOML config and actual port state. If FTL inotify misses the config
  change (e.g. after cold boot), the script falls back to `systemctl restart pihole-FTL`.
  Wait loop increased from 5s to 15s + 10s fallback.
- **Settings icon SVG corrected** — gear icon was incomplete (missing right-side
  teeth), now uses the full Feather Icons settings path.

## [0.12.8] - 2026-03-29

### Fixed

- **Dashboard: "Server Online" text no longer static** — label now dynamically switches
  to "Server Offline" when the node is unreachable. Previously the green/red dot changed
  but the text always said "Server Online".

## [0.12.7] - 2026-03-29

### Improved

- **IP validation rejects non-routable addresses** — `validate_ip()` now rejects
  unspecified (`0.0.0.0`), multicast (`224.0.0.0/4`), and reserved (`240.0.0.0/4`,
  `255.255.255.255`) addresses. Prevents impossible configurations in setup wizard.
  (Community feedback)
- **Dropped `-beta.x` version suffix** — `0.x.x` already signals pre-release per SemVer.
  Versioning is now plain `MAJOR.MINOR.PATCH`. Simplifies tags, releases, and workflow.

## [0.12.6-beta.6] - 2026-03-29

### Improved

- **IP validation rejects non-routable addresses** — `validate_ip()` now rejects
  unspecified (`0.0.0.0`), multicast (`224.0.0.0/4`), and reserved (`240.0.0.0/4`,
  `255.255.255.255`) addresses. Prevents impossible configurations in setup wizard.
  (Community feedback: unit test treated `0.0.0.0` as valid)

## [0.12.6-beta.5] - 2026-03-29

### Fixed

- **🔧 Python syntax error in sync preserve heredoc** — `f.write(live_pw + '\n')` had
  a literal newline instead of the `\n` escape sequence, causing `SyntaxError: unterminated
string literal` when the sync timer ran. The pwhash and upstreams python blocks were
  affected. Also fixed `$STAGED` being hardcoded in the python `open()` call instead of
  passed via `sys.argv[2]`. Sync now completes successfully end-to-end.

## [0.12.6-beta.4] - 2026-03-29

### Fixed

- **🔧 FTL restart loop eliminated** — `dhcp_control.sh` no longer runs
  `systemctl restart pihole-FTL` when toggling DHCP. Pi-hole FTL v6 auto-detects
  TOML config changes via inotify and binds/unbinds port 67 without restart.
  This eliminates the cascade: DHCP toggle → FTL restart → health check fails →
  keepalived flaps → other node takes over → repeat.
  Added port-binding verification loop (waits up to 5s for port 67 to bind/unbind).

### Security

- **🔒 Sync now preserves `webserver.domain` and `webserver.tls.cert`** — previously
  the sync would overwrite the secondary's hostname (`pihole2.home` → `pihole1.home`)
  and TLS certificate path, causing SSL/TLS domain mismatch warnings and potentially
  breaking HTTPS access to the secondary node.

## [0.12.6-beta.3] - 2026-03-29

### Security

- **🔒 Complete rewrite of node-specific value preservation in `sync_to_secondary()`** —
  beta.2's heredoc fix had three remaining flaws:
    1. **Quoted heredoc blocked `PIHOLE_DIR`**: `<< 'REMOTE_PWHASH'` prevented variable expansion,
       so `${PIHOLE_DIR}` was a literal string on the remote — grep found nothing.
    2. **sed corrupted hash**: the BALLOON-SHA256 hash contains `$`, `&`, `|` which are special
       in sed replacement strings — hash was silently mangled.
    3. **Staging file permissions**: rsync preserved source ownership (`pihole:pihole` 644),
       making `/tmp/pihole.toml.new` unwritable in some contexts + readable by all users.

    **Fix**: single quoted heredoc with `PIHOLE_DIR` passed via env; python3 for all values
    containing special characters (pwhash, upstreams); `chown root:root && chmod 600` on
    staging file immediately after rsync. Verified end-to-end on live Pi-holes.

### Removed

- **🗑️ `API.md`** — duplicate of `docs/api/README.md`
- **🗑️ `AUDIT_REPORT_20251116.md`** — obsolete audit from November 2025, no longer relevant

## [0.12.6-beta.2] - 2026-03-29

### Security

- **🔒 pwhash preservation now runs entirely on the secondary node** — the previous fix (beta.1)
  had two flaws:
    1. **Correctness bug**: the bcrypt hash (`$2y$10$...`) was stored in a local bash variable and
       interpolated into a double-quoted SSH command string. Bash expanded `$2` and `$10` as
       positional parameters (empty), silently corrupting the hash and leaving the password
       unrestorable.
    2. **Security bug**: the hash was briefly stored in a local shell variable and embedded as a
       command-line argument, making it visible in `ps aux` and SSH audit logs.

    **Fix**: the extraction and sed restore now run in a single heredoc on the remote machine.
    The hash never leaves the secondary node — not as a command argument, not as a local
    variable, not in any log.

## [0.12.6-beta.1] - 2026-03-29

### Fixed

- **🐛 Secondary Pi-hole web password overwritten by sync** — `sync_to_secondary()` copied the
  entire `pihole.toml` from primary to secondary as a base file, then only restored `dhcp.active`,
  `upstreams`, and `listeningMode`. The `[webserver.api] pwhash` (bcrypt password hash) was never
  preserved, causing the secondary's web UI password to be silently replaced with the primary's
  password on every sync run. The secondary's `pwhash` is now always saved and restored.

## [0.12.5-beta.10] - 2026-03-29

### Fixed

- **🐛 Config sync no longer overwrites secondary's upstream DNS** — when syncing the `[dns]` section
  of `pihole.toml`, the secondary's `upstreams` value (e.g. `["127.0.0.1#5335"]` for unbound)
  is now preserved. Previously, the primary's upstream DNS was pushed to the secondary, causing
  DNS failures on the secondary after a failover when using a local resolver like unbound.
- **🐛 `sync_to_secondary()` now section-based** — previously used a whole-file rsync that only
  preserved `dhcp.active`. Now uses the same section-based approach as `sync_from_primary()`,
  preserving `upstreams`, `listeningMode`, and `dhcp.active` on the secondary.
- **🐛 `SYNC_CONFIG_DNS_EXCLUDE_UPSTREAMS`** variable added (default: `true`) — configurable via
  `/etc/pihole-sentinel/sync.conf` and written by `setup.py`.

## [0.12.5-beta.9] - 2026-03-29

### Improved

- **🔧 Deployment success screen simplified** — removed verbose status commands and failover test
  instructions (moved to README). Screen now shows dashboard URL, essential log commands, and
  a prominent warning when built-in sync is disabled but DHCP is active, reminding the user
  to use nebula-sync, gravity-sync, or similar to keep nodes in sync.

## [0.12.5-beta.8] - 2026-03-29

### Improved

- **🔧 Config sync is now optional in setup** — the setup wizard now asks "Enable built-in config
  sync? (Y/n)" before the interval question. Answering `n` skips the sync deployment step
  entirely, for users who already use nebula-sync, gravity-sync, or a similar solution.
  Defaults to `Y` (enabled) for backward compatibility.

## [0.12.5-beta.7] - 2026-03-29

### Security

- **🔒 `sudo -n` for non-root SSH users** — `_s(user)` helper now returns `"sudo -n "` instead of
  `"sudo "`. The `-n` flag makes sudo fail immediately (exit 1) when a password would be required,
  preventing silent hangs over non-TTY SSH sessions where a password prompt can never be answered.
  Non-root SSH users must still have passwordless sudo (`NOPASSWD`) configured.
- **🔒 MITM warning during SSH key setup** — setup now prints a clear notice that
  `StrictHostKeyChecking=no` is in effect and that the script should only be run on a trusted
  network, so users are aware of the trade-off.

## [0.12.5-beta.6] - 2026-03-29

### Fixed

- **🐛 sync-pihole-config.sh:** backup rotation was missing on secondary node — every 10-minute sync
  created a new tar.gz (including gravity.db) without ever deleting old ones, causing disk full.
- **🐛 sync-pihole-config.sh:** `SYNC_MAX_BACKUPS` variable added (default: 3) to control how many
  backups are kept on both primary and secondary nodes.
- **🐛 setup.py:** `SYNC_MAX_BACKUPS=3` now written to generated `sync.conf`.

## [0.12.5-beta.5] - 2026-03-29

### Improved

- **🔧 Conditional sudo for non-root SSH users** — added `_s(user)` helper that returns `"sudo "` when the SSH user is not root and an empty string when it is. All privileged remote commands in `install_remote_dependencies()`, `configure_timezone_and_ntp()`, `deploy_monitor_remote()`, and `deploy_keepalived_remote()` now use this helper instead of always or never prepending `sudo`. Root SSH users continue to work as before without any sudo overhead.

## [0.12.5-beta.4] - 2026-03-29

### Fixed

- **🐛 SSH deployment with non-root user** — all privileged remote commands in `setup.py` now use `sudo`. Previously, `install_remote_dependencies()`, `configure_timezone_and_ntp()`, `deploy_monitor_remote()`, and `deploy_keepalived_remote()` ran commands like `apt-get`, `useradd`, `mkdir /opt/...`, `cp /etc/...`, `chown`, `chmod`, and `systemctl` without `sudo`, causing them to fail silently with exit code 100 when the SSH user was not root. The script defaults to SSH user `root` but non-root users with passwordless sudo are now supported.
- **🐛 apt-get update error visibility** — stderr is no longer suppressed (`>/dev/null` instead of `>/dev/null 2>&1`) so permission errors and repository failures are visible when `apt-get update` fails.

## [0.12.5-beta.3] - 2026-03-28

### Changed

- **📚 Release workflow:** removed prerelease detection step; prerelease flag is now always false (release.yml).

## [0.12.5-beta.2] - 2026-03-28

### Changed

- **📚 Release workflow:** prerelease flag always set to false in GitHub Release step (release.yml).

# Changelog

## Legend

- 🎉 New feature
- 🔧 Improvement / Enhancement
- 🐛 Bug fix
- 🔒 Security update
- 📚 Documentation / Changed
- ⚠️ Breaking change
- 🗑️ Removed / Deprecated

All notable changes to Pi-hole Sentinel will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.12.5-beta.1] - 2026-03-28

### Improved

- **🔧 Release workflow:** whitespace opgeschoond, stapnaam verbeterd, tweede tarball toegevoegd voor stabiele download-URL.
- **🔧 Installatie-instructies:** README.md vereenvoudigd, download en setup nu in één stap, minder kans op fouten.

## [0.12.4-beta.10] - 2026-03-28

### Improved

- **🔧 Release workflow triggers on main merge** — release.yml no longer requires manual tags. Automatically creates git tag, clean tarball, and GitHub Release when code is merged to main. Skips if tag already exists.

## [0.12.4-beta.9] - 2026-03-28

### Fixed

- **🐛 API docs auth mismatch** — `/api/version` and `/api/client-config` were documented as unauthenticated but require `X-API-Key` in code. Updated docs and overview table to reflect actual auth requirements.
- **🐛 Version fallback stuck on "loading..."** — `loadVersionFallback()` in index.html and settings.html now sends `X-API-Key` header and falls back to "unknown" on failure instead of staying on "loading..." forever.
- **🐛 Stale version strings in API docs** — replaced all pinned version literals in docs/api/README.md with `<current version>` placeholders and linked header/footer to VERSION file.
- **🐛 TODO_USER.md version reference** — updated from v0.12.4-beta.7 to match current release.
- **🐛 CHANGELOG accuracy** — corrected beta.8 entry that incorrectly claimed "all" hardcoded versions were eliminated.

## [0.12.4-beta.8] - 2026-03-28

### Fixed

- **🐛 Removed most hardcoded version strings** — monitor.py, pisen CLI, and settings.html now read the version dynamically from the VERSION file. API docs use placeholder values instead of pinned versions to avoid staleness.

## [0.12.4-beta.7] - 2026-03-28

### Fixed

- **🐛 Config sync no longer overwrites web API password** — sync now uses section-based TOML merging instead of copying the entire pihole.toml. Only `[dhcp]` and `[dns]` sections are synced (matching nebula-sync behavior). Web password, webserver settings, and other node-specific config are never touched.

### Improved

- **🔧 Sync options now match nebula-sync** — `SYNC_CONFIG` replaced with granular `SYNC_CONFIG_DHCP` and `SYNC_CONFIG_DNS` toggles. Old `SYNC_CONFIG=true` still works (enables both). Local DHCP active state and DNS listening mode are always preserved.

## [0.12.4-beta.6] - 2026-03-28

### Fixed

- **🐛 Chart.js SRI hash was truncated** — integrity hash was cut short, causing both primary and fallback CDN to fail. Charts now load correctly.

## [0.12.4-beta.5] - 2026-03-28

### Fixed

- **🐛 CSP blocked Chart.js fallback CDN** — added `cdnjs.cloudflare.com` to Content-Security-Policy script-src, fixing blank dashboard charts

## [0.12.4-beta.4] - 2026-03-28

### Fixed

- **🐛 Download URLs in install docs** — previous commands failed because `/releases/latest` ignores pre-releases and `wget` can't use shell wildcards in URLs. Now uses GitHub API `/releases` endpoint which works for both stable and beta releases.

## [0.12.4-beta.3] - 2026-03-28

### Fixed

- **🐛 Uninstall: removed invalid `pihole -a setdns` command** — this Pi-hole v5 command doesn't exist in v6, causing the full pihole help text to print during uninstall. DHCP state is preserved in pihole.toml after sentinel removal; no pihole command needed.

## [0.12.4-beta.2] - 2026-03-28

### New

- **🎉 Clean release tarballs** — `.gitattributes` export-ignore excludes dev/test files (docker/, tests/, CLAUDE.md, etc.) from `git archive` output
- **🎉 Automated GitHub Releases** — workflow automatically creates a git tag and GitHub Release with clean tarball on every merge to `main`

## [0.12.4-beta.1] - 2026-03-28

### Security

- **🔒 Rate limiting on all write endpoints** — POST endpoints for settings, commands, and snooze now rate-limited (20 req/min per IP)
- **🔒 Safe template formatting** — switched from `format(**vars)` to `format_map(defaultdict)` to prevent KeyError injection from malformed templates
- **🔒 Explicit state tracking** — replaced fragile `hasattr(monitor_loop, ...)` pattern with explicit state dict

### Improved

- **🔧 Database cleanup batching** — large DELETEs are now batched (5000 rows) with async yields between batches to prevent database locks during cleanup

## [0.12.3-beta.10] - 2026-03-28

### Security

- **🔒 SSRF protection** — webhook URLs (Discord, Ntfy, custom) are validated at save time and send time; blocks private/loopback/reserved IPs and non-HTTP schemes
- **🔒 Security headers** — all responses now include X-Content-Type-Options, X-Frame-Options, X-XSS-Protection, Referrer-Policy, and Content-Security-Policy
- **🔒 Auth on /api/version** — version endpoint now requires API key to prevent version enumeration
- **🔒 TOCTOU fix in dhcp_control.sh** — added flock-based file locking to prevent race conditions between concurrent enable/disable calls
- **🔒 Timezone injection hardening** — setup.py now uses `--` separator in timedatectl command to prevent option injection

## [0.12.3-beta.9] - 2026-03-28

### Fixed

- **🐛 Uninstall no longer re-asks IPs** — when choosing uninstall from the deployment menu (option 4), IPs already collected in earlier steps are reused instead of prompting again

## [0.12.3-beta.8] - 2026-03-28

### Improved

- **🔧 Monitor location default** — "Separate server" is now the default option (Enter to select)

## [0.12.3-beta.7] - 2026-03-28

### Improved

- **🔧 Required field validation** — all IP address inputs in setup and uninstall now reject empty values and validate format inline, preventing accidental blank entries

## [0.12.3-beta.6] - 2026-03-28

### Fixed

- **🐛 Cross-node SSH key read failure** — `subprocess.run` SSH call to read the public key from Pi-holes used `BatchMode=yes` without the installer's identity file (`-i key_path`), causing "failed to read key" error

## [0.12.3-beta.5] - 2026-03-28

### Improved

- **🔧 Uninstall UX simplified** — removed confusing "IP input method" / "last octet" flow; now asks plain IP addresses directly with clear prompts

## [0.12.3-beta.4] - 2026-03-28

### Fixed

- **🐛 Cross-node SSH auth failure** — `ssh_key_path` was not set before `_setup_cross_node_ssh` ran, causing `remote_exec` to fall back to `BatchMode=yes` without a key. Key path is now stored immediately after distribution.

## [0.12.3-beta.3] - 2026-03-28

### Fixed

- **🐛 Cross-node SSH setup** — setup.py now generates SSH keys on each Pi-hole and distributes public keys between them (primary ↔ secondary), enabling the sync script to SSH from pihole1 → pihole2
- Host key acceptance pre-configured to prevent first-sync hang on StrictHostKeyChecking prompt

## [0.12.3-beta.2] - 2026-03-28

### Fixed

- **🐛 pisen CLI not deployed** — `bin/pisen` is now copied to `/usr/local/bin/pisen` during keepalived deployment on both Pi-hole nodes

### Improved

- **🔧 Shared SSH password option** — setup now asks "Use the same SSH password for all servers?" (default: yes) to avoid entering the same password 2-3 times

## [0.12.3-beta.1] - 2026-03-28

### New

- **🎉 Config sync deployment** — setup.py now deploys sync service as step [4/4] in full SSH deployment
- **🎉 Configurable sync options** — per-feature toggles: gravity, custom DNS, CNAME, DHCP leases, pihole.toml config (all enabled by default)
- **🎉 Sync interval** — configurable during setup (default: every 10 minutes), replaces fixed 6-hour timer
- **🎉 `pisen sync`** — new CLI command to view sync status, config, and trigger manual sync (`pisen sync --run`)
- **🎉 Automatic IP injection** — PRIMARY_IP/SECONDARY_IP auto-configured in keepalived .env and sync.conf by setup.py

### Improved

- **🔧 Setup menu simplified** — deployment options reduced from 6 to 4 (full deploy, generate only, advanced, uninstall)
- **🔧 Sync script hardening** — IPs validated at startup, safe config parsing (no `source`), clear error on missing config
- **🔧 nebula-sync feature parity** — built-in sync now covers all nebula-sync capabilities including DHCP active state exclusion

### Security

- **🔒 CRITICAL:** API key no longer exposed via unauthenticated `/api/client-config` endpoint; key is now injected server-side via HTML meta tags
- **🔒 CRITICAL:** API key comparison uses `hmac.compare_digest()` for timing-safe verification
- **🔒 CRITICAL:** Generated API key written to secured file (mode 600) instead of plaintext log output
- **🔒 HIGH:** Sync agent token comparison is now timing-safe with startup warning when unset
- **🔒 HIGH:** `/internal/state-change` endpoint now requires sync token authentication
- **🔒 HIGH:** HTML-escape all event descriptions and command output rendered via `innerHTML`
- **🔒 HIGH:** Strip control characters (newlines, carriage returns) in bash config escape function
- **🔒 MEDIUM:** Restrictive file permissions (0o700/0o600) on generated configs and notification settings
- **🔒 MEDIUM:** Shell-quote timezone value and use heredoc for SSH public key distribution
- **🔒 MEDIUM:** Add SRI integrity hash to Chart.js CDN script tag

### Changed

- Consolidated testing documentation into one file: `docs/development/testing.md`
- Reduced and refocused `CLAUDE.md` to remove duplicated workflow/reference content
- Updated `PLAN.md` for `develop` branch context and English-only documentation text
- Cleaned `TODO_USER.md` by moving resolved items to `CHANGELOG.md`
- Simplified `CHANGELOG.md` by consolidating `0.12.2-beta.*` and `0.12.1-beta.*` details into session summaries
- Updated docs links to remove references to deleted testing files and removed CLAUDE anchor links

### Removed

- `dashboard/.env.test` from git tracking (sensitive env file)
- `merge-to-testing.sh` helper script (superseded by PR merge workflow)
- `docs/development/TESTING_WORKFLOW.md` (merged)
- `docs/development/TEST_COVERAGE_PLAN.md` (merged)

### Added

- Placeholder documentation for future installer container in `docker/sentinel-installer/README.md`

## [0.12.2] Session Summary - 2026-03-28

> Consolidates all `0.12.2-beta.1` through `0.12.2-beta.8` changes from one session.
> Individual beta entries are consolidated in this summary for readability.

### New

- **🎉 ⌨️ System Commands panel** — run `systemctl status`, last 200 log lines, VIP check,
  and last 500 DB events directly from the browser dashboard
- **🎉 ANSI colour rendering** in command output modal — `active (running)` green,
  `inactive (dead)` grey, `enabled` bold-green; OSC 8 hyperlinks rendered as `<a>` tags
- **🎉 Offline indicators** — Pi-hole Service / VIP / DNS / DHCP all turn grey with `(?)`
  when a server is unreachable (was incorrectly green/red based on stale data)

### Fixed

- **🐛 Fault debounce (60 s)** — brief FTL restarts (e.g. keepalived DHCP apply) no longer
  trigger spurious fault notifications
- **🐛 Paired recovery notifications** — every fault notification is guaranteed to be followed
  by a recovery notification once the issue resolves
- **🐛 Notifications when both Pi-holes offline** — HTTP session now uses Cloudflare (1.1.1.1) /
  Google (8.8.8.8) DNS via `aiodns`, bypassing the Pi-hole VIP so Telegram / Discord / etc.
  remain reachable when both nodes are down
- **🐛 keepalived / journalctl commands on monitor server** — graceful fallback messages with
  SSH commands to run on Pi-hole nodes; permission-denied journalctl shows the exact fix
- **🐛 Failover History** — recovery events shown alongside failover events (green tint + ✅)
- **🐛 SSH retry on exit 255** — `setup.py` retries up to 3× after keepalived stop causes brief
  SSH unavailability; added `ConnectTimeout` / `ServerAliveInterval` to all SSH calls
- **🐛 System Commands modal title** — was "undefined undefined"; endpoint now returns full
  `icon / description / exit_code / status / output` structured response
- **🐛 Test notification response** — `NotificationTestResponse` field mismatch fixed
- **🐛 Translations** — all Dutch table headers, log messages, and UI strings translated to English
- **🐛 System Commands card styling** — section was missing card background/border; now uses
  same `events-card` + collapsible structure as Failover History and Recent Events

---

## [0.12.1] Session Summary - 2026-03-28

> Consolidates all `0.12.1-beta.1` through `0.12.1-beta.10` changes.

### New

- **🎉 Pre-flight credential checks** — SSH + Pi-hole API validated on all servers before deployment
- **🎉 Automatic rollback** — if deployment fails, all already-deployed servers revert to backup
- **🎉 Uninstall option** — menu option 6 removes all Sentinel files from all servers
- **🎉 30 tests for setup.py** in `tests/test_setup.py` (21 unit + 9 Docker integration)
- **🎉 Startup notification** — `send_notification("startup")` on monitor boot (disabled by default)
- **🎉 Fault notifications** at all 4 detection points (host offline, service down per node)

### Fixed

- **🐛 VRRP v2** — `vrrp_version 3` → `2`; v3 does not support PASS auth or `preempt_delay`
- **🐛 Interface auto-detect** — keepalived config uses Pi-hole's interface, not installer machine's
- **🐛 `auth_pass` length** — 32 → 8 characters (keepalived PASS max)
- **🐛 `preempt_delay`** on MASTER node — removed (only valid on BACKUP); deployment now completes cleanly
- **🐛 Notification templates audit** — all event types (`failover`, `recovery`, `fault`, `startup`)
  corrected; `{reason}` variable wired through; reminder vars use stored context
- **🐛 `import time` missing** — monitor loop crashed every cycle on DHCP debounce line
- **🐛 SSH retry on exit 255** — 3× retry after keepalived stop causes brief SSH unavailability
- **🐛 `dnsutils` → `bind9-dnsutils`** fallback for Debian 12+
- **🐛 Progress bar formatting** — missing f-string, stray dots, leftover text after overwrite

---

## [0.12.0-beta.10] - 2026-03-28

### Fixed

- Without this fix: MASTER transition → `systemctl restart pihole-FTL` → health check fails → secondary takes over → secondary FTL restart → primary recovers and preempts back → FTL restart again → **infinite loop** that fully overloaded the Pi and caused it to lock up
- FTL is now only restarted when the DHCP state actually changes
- **🐛 keepalived primary config: `preempt_delay 60` added**
    - Primary now waits 60 seconds after FTL recovery before reclaiming MASTER from secondary
- **🐛 keepalived primary config: `fall 3→5` / `rise 2→3`**
- **🐛 check_pihole_service.sh: unnecessary `sleep 1` removed**
- **🐛 keepalived/pihole2/keepalived.conf: `weight -25 → -60` (aligned with generated config)**
- **🐛 setup.py generate_configs: secondary was not getting `preempt_delay`**

---

## [0.12.0-beta.9-setup] - 2026-03-28

### Fixed

- **🐛 setup.py: dependency install appeared to hang on dnsutils**
    - Added `DEBIAN_FRONTEND=noninteractive`, `NEEDRESTART_MODE=a`, `DPkg::Lock::Timeout=120`
    - Removed silent `-qq` output; added explicit timeout (30 min)

---

## [0.12.0-beta.9] - 2026-02-13

### Fixed

- Dashboard API key loading via `/api/client-config` to avoid hardcoded placeholders in HTML
- Failover notification master/backup name selection uses correct primary/secondary config
- Favicon arrow alignment in dashboard tabs

### Changed

- Dashboard HTML served as static files; UI now fetches client config at runtime
- Makefile test targets use `python3 -m pytest` for consistent invocation
- CI workflow and docs now reference only the root requirements file

### Removed

- Deprecated `docker/keepalived-sidecar/` directory
- Redundant `dashboard/requirements.txt` and empty `dashboard/.env`

**Version:** 0.12.0-beta.8 → 0.12.0-beta.9

---

## [0.12.0-beta.8] - 2026-02-06

### Fixed

- **🐛 index.html: System Commands JS outside `<script>` tag** — ~120 lines of JS were raw text in the HTML body, moved to the main `<script>` block
- **🐛 index.html: System Commands card nested inside footer** — Commands card and modal moved out of `<div class="footer">`, placed correctly as a standalone section
- **🐛 monitor.py: SnoozeResponse 500 error** — GET/POST/DELETE `/api/notifications/snooze` returned fields that did not match the Pydantic model (`enabled`/`active` vs `snoozed`/`remaining_seconds`)
- **🐛 index.html: Events API response parsing** — Frontend expected a flat array but API returns `{total_events, recent_events, ...}`. JS updated to use `data.recent_events` and field names `event_type`/`description`/`timestamp`

### Added

- **✨ Runtime API key injection** — `serve_index()` and `serve_settings()` now replace `YOUR_API_KEY_HERE` with `CONFIG['api_key']` via `HTMLResponse`. Dashboard works directly in Docker without `sed`
- **✨ Docker: 12 fake network clients** — `docker/fake-client/` with ARP-based lease discovery, `docker-compose.test.yml` extended to 17 containers
- **✨ Mock Pi-hole ARP auto-discovery** — `mock_pihole.py` reads `ip neigh show` for automatic DHCP lease simulation
- **✨ Makefile: docker-status/failover/recover targets** — New commands for easy Docker test management
- **✨ `.dockerignore`** — Prevents venv, htmlcov, .git etc. from entering Docker image
- **✨ `.github/copilot-instructions.md`** — AI agent instructions for GitHub Copilot

### Changed

- **📚 📝 TODO_USER.md fully rewritten** — Master bug/fix list with 10 bugs (B1-B10), 5 features (F1-F5), 4 docs items (D1-D4), pisen CLI analysis, Docker test status
- **📚 📝 Events API response** — Now returns `{total_events, recent_events, failover_count, last_failover}` instead of a flat array

**Version:** 0.12.0-beta.7 → 0.12.0-beta.8

---

## [0.12.0-beta.7] - 2025-12-07

### Security

- **🔒 🚫 CRITICAL: Added foolproof git hook protection against unauthorized merges**
    - Created `.githooks/pre-merge-commit` hook to block AI agents from merging to testing/main
    - Hook enforces CLAUDE.md mandatory rule: "Only user may merge to testing/main"
    - Provides clear error messages and instructions (Dutch/English)
    - User can override with `--no-verify` if needed

### Documentation

- **📚 Extensive CLAUDE.md updates for merge restrictions**
    - Added new section: "Critical: NEVER Merge to Protected Branches"
    - 150+ lines of detailed rules, examples, and workflows
    - Clear forbidden vs. correct workflows for AI agents
    - Installation instructions for git hooks
- **📚 📝 Updated `.githooks/README.md`**
    - Documented pre-merge-commit hook functionality
    - Added testing instructions for merge protection
    - Updated installation methods (Option 1 & 2)
    - Added security notes about hook importance
- **🔧 Updated Development Workflows section**
    - Clear explanation of what pre-merge-commit hook does
    - Testing instructions for both hooks
    - Critical warning for AI assistants

### Fixed

- Fixed corrupt shebang in `bin/pisen` (removed erroneous prefix)

**Version:** 0.12.0-beta.6 → 0.12.0-beta.7

---

## [0.11.0-beta.6] - 2025-12-07

### Documentation

- Added `docs/usage/cli-tool.md` and `docs/README.md`
- Updated `README.md` with CLI tool and docs links

---

## [0.11.0-beta.4] - 2025-12-07

### New

- Frontend: System Commands section, modal, CSS, JS in `dashboard/index.html`

### Improved

- UI: Mobile-friendly command buttons, copy output, dark mode support

---

## [0.12.0-beta.6] - 2025-12-07

### 🔄 Merged from develop

**Merged develop (0.10.0-beta.16) into testing**

All features and improvements from develop branch (v0.10.0-beta.14 through v0.10.0-beta.16).

Version: 0.12.0-beta.5 → 0.12.0-beta.6

#### Commits from develop:

- 66e9d35 docs: major documentation restructuring with docs/ directory
- fe796be feat: improve merge helper commit message detail
- 14d1199 feat: add Discord link in settings UI
- 8b118e1 feat: add merge helper script for develop → testing
- 2c75a84 docs: update version references to v0.10.0-beta.15
- 480645e feat: improve test notification messages with default template examples
- 97fa56a feat: add comprehensive unit test framework

#### Major Changes:

**📚 Documentation Restructuring (v0.10.0-beta.16):**

- Created organized `docs/` directory structure
- Moved all documentation to logical locations
- README.md reduced from 749 to 410 lines (45% reduction)
- Created central documentation hub (docs/README.md)
- Better navigation and maintainability

**🧪 Unit Test Framework (v0.10.0-beta.14):**

- Added pytest framework with 100+ tests
- Test coverage for validation, VIP detection, API handlers, DHCP parsing
- Makefile for development commands
- Comprehensive test documentation

**📬 Improved Test Notifications (v0.10.0-beta.15):**

- Test notifications now show default template examples
- Updated for all services (Telegram, Discord, Pushover, Ntfy, Webhook)

**🔧 Merge Helper Script (v0.10.0-beta.15):**

- Automated develop → testing merge script
- Auto-increments version numbers
- Generates detailed commit messages

**Resolved conflicts:**

- VERSION: Updated to 0.12.0-beta.6
- README.md: Used new structure with testing version/license
- CHANGELOG.md: Merged entries
- CLAUDE.md: Updated version references
- Documentation files: Accepted docs/ structure from develop

---

## [0.10.0-beta.16] - 2025-12-07

### 📚 Documentation

#### Major Documentation Restructuring

- **Created `docs/` directory structure** for organized documentation
    - `docs/installation/` - Installation guides
    - `docs/maintenance/` - Maintenance and sync guides
    - `docs/development/` - Development and testing guides
    - `docs/api/` - API documentation
    - `docs/configuration/` - (Future) Configuration guides
    - `docs/usage/` - (Future) Usage guides
    - `docs/troubleshooting/` - (Future) Troubleshooting guides

- **Moved existing documentation to docs/ structure:**
    - `QUICKSTART.md` → `docs/installation/quick-start.md`
    - `EXISTING-SETUP.md` → `docs/installation/existing-setup.md`
    - `SYNC-SETUP.md` → `docs/maintenance/sync.md`
    - `DEVELOPMENT.md` → `docs/development/README.md`
    - `TESTING-GUIDE.md` → `docs/development/testing.md`
    - `API.md` → `docs/api/README.md`

- **Created `docs/README.md` navigation index:**
    - Central documentation hub with clear navigation
    - Links to all documentation sections
    - Quick links to common resources
    - Documentation map showing structure

- **Restructured README.md (major improvement):**
    - Reduced from **749 lines to 410 lines** (45% reduction)
    - Focused on overview, features, and quick start
    - Removed detailed content (moved to `docs/`)
    - Improved readability and navigation
    - Clear links to detailed documentation
    - Maintained all essential information

- **Updated CLAUDE.md:**
    - Updated codebase structure section with `docs/` directory
    - Updated Additional Resources with new file locations
    - All documentation references now point to correct locations

**Impact:**

- ✅ Much easier to navigate documentation
- ✅ README.md is concise and focused
- ✅ Detailed guides in logical locations
- ✅ Better documentation organization for future growth
- ✅ Improved maintainability

---

## [0.10.0-beta.15] - 2025-12-07

### 🔧 Improved

#### Notification System

- **Updated test notification messages with default template examples:**
    - Shows actual default templates instead of generic messages
    - Helps users understand what notifications will look like
    - Updated for all services: Telegram, Discord, Pushover, Ntfy, Webhook
    - **Telegram:** HTML formatted with failover, recovery, fault, startup examples
    - **Discord:** Embed fields with default template examples
    - **Pushover:** Plain text format with template examples
    - **Ntfy:** Compact format optimized for mobile
    - **Webhook:** JSON payload with all template examples and metadata
    - **Impact:** Users can see exactly how notifications will appear before enabling them

---

## [0.10.0-beta.14] - 2025-12-07

### ✨ New

#### Testing Infrastructure

- **Added comprehensive unit test framework:**
    - Created `tests/` directory with full pytest configuration
    - Added 4 test modules with 100+ test cases:
        - `test_validation.py` - Input validation (IP, interface, port, username)
        - `test_vip_detection.py` - VIP MAC address detection logic
        - `test_api_handlers.py` - Pi-hole API request/response handling
        - `test_dhcp_parsing.py` - DHCP configuration parsing and failover
    - Added `pytest.ini` with coverage configuration (60% minimum threshold)
    - Added `conftest.py` with shared fixtures and test utilities
    - Added `requirements-dev.txt` with development dependencies
    - Added `Makefile` with common development commands
    - Added `tests/README.md` with testing guide and examples
    - **Impact:** Enables automated testing, prevents regressions, improves code quality
    - **Priority:** 🔴 HIGH - Addresses audit recommendation #1

### 🔧 Improved

#### Documentation

- **Enhanced test documentation:**
    - Comprehensive test organization guide
    - Test category markers (unit, integration, slow, network, asyncio)
    - Coverage reporting instructions
    - CI/CD integration examples
    - Debugging and troubleshooting guide

#### Development Workflow

- **Added development tooling:**
    - `make test` - Run all tests with coverage
    - `make test-unit` - Run only unit tests
    - `make lint` - Run code linters
    - `make format` - Format code with black and isort
    - `make clean` - Remove generated files

---

## [0.10.0-beta.13] - 2025-12-05

### 🐛 Fixed

#### Setup Script

- **Fixed Python version compatibility in setup.py:**
    - Replaced hardcoded `python3.11-dev` and `python3.11-venv` with generic `python3-dev` and `python3-venv`
    - **Issue:** Setup failed on systems with Python 3.13+ (Debian Trixie, Ubuntu 24.10+)
    - **Root cause:** Hardcoded version-specific package names in setup.py and system-requirements.txt
    - Updated both `setup.py` (lines 240-242) and `system-requirements.txt` (lines 3, 9)
    - **Impact:** Setup now works on any Python 3.8+ system regardless of exact version
    - Tested on Python 3.13.5 (Debian Trixie)

---

## [0.10.0-beta.12] - 2025-12-05

### 🐛 Fixed

#### Monitor Service

- **Improved FTL auth timeout and error logging:**
    - Increased auth API timeout from 5 to 10 seconds to handle slower responses
    - **Issue:** After Trixie upgrade on pihole2, occasional "Server disconnected" errors
    - **Root cause:** FTL auth requests timing out under load or during restarts
    - Improved error logging from debug to warning level
    - Added exception class name to error messages for better debugging
    - **Impact:** Fewer false "Pi-hole service down" alerts during normal operation
    - Helps diagnose intermittent connectivity issues with pihole2

---

## [0.10.0-beta.11] - 2025-12-05

### 🐛 Fixed

#### Monitor Dashboard

- **Fixed timezone display for all users regardless of location:**
    - Dashboard showed UTC timestamps, causing confusion for users in different timezones
    - **Solution:** Frontend now converts UTC to browser's local timezone automatically
    - Database stores timestamps in UTC (universal standard)
    - JavaScript adds ' UTC' suffix and converts to user's local time
    - Works automatically for any timezone without server configuration
    - **Impact:** Dutch users see CET/CEST, US users see EST/PST, etc.
    - Changed 7 timestamp conversions in index.html:
        - Last update display (line 792)
        - Chart labels (line 980)
        - Failover event times (lines 1064, 1067, 1090)
        - Event list times (line 1111)
    - **Best practice:** UTC in database, local display in browser

---

## [0.10.0-beta.10] - 2025-11-17

### 🐛 Fixed

#### CI/CD Workflows

- **Made PR comment step optional in enforce-merge-direction workflow:**
    - Added `continue-on-error: true` to comment posting step
    - Workflow now succeeds even if repository-level permissions block PR comments
    - Core merge direction check still enforces rules correctly
    - **Root cause:** Repository workflow permissions set to "Read" instead of "Read and write"
    - **Workaround:** Comment step failures no longer fail the entire workflow
    - **To enable comments:** Settings → Actions → General → Workflow permissions → "Read and write"
    - Merge direction enforcement is functional, comments are optional enhancement

---

## [0.10.0-beta.9] - 2025-11-17

### 🐛 Fixed

#### CI/CD Workflows

- **Added missing permissions to enforce-merge-direction workflow:**
    - Workflow failed with "Resource not accessible by integration" (HTTP 403)
    - Added `permissions` block with `pull-requests: write` and `issues: write`
    - GitHub Actions token now has permission to post PR comments
    - Workflow can now successfully complete both check and comment steps
    - Error occurred in step 2 (Add merge direction comment) due to missing permissions

---

## [0.10.0-beta.8] - 2025-11-17

### 🐛 Fixed

#### CI/CD Workflows

- **Fixed critical YAML syntax error in enforce-merge-direction workflow:**
    - JavaScript template literals (backticks) in `script:` section caused YAML parser conflict
    - Converted template literals to string concatenation for YAML compatibility
    - Workflow was completely non-functional due to syntax error (never triggered on PRs)
    - **Impact:** Merge direction enforcement now works correctly
    - **Root cause:** Line 111-120 had invalid YAML syntax preventing workflow execution
    - Validated fix with Python YAML parser - syntax now correct
    - Required check can now be added to branch protection rules after workflow runs

### 🔧 Improved

#### Developer Experience

- Merge direction enforcement workflow will now trigger on pull requests
- GitHub Actions will recognize the check after first successful run
- Can be added as required status check in branch protection settings

---

## [0.10.0-beta.7] - 2025-11-17

### 🐛 Fixed

#### Code Quality

- **Fixed Python SyntaxWarning in setup.py:**
    - Fixed invalid escape sequence warning in `escape_for_sed()` docstring (line 137)
    - Changed docstring to raw string (r"""...""") to properly handle backslash documentation
    - No functional changes, purely cosmetic fix for Python 3.12+ compatibility

#### Test Infrastructure

- **Improved security scan accuracy:**
    - Reduced false positives in `run-security-scans.sh`
    - Now correctly excludes safe patterns: `getpass()`, `.get()`, function parameters
    - Excludes template strings like `PRIMARY_PASSWORD={...}`
    - Fixed grep regex errors with unmatched braces
    - Security scan now reports "✓ No hardcoded secrets found" instead of warnings on safe code

### 🔧 Improved

#### Developer Experience

- Test suite now runs cleanly without warnings or false positives
- More accurate security feedback for developers
- Better distinction between actual security issues and safe password handling

---

## [0.10.0-beta.6] - 2025-11-17

### ✨ New

#### Test Automation Infrastructure

- **Implemented complete test automation script suite:**
    - Created `.github/scripts/` directory with 8 automated test scripts
    - **`run-syntax-checks.sh`** - Validates Python and Bash syntax across codebase
    - **`run-quality-checks.sh`** - Checks code quality (print statements, line endings, required files)
    - **`run-security-scans.sh`** - Scans for hardcoded secrets and file permission issues
    - **`test-failover.sh`** - Automated failover testing with VIP transition timing
    - **`test-dashboard.sh`** - Dashboard API endpoint validation with JSON response verification
    - **`generate-test-summary.sh`** - Generates test summaries from test reports
    - **`nightly-tests.sh`** - Nightly automated test execution with email notifications
    - **`run-all-tests.sh`** - Master script to run all automated tests sequentially
    - All scripts are executable (755 permissions) and follow bash best practices

### 🔧 Improved

#### Testing Workflow

- **Closed gap between documentation and implementation:**
    - CLAUDE.md and TEST_AUTOMATION_GUIDE.md extensively documented these scripts
    - Scripts were referenced throughout testing documentation but were not implemented
    - Now fully functional and tested - `run-all-tests.sh` successfully validates codebase

#### Developer Experience

- Developers can now run automated tests locally before pushing
- CI/CD pipelines can use these scripts for automated quality gates
- Nightly testing can be scheduled via cron for continuous validation
- Test reports can be automatically generated and summarized

### 📚 Documentation

- Scripts match exact specifications in TEST_AUTOMATION_GUIDE.md (lines 131-675)
- All usage examples in documentation are now executable
- Testing workflow is fully operational and reproducible

---

## [0.10.0-beta.5] - 2025-11-17

### 📚 Documentation

#### Git Workflow Rules for AI Assistants

- **Added "Critical: Always Push Changes (Git Workflow)" mandatory rule to CLAUDE.md:**
    - Explicitly requires pushing all changes to GitHub before ending any session
    - Prevents lost work due to AI sandbox being temporary and isolated
    - Includes session end checklist to verify all changes are pushed
    - Emphasizes that GitHub is the only way to transfer work from AI to user
    - Provides examples of correct vs incorrect workflow
    - **Addresses critical issue** where unpushed changes are lost when sandbox closes

- **Added "Required: Provide Git Commands for Learning" rule to CLAUDE.md:**
    - Requires AI to show exact git commands used during work
    - Helps user learn git through repeated exposure and practice
    - Includes command explanations and what they do
    - Always provides pull commands after pushing
    - Lists common git command categories with examples
    - **Supports user's learning journey** with git workflow

#### Cleanup

- **Verified removal of private reference files:**
    - Confirmed no references to `ai-versioning-instructions.md`
    - Confirmed no references to Dutch quick reference guides
    - These files were already removed in previous commits (3004b82)
    - Only harmless mentions remain in audit report documenting past state

### 🔧 Improved

#### Developer Experience

- Better transparency in git operations through required command display
- Reduced risk of lost work through mandatory push requirements
- Enhanced learning through educational git command explanations
- Clearer workflow expectations for AI assistants

---

## [0.10.0-beta.4] - 2025-11-16

### 📚 Documentation

#### Development Environment Clarity

- **Added "Critical: Development Environment Awareness" mandatory rule to CLAUDE.md:**
    - Explicitly defines AI sandbox environment (`/home/user/pihole-sentinel/`)
    - Explicitly defines user's local environment (`~/Workspace/pihole-sentinel/`)
    - Clarifies GitHub as the only connection/sync point between environments
    - Provides clear communication rules: AI should never instruct user to work in `/home/user/pihole-sentinel/`
    - Defines workflow protocol: AI makes changes and commits, user pulls and reviews locally
    - Includes examples of correct vs incorrect communication
    - **Addresses recurring miscommunication issue** where AI forgets we work in separate environments

### 🔧 Improved

#### Communication Protocol

- AI assistants now have explicit guidelines to avoid confusing path references
- Clear separation of responsibilities: AI does file operations, user does git pull/review
- Better workflow clarity prevents back-and-forth about "where to run commands"

---

## [0.10.0-beta.3] - 2025-11-16

### 🎉 New Features

#### Version Management Enforcement

- **Git Pre-Commit Hook for Version Management:**
    - Added automated pre-commit hook to enforce version management rules
    - Checks that VERSION file is updated for all code changes
    - Checks that CHANGELOG.md is updated for all code changes
    - Validates code quality (no print() statements, no CRLF line endings)
    - Allows documentation-only changes without version updates
    - Template hook available in `.githooks/` directory for easy installation
    - Comprehensive installation guide in `.githooks/README.md`

#### Enhanced AI Assistant Guidelines

- **Mandatory Rules Section in CLAUDE.md:**
    - Added prominent "MANDATORY RULES - READ FIRST" section
    - Explicit version management requirements for every commit
    - Pre-commit verification checklist for AI assistants
    - Clear failure protocol for non-compliance
    - Mandatory commit message format with version reference

### 🔧 Improved

#### Documentation

- **Development Workflows:**
    - Added "Initial Development Setup" section with git hook installation
    - Clear instructions for testing the pre-commit hook
    - Updated Table of Contents to reference mandatory rules

#### Code Quality

- **Automated Quality Gates:**
    - Prevents commits without proper versioning
    - Enforces logging best practices (no print() in production code)
    - Ensures Unix line endings (LF) in bash scripts
    - Provides clear error messages and remediation steps

### 📚 Documentation

- Added `.githooks/README.md` with hook installation and usage guide
- Updated CLAUDE.md with mandatory version management rules
- Added Development Workflows setup instructions
- Documented commit message format requirements
- **Merged Comprehensive Audit & Test Infrastructure from develop:**
    - Added `AUDIT_REPORT_20251116.md` with complete code quality assessment (Score: 89/100 - Excellent)
    - Added `.github/TEST_AUTOMATION_GUIDE.md` (700 lines) for automated test execution and CI/CD integration
    - Added `.github/TEST_DOCUMENTATION_TEMPLATE.md` (802 lines) for standardized test reporting
    - Enhanced `CLAUDE.md` with audit status badge and test infrastructure overview section
    - Provides complete quality assurance framework for production readiness

---

## [0.10.0-beta.2] - 2025-11-16

### 🐛 Fixed

#### Code Quality & Security

- **Critical Code Quality Improvements:**
    - Addressed security vulnerabilities identified in audit
    - Fixed potential code injection risks
    - Improved input validation and sanitization
    - Enhanced error handling across codebase

### 📚 Documentation

- **Branch Protection & Workflow:**
    - Added comprehensive branch protection setup guide
    - Created CODEOWNERS file for repository governance
    - Documented branching strategy (main/develop/testing)
    - Clarified branch protection settings for personal vs organization repos
    - Added todo lists and workflow guidance

---

## [0.10.0-beta.1] - 2025-11-15

### ⚠️ Important Changes

#### License Change

- **Changed License from MIT to GPL v3.0:**
    - More appropriate for infrastructure/systems software
    - Ensures contributions remain open source
    - Protects against proprietary forks
    - Aligns with project philosophy

### 📚 Documentation

- **Release Readiness & Repository Setup:**
    - Added comprehensive release readiness audit report
    - Documented GitHub About section configuration
    - Improved repository metadata and discoverability
    - Enhanced project presentation on GitHub

---

## [0.9.0-beta.2] - 2025-11-15

### 🐛 Fixed

#### Documentation Safety

- **Removed Dangerous Production Advice:**
    - Removed 'git pull on production' recommendation from TESTING-GUIDE.md
    - Prevents accidental production system corruption
    - Promotes safer deployment practices

### 🔧 Improved

#### Documentation

- **README Enhancements:**
    - Added comprehensive introduction section
    - Updated version badges to v0.9.0-beta.1
    - Fixed badge version format for consistency
    - Improved project description and value proposition

---

## [0.9.0-beta.1] - 2025-11-14

### 🎉 New Features

#### Automatic API Key Injection

- **Automatic API key configuration during deployment:**
    - Setup script now automatically injects Pi-hole API keys into `index.html`
    - No manual configuration required after deployment
    - Seamless dashboard experience out-of-the-box
    - Secure handling of API credentials during deployment

#### Enhanced Dashboard Features

- **Improved Settings Management:**
    - Settings button repositioned to right side of header for better UX
    - Auto-save notification settings when clicking Test button
    - Better user warnings for unsaved notification settings
    - Fixed masked notification values not being saved correctly
    - Test notifications now use saved settings instead of form values

#### Chart & Visualization Improvements

- **Enhanced Historical Data Display:**
    - Chart.js CDN fallback for better reliability
    - Improved error handling for chart initialization
    - Fixed timestamp timezone issues in charts
    - Better debugging for chart rendering

### 🔧 Improved

#### API Compatibility

- **Enhanced Pi-hole v6 API Support:**
    - Fixed DHCP leases API call with proper `content_type=None`
    - Added fallback to legacy PHP API for DHCP leases count
    - Better handling of API response variations

#### VIP Detection

- **Improved Virtual IP Status:**
    - Enhanced VIP status indicator with conflict detection
    - Better visual feedback for VIP assignment
    - Clearer indication of which node holds the VIP

### 🐛 Fixed

- API key injection now works automatically during deployment
- Masked notification values are properly saved
- Chart.js loads correctly with CDN fallback
- DHCP leases count works with both v6 and legacy APIs
- Settings button placement improved
- Unsaved notification settings warnings work correctly

### 📚 Documentation

- Updated version badges and references
- Documented automatic API key injection feature
- Added deployment notes for new features

---

## [0.8.0] - 2025-11-14

### 🔧 Improved

#### Dependencies

- **Updated Python dependencies to newer, more secure versions:**
    - `fastapi`: 0.68.0 → ≥0.104.0
    - `uvicorn`: 0.15.0 → ≥0.24.0 (with standard extras)
    - `aiohttp`: 3.8.1 → ≥3.9.0
    - `aiosqlite`: 0.17.0 → ≥0.19.0
    - `aiofiles`: 0.8.0 → ≥23.2.0
    - `python-dotenv`: 0.19.0 → ≥1.0.0
    - Added version constraints to root `requirements.txt`

#### Logging & Monitoring

- **Replaced all `print()` statements with proper logging in `monitor.py`:**
    - Added Python `logging` module with configurable levels
    - Logs now written to `/var/log/pihole-monitor.log` (when directory exists)
    - Better debugging with `logger.debug()`, `logger.info()`, `logger.warning()`, `logger.error()`
    - Added `exc_info=True` for better error traceability
    - Console output remains available via StreamHandler

#### Error Handling

- **Improved error handling in `sync-pihole-config.sh`:**
    - Now distinguishes between "file doesn't exist" vs "sync failed" errors
    - Checks if remote file exists before attempting rsync
    - Better error messages for network/permission issues
    - Exits with error on critical sync failures instead of continuing

#### VIP Detection

- **Added retry logic to VIP detection (`check_who_has_vip`):**
    - 3 retry attempts with 1-second delays between failures
    - Better logging of MAC address detection attempts
    - More reliable VIP detection in high-load scenarios
    - Clearer warnings when VIP has no ARP entry

#### Network Configuration

- **Fixed hardcoded network interface in keepalived scripts:**
    - `keepalived_notify.sh` now uses `${INTERFACE}` variable instead of hardcoded `eth0`
    - Reads interface from environment with fallback to `eth0`
    - Supports all network interface types (ens18, enp3s0, etc.)

#### Timezone Configuration

- **Made timezone auto-detection in `setup.py`:**
    - Automatically detects system timezone using `timedatectl`
    - Falls back to `Europe/Amsterdam` if detection fails
    - No longer hardcoded - adapts to system configuration
    - Better logging of configured timezone

### 🐛 Fixed

- Network interface no longer hardcoded in arping command
- VIP detection more reliable with retry mechanism
- Sync errors now properly reported instead of silently ignored
- DHCP configuration errors logged with correct severity
- All exceptions now properly logged with context

### 📚 Documentation

- Added this CHANGELOG.md file
- All changes documented with rationale

### 🔒 Security

- Updated dependencies address known CVEs in older versions
- Better error logging improves security incident detection
- No changes to existing security features

---

## Legend

- 🎉 New feature
- 🔧 Improvement/Enhancement
- 🐛 Bug fix
- 🔒 Security update
- 📚 Documentation
- ⚠️ Breaking change
- 🗑️ Deprecated/Removed
