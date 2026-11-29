#!/bin/bash
# Pi-hole Sentinel - restricted command for the monitor's SSH key
#
# Installed on every Pi-hole node as /usr/local/bin/sentinel-monitor-cmd.
# The monitor's own SSH key is added to authorized_keys with
#   restrict,from="<monitor-ip>",command="/usr/local/bin/sentinel-monitor-cmd"
# so whatever command the monitor sends, sshd runs this script instead and
# passes the requested command in SSH_ORIGINAL_COMMAND. Only the actions
# below are allowed; everything else is refused and logged.
#
# Allowed:
#   set-dhcp true|false   write DHCP_ENABLED to /etc/keepalived/.env (true also
#                         sets the virtual IP DNS option via dhcp_control.sh)
#   update <X.Y.Z>        install that signed release (sentinel-update apply)
#   update-status         report version, VIP and health (sentinel-update status)
#   update-rollback       restore the previous scripts (sentinel-update rollback)
#
# The update actions cannot bring in code from the monitor: the node downloads
# the release itself and sentinel-update only installs it when its signature
# matches the node's own pinned public key. A version is only a name.
#
# Exit codes: 0 ok, 2 command not allowed, 3 /etc/keepalived/.env missing,
#             1 not root and the sudoers rule is missing (from sudo -n);
#             update actions return the exit code of sentinel-update

set -u

SELF="/usr/local/bin/sentinel-monitor-cmd"
UPDATER="/usr/local/bin/sentinel-update"
DHCP_CONTROL="/usr/local/bin/dhcp_control.sh"
ENV_FILE="/etc/keepalived/.env"

log() {
    logger -t pihole-sentinel -- "$*" 2>/dev/null || true
}

# Direct call (or re-exec through sudo): use the arguments.
# Forced command from authorized_keys: sshd passes no arguments.
if [ "$#" -gt 0 ]; then
    request="$*"
else
    request="${SSH_ORIGINAL_COMMAND:-}"
fi

# The monitor sends the full path; accept the bare action too
request="${request#"$SELF" }"

# Run sentinel-update as root with a clean environment
run_updater() {
    [ -x "$UPDATER" ] || {
        echo "sentinel-update is not installed; re-run the installer" >&2
        exit 127
    }
    log "Monitor requested: $*"
    exec env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
        "$UPDATER" "$@"
}

case "$request" in
    "set-dhcp true") value="true" ;;
    "set-dhcp false") value="false" ;;
    "update-status")
        [ "$(id -u)" -ne 0 ] && exec sudo -n "$SELF" update-status
        run_updater status
        ;;
    "update-rollback")
        [ "$(id -u)" -ne 0 ] && exec sudo -n "$SELF" update-rollback
        run_updater rollback
        ;;
    update\ *)
        version="${request#update }"
        if ! [[ "$version" =~ ^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$ ]]; then
            log "Refused monitor command: ${request:0:80}"
            echo "Command not allowed" >&2
            exit 2
        fi
        [ "$(id -u)" -ne 0 ] && exec sudo -n "$SELF" update "$version"
        run_updater apply "$version"
        ;;
    *)
        log "Refused monitor command: ${request:0:80}"
        echo "Command not allowed" >&2
        exit 2
        ;;
esac

if [ "$(id -u)" -ne 0 ]; then
    # Non-root SSH users need the sudoers rule the installer writes to
    # /etc/sudoers.d/pihole-sentinel-monitor
    exec sudo -n "$SELF" set-dhcp "$value"
fi

[ -f "$ENV_FILE" ] || exit 3

if grep -q '^DHCP_ENABLED=' "$ENV_FILE"; then
    sed -i "s/^DHCP_ENABLED=.*/DHCP_ENABLED=${value}/" "$ENV_FILE"
else
    printf 'DHCP_ENABLED=%s\n' "$value" >>"$ENV_FILE"
fi

log "DHCP_ENABLED set to ${value} by the monitor"

# DHCP failover turned on: let Pi-hole's DHCP hand out the virtual IP as DNS
# server right away, not only at the next VRRP state change
if [ "$value" = "true" ] && [ -x "$DHCP_CONTROL" ]; then
    env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
        "$DHCP_CONTROL" dns-option >/dev/null 2>&1 \
        || log "Could not set the virtual IP DNS option"
fi
exit 0
