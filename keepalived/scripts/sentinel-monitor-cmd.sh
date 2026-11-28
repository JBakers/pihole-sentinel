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
#   set-dhcp true|false   write DHCP_ENABLED to /etc/keepalived/.env
#
# Exit codes: 0 ok, 2 command not allowed, 3 /etc/keepalived/.env missing,
#             1 not root and the sudoers rule is missing (from sudo -n)

set -u

SELF="/usr/local/bin/sentinel-monitor-cmd"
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

case "$request" in
    "set-dhcp true") value="true" ;;
    "set-dhcp false") value="false" ;;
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
exit 0
