#!/bin/bash

CONFIG_FILE="/etc/pihole/pihole.toml"

# Helper: return 0 (true) when DHCP is currently active
dhcp_is_active() {
    sed -n '/^\[dhcp\]/,/^\[/p' "$CONFIG_FILE" 2>/dev/null | grep -q "active = true"
}

# Helper: return 0 (true) when port 67 is bound
port67_bound() {
    ss -ulnp 2>/dev/null | grep -qE ':67\b'
}

LOCK_FILE="/var/lock/pihole-dhcp-control.lock"
ENV_FILE="${SENTINEL_ENV_FILE:-/etc/keepalived/.env}"

# Pi-hole's DHCP server hands out the node's own IP as DNS server. With
# failover, clients must get the virtual IP instead, or they lose DNS when that
# node goes down. Sentinel adds its own two lines to misc.dnsmasq_lines (a
# marker comment and the option) and only ever changes or removes those two.
DNS_OPTION_MARKER="# pihole-sentinel: hand out the virtual IP as DNS server"

# Print VIP_ADDRESS from the keepalived .env (read, never sourced), if valid
vip_address() {
    local vip
    vip=$(sed -n 's/^VIP_ADDRESS=//p' "$ENV_FILE" 2>/dev/null | tail -n 1 | tr -d "\"' \t\r")
    if [[ $vip =~ ^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$ ]]; then
        echo "$vip"
    fi
}

# Rewrite Sentinel's lines in a JSON list of dnsmasq lines (stdin).
# Prints the new list only when it differs, so callers write nothing otherwise.
read -r -d '' DNS_OPTION_PY <<'PY'
import json, sys
mode, marker = sys.argv[1], sys.argv[2]
try:
    lines = json.load(sys.stdin)
except ValueError:
    sys.exit(1)
if not isinstance(lines, list) or not all(isinstance(x, str) for x in lines):
    sys.exit(1)
kept, skip = [], False
for line in lines:
    if skip:
        skip = False
        continue
    if line == marker:
        skip = True
        continue
    kept.append(line)
if mode == "ensure":
    kept += [marker, "dhcp-option=option:dns-server," + sys.argv[3]]
if kept != lines:
    print(json.dumps(kept))
PY

# Usage: update_dns_option ensure <vip> | update_dns_option remove
update_dns_option() {
    local current new
    if ! command -v pihole-FTL >/dev/null 2>&1; then
        echo "pihole-FTL not found, skipping the virtual IP DNS option."
        return 0
    fi
    current=$(pihole-FTL --config misc.dnsmasq_lines 2>/dev/null) || current=""
    if ! new=$(printf '%s' "$current" | python3 -c "$DNS_OPTION_PY" "$1" "$DNS_OPTION_MARKER" "${2:-}"); then
        echo "WARNING: could not read misc.dnsmasq_lines, DNS option not changed."
        return 1
    fi
    [ -z "$new" ] && return 0
    if pihole-FTL --config misc.dnsmasq_lines "$new" >/dev/null 2>&1; then
        if [ "$1" = "ensure" ]; then
            echo "DHCP now hands out the virtual IP $2 as DNS server."
        else
            echo "Removed the virtual IP DNS option from misc.dnsmasq_lines."
        fi
    else
        echo "WARNING: could not update misc.dnsmasq_lines."
        return 1
    fi
}

ensure_dns_option() {
    local vip
    vip=$(vip_address)
    if [ -z "$vip" ]; then
        echo "WARNING: no valid VIP_ADDRESS in $ENV_FILE, DNS option not set."
        return 1
    fi
    update_dns_option ensure "$vip"
}

# Function to enable DHCP
enable_dhcp() {
    (
        flock -x -w 10 200 || { echo "Could not acquire lock"; return 1; }

        # DHCP failover is on: make sure clients get the virtual IP as DNS
        ensure_dns_option || true

        # Already fully enabled (config + port)
        if dhcp_is_active && port67_bound; then
            echo "DHCP is already enabled, no change needed."
            return 0
        fi

        # Update config if needed
        if ! dhcp_is_active; then
            echo "Enabling DHCP in $CONFIG_FILE..."
            sed -i '/^\[dhcp\]/,/^\[/ s/active = false/active = true/' "$CONFIG_FILE"
        fi

        # Wait for FTL inotify to bind port 67
        for i in $(seq 15); do
            if port67_bound; then
                echo "DHCP enabled (port 67 bound)."
                return 0
            fi
            sleep 1
        done

        # Fallback: FTL missed the inotify event — restart to force reload
        echo "inotify did not trigger, restarting FTL..."
        systemctl restart pihole-FTL
        for i in $(seq 10); do
            if port67_bound; then
                echo "DHCP enabled (port 67 bound after FTL restart)."
                return 0
            fi
            sleep 1
        done
        echo "WARNING: DHCP enabled in config but port 67 not yet bound after 25s."
        echo "DHCP enabled."
    ) 200>"$LOCK_FILE"
}

# Function to disable DHCP
disable_dhcp() {
    (
        flock -x -w 10 200 || { echo "Could not acquire lock"; return 1; }

        # Set the option on standby nodes too, so a failover needs no extra
        # FTL reload and synced configs stay the same on every node
        ensure_dns_option || true

        # Already fully disabled (config + port)
        if ! dhcp_is_active && ! port67_bound; then
            echo "DHCP is already disabled, no change needed."
            return 0
        fi

        # Update config if needed
        if dhcp_is_active; then
            echo "Disabling DHCP in $CONFIG_FILE..."
            sed -i '/^\[dhcp\]/,/^\[/ s/active = true/active = false/' "$CONFIG_FILE"
        fi

        # Wait for FTL inotify to release port 67
        for i in $(seq 15); do
            if ! port67_bound; then
                echo "DHCP disabled (port 67 released)."
                return 0
            fi
            sleep 1
        done

        # Fallback: FTL missed the inotify event — restart to force reload
        echo "inotify did not trigger, restarting FTL..."
        systemctl restart pihole-FTL
        for i in $(seq 10); do
            if ! port67_bound; then
                echo "DHCP disabled (port 67 released after FTL restart)."
                return 0
            fi
            sleep 1
        done
        echo "WARNING: DHCP disabled in config but port 67 still bound after 25s."
        echo "DHCP disabled."
    ) 200>"$LOCK_FILE"
}

case "$1" in
    enable)
        enable_dhcp
        ;;
    disable)
        disable_dhcp
        ;;
    dns-option)
        ensure_dns_option
        ;;
    remove-dns-option)
        update_dns_option remove
        ;;
    *)
        echo "Usage: $0 {enable|disable|dns-option|remove-dns-option}"
        exit 1
        ;;
esac

exit 0
