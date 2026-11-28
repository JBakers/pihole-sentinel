#!/bin/bash
# Pi-hole Sentinel - node updater
#
# Installed on every Pi-hole node as /usr/local/bin/sentinel-update and run as
# root, either by hand or by the monitor through the restricted
# sentinel-monitor-cmd (update / update-status / update-rollback).
#
# Usage:
#   sentinel-update apply <X.Y.Z>   download, verify and install that release
#   sentinel-update status          print the node's update state (key=value)
#   sentinel-update rollback        restore the files saved before the last update
#
# Security model:
#   - The node downloads the release itself; the monitor only names a version.
#   - SHA256SUMS must carry a valid minisign signature from the public key in
#     /etc/pihole-sentinel/release-signing.pub, and its trusted comment must be
#     exactly "pihole-sentinel v<X.Y.Z>". The tarball must match its checksum.
#   - Only a version newer than the installed one is accepted (no downgrade
#     through this path; going back is only possible with "rollback").
#   - Only the Sentinel scripts in /usr/local/bin are replaced. keepalived.conf,
#     /etc/keepalived/.env and sync.conf (node-specific values) are never touched.
#   - Keepalived is not restarted: the scripts are re-read on every call, so the
#     VIP stays where it is.
#
# Exit codes: 0 ok, 1 failed (rolled back if files were changed),
#             2 usage / invalid version, 3 refused (not newer, unhealthy,
#             no signing key), 4 another update is running, 5 nothing to roll back

set -u
umask 022

# Path overrides exist for the test suite only. sentinel-monitor-cmd starts this
# script with an empty environment, and sudo resets it, so they cannot be set
# remotely. Even with a different base URL the signature check still applies.
PREFIX="${SENTINEL_PREFIX:-}"
BASE_URL="${SENTINEL_RELEASE_BASE_URL:-https://github.com/JBakers/pihole-sentinel/releases/download}"
BIN_DIR="${PREFIX}/usr/local/bin"
CONF_DIR="${PREFIX}/etc/pihole-sentinel"
PUBKEY="${CONF_DIR}/release-signing.pub"
VERSION_FILE="${CONF_DIR}/node-version"
STATE_DIR="${PREFIX}/var/lib/pihole-sentinel"
BACKUP_DIR="${STATE_DIR}/backup"
STATUS_FILE="${STATE_DIR}/update-status"
LOCK_FILE="${STATE_DIR}/update.lock"
KEEPALIVED_ENV="${PREFIX}/etc/keepalived/.env"
SETTLE_SECONDS="${SENTINEL_SETTLE_SECONDS:-5}"

# Release path -> installed name in BIN_DIR
NODE_FILES=(
    "keepalived/scripts/check_pihole_service.sh:check_pihole_service.sh"
    "keepalived/scripts/check_dhcp_service.sh:check_dhcp_service.sh"
    "keepalived/scripts/dhcp_control.sh:dhcp_control.sh"
    "keepalived/scripts/keepalived_notify.sh:keepalived_notify.sh"
    "keepalived/scripts/sentinel-monitor-cmd.sh:sentinel-monitor-cmd"
    "keepalived/scripts/sentinel-update.sh:sentinel-update"
    "bin/pisen:pisen"
)
# Only replaced where it is already installed (the node that runs the sync)
OPTIONAL_FILES=(
    "sync-pihole-config.sh:sync-pihole-config.sh"
)

WORKDIR=""
cleanup() { [ -n "$WORKDIR" ] && rm -rf -- "$WORKDIR"; }
trap cleanup EXIT

VERSION_RE='^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$'

log() {
    logger -t pihole-sentinel-update -- "$*" 2>/dev/null || true
}

installed_version() {
    local v=""
    [ -f "$VERSION_FILE" ] && v="$(head -c 32 "$VERSION_FILE" | tr -d '[:space:]')"
    if [[ "$v" =~ $VERSION_RE ]]; then
        echo "$v"
    else
        echo "0.0.0"
    fi
}

# 0 when $1 > $2 (both X.Y.Z)
version_gt() {
    local a b i
    IFS=. read -r -a a <<<"$1"
    IFS=. read -r -a b <<<"$2"
    for i in 0 1 2; do
        if ((10#${a[$i]} > 10#${b[$i]})); then return 0; fi
        if ((10#${a[$i]} < 10#${b[$i]})); then return 1; fi
    done
    return 1
}

write_status() {
    # write_status <state> <version> <message>
    mkdir -p "$STATE_DIR"
    local tmp
    tmp="$(mktemp "${STATE_DIR}/.status.XXXXXX")" || return 0
    {
        printf 'state=%s\n' "$1"
        printf 'target=%s\n' "$2"
        printf 'message=%s\n' "$(printf '%s' "$3" | tr -d '\n\r=' | head -c 200)"
        printf 'updated_at=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    } >"$tmp"
    chmod 644 "$tmp"
    mv -f "$tmp" "$STATUS_FILE"
}

has_vip() {
    local vip=""
    if [ -r "$KEEPALIVED_ENV" ]; then
        vip="$(grep -m1 '^VIP_ADDRESS=' "$KEEPALIVED_ENV" | cut -d= -f2- | tr -d '"'"'"'[:space:]')"
    fi
    [ -n "$vip" ] || return 1
    ip -4 -o addr show 2>/dev/null | grep -qF -- " ${vip}/"
}

node_healthy() {
    [ -n "${SENTINEL_HEALTH_CMD:-}" ] && { bash -c "$SENTINEL_HEALTH_CMD"; return $?; }
    systemctl is-active --quiet keepalived || return 1
    "${BIN_DIR}/check_pihole_service.sh" >/dev/null 2>&1
}

# Parse-check a script with the interpreter its shebang names
syntax_ok() {
    case "$(head -n1 -- "$1")" in
        *python*)
            command -v python3 >/dev/null 2>&1 || return 0
            python3 -I -c 'import ast, sys; ast.parse(open(sys.argv[1], "rb").read())' "$1" 2>/dev/null
            ;;
        *) bash -n -- "$1" 2>/dev/null ;;
    esac
}

cmd_status() {
    echo "version=$(installed_version)"
    if has_vip; then echo "has_vip=yes"; else echo "has_vip=no"; fi
    if node_healthy; then echo "healthy=yes"; else echo "healthy=no"; fi
    if [ -d "${BACKUP_DIR}/current" ]; then echo "rollback_available=yes"; else echo "rollback_available=no"; fi
    if [ -f "$STATUS_FILE" ]; then
        grep -E '^(state|target|message|updated_at)=' "$STATUS_FILE"
    else
        echo "state=idle"
    fi
}

# Copy the files we are about to replace into BACKUP_DIR/current
backup_current() {
    local entry name
    rm -rf "${BACKUP_DIR}/current.new"
    mkdir -p "${BACKUP_DIR}/current.new"
    chmod 700 "$BACKUP_DIR" "${BACKUP_DIR}/current.new"
    for entry in "${NODE_FILES[@]}" "${OPTIONAL_FILES[@]}"; do
        name="${entry#*:}"
        if [ -f "${BIN_DIR}/${name}" ]; then
            cp -p -- "${BIN_DIR}/${name}" "${BACKUP_DIR}/current.new/${name}" || return 1
        fi
    done
    installed_version >"${BACKUP_DIR}/current.new/.version"
    rm -rf "${BACKUP_DIR}/current"
    mv "${BACKUP_DIR}/current.new" "${BACKUP_DIR}/current"
}

restore_backup() {
    local src="${BACKUP_DIR}/current" f name
    [ -d "$src" ] || return 1
    for f in "$src"/*; do
        [ -f "$f" ] || continue
        name="$(basename -- "$f")"
        install -m 755 -- "$f" "${BIN_DIR}/${name}" || return 1
        chown root:root "${BIN_DIR}/${name}" 2>/dev/null || true
    done
    if [ -f "$src/.version" ]; then
        cp -- "$src/.version" "$VERSION_FILE"
        chmod 644 "$VERSION_FILE"
    fi
    return 0
}

download() {
    # download <url> <dest>
    curl --fail --silent --show-error --location --proto '=https,file' \
        --proto-redir '=https' --max-time 120 --max-filesize 20000000 \
        -o "$2" -- "$1"
}

cmd_apply() {
    local version="${1:-}" current workdir tarball name src entry
    if ! [[ "$version" =~ $VERSION_RE ]]; then
        echo "Invalid version" >&2
        return 2
    fi
    current="$(installed_version)"
    if ! version_gt "$version" "$current"; then
        echo "Version $version is not newer than installed $current" >&2
        return 3
    fi
    if [ ! -s "$PUBKEY" ]; then
        echo "No release signing key at $PUBKEY; re-run the installer" >&2
        write_status failed "$version" "no release signing key on this node"
        return 3
    fi
    command -v minisign >/dev/null 2>&1 || {
        echo "minisign is not installed" >&2
        write_status failed "$version" "minisign is not installed"
        return 3
    }
    if ! node_healthy; then
        echo "Node is not healthy before the update; refusing" >&2
        write_status failed "$version" "node unhealthy before update"
        return 3
    fi

    write_status running "$version" "downloading"
    log "Updating node from $current to $version"
    workdir="$(mktemp -d)" || return 1
    WORKDIR="$workdir"

    tarball="pihole-sentinel-${version}.tar.gz"
    if ! download "${BASE_URL}/v${version}/SHA256SUMS" "$workdir/SHA256SUMS" ||
        ! download "${BASE_URL}/v${version}/SHA256SUMS.minisig" "$workdir/SHA256SUMS.minisig" ||
        ! download "${BASE_URL}/v${version}/${tarball}" "$workdir/${tarball}"; then
        write_status failed "$version" "download failed"
        echo "Download failed" >&2
        return 1
    fi

    local comment
    comment="$(minisign -V -p "$PUBKEY" -m "$workdir/SHA256SUMS" -x "$workdir/SHA256SUMS.minisig" -Q 2>/dev/null)"
    if [ $? -ne 0 ] || [ "$comment" != "pihole-sentinel v${version}" ]; then
        write_status failed "$version" "signature check failed"
        log "Signature check FAILED for $version; nothing installed"
        echo "Signature check failed" >&2
        return 1
    fi
    if ! (cd "$workdir" && grep -E "^[0-9a-f]{64}  ${tarball//./\\.}\$" SHA256SUMS | sha256sum -c --status -); then
        write_status failed "$version" "checksum mismatch"
        log "Checksum mismatch for $tarball; nothing installed"
        echo "Checksum mismatch" >&2
        return 1
    fi

    mkdir "$workdir/x"
    if ! tar -xzf "$workdir/${tarball}" -C "$workdir/x" --no-same-owner --no-same-permissions; then
        write_status failed "$version" "could not unpack release"
        return 1
    fi
    src="$workdir/x/pihole-sentinel-${version}"
    if [ "$(tr -d '[:space:]' <"$src/VERSION" 2>/dev/null)" != "$version" ]; then
        write_status failed "$version" "release VERSION does not match"
        return 1
    fi

    # Every new script must exist, be a regular file and parse
    for entry in "${NODE_FILES[@]}" "${OPTIONAL_FILES[@]}"; do
        local rel="${entry%%:*}"
        if [ ! -f "$src/$rel" ] || [ -L "$src/$rel" ]; then
            write_status failed "$version" "release is missing $rel"
            return 1
        fi
        sed -i 's/\r$//' -- "$src/$rel"
        if ! syntax_ok "$src/$rel"; then
            write_status failed "$version" "syntax error in $rel"
            return 1
        fi
    done

    write_status running "$version" "installing"
    if ! backup_current; then
        write_status failed "$version" "could not back up current files"
        return 1
    fi

    local ok=1
    for entry in "${NODE_FILES[@]}"; do
        name="${entry#*:}"
        install -m 755 -- "$src/${entry%%:*}" "${BIN_DIR}/${name}" || ok=0
    done
    for entry in "${OPTIONAL_FILES[@]}"; do
        name="${entry#*:}"
        if [ -f "${BIN_DIR}/${name}" ]; then
            install -m 755 -- "$src/${entry%%:*}" "${BIN_DIR}/${name}" || ok=0
        fi
    done
    chown root:root "${BIN_DIR}"/{check_pihole_service.sh,check_dhcp_service.sh,dhcp_control.sh,keepalived_notify.sh,sentinel-monitor-cmd,sentinel-update,pisen} 2>/dev/null || true
    mkdir -p "$CONF_DIR"
    printf '%s\n' "$version" >"$VERSION_FILE" && chmod 644 "$VERSION_FILE" || ok=0

    if [ "$ok" -eq 1 ]; then
        sleep "$SETTLE_SECONDS"
        node_healthy || ok=0
    fi

    if [ "$ok" -ne 1 ]; then
        log "Update to $version failed its health check; rolling back to $current"
        if restore_backup; then
            write_status rolled_back "$version" "health check failed after install; restored $current"
        else
            write_status failed "$version" "health check failed and the rollback failed too"
        fi
        echo "Update failed; rolled back" >&2
        return 1
    fi

    write_status ok "$version" "updated from $current"
    log "Node updated to $version"
    echo "updated=$version"
    return 0
}

cmd_rollback() {
    if [ ! -d "${BACKUP_DIR}/current" ]; then
        echo "Nothing to roll back" >&2
        return 5
    fi
    local from to
    from="$(installed_version)"
    to="$(cat "${BACKUP_DIR}/current/.version" 2>/dev/null || echo unknown)"
    if restore_backup; then
        rm -rf "${BACKUP_DIR}/current"
        write_status rolled_back "$to" "manual rollback from $from"
        log "Rolled back from $from to $to"
        echo "rolled_back=$to"
        return 0
    fi
    write_status failed "$to" "manual rollback failed"
    return 1
}

if [ "$(id -u)" -ne 0 ] && [ -z "$PREFIX" ]; then
    echo "sentinel-update must run as root" >&2
    exit 2
fi

action="${1:-}"
case "$action" in
    status)
        cmd_status
        exit 0
        ;;
    apply | rollback)
        mkdir -p "$STATE_DIR"
        exec 9>"$LOCK_FILE"
        if ! flock -n 9; then
            echo "Another update is running" >&2
            exit 4
        fi
        if [ "$action" = apply ]; then
            cmd_apply "${2:-}"
        else
            cmd_rollback
        fi
        exit $?
        ;;
    *)
        echo "Usage: sentinel-update apply <X.Y.Z> | status | rollback" >&2
        exit 2
        ;;
esac
