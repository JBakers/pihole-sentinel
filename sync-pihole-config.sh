#!/bin/bash
#
# Pi-hole Configuration Synchronization Script
# ============================================
#
# This script synchronizes Pi-hole configurations between Primary and Secondary nodes
# to ensure both have identical settings (adlists, whitelists, blacklists, groups, etc.)
#
# Usage:
#   ./sync-pihole-config.sh [primary|secondary]
#
# When run on PRIMARY: Syncs config TO secondary
# When run on SECONDARY: Syncs config FROM primary
#

set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Configuration — IPs are loaded from /etc/keepalived/.env (deployed by setup.py)
# These defaults are only used if .env is missing (manual install)
PRIMARY_IP="${PRIMARY_IP:-}"
SECONDARY_IP="${SECONDARY_IP:-}"
PIHOLE_DIR="/etc/pihole"
BACKUP_DIR="/root/pihole-sync-backup"

# Sync configuration file (deployed by setup.py)
SYNC_CONF="/etc/pihole-sentinel/sync.conf"
if [ -f "$SYNC_CONF" ]; then
    # Parse key=value safely (no source to avoid arbitrary code execution)
    while IFS='=' read -r key value; do
        key=$(echo "$key" | tr -d '[:space:]')
        # raw_value trims only surrounding whitespace/quotes, preserving internal
        # spaces (needed for SYNC_PEER_IPS, a space-separated IP list).
        raw_value=$(echo "$value" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' -e 's/^"//' -e 's/"$//')
        value=$(echo "$value" | tr -d '[:space:]' | tr -d '"')
        case "$key" in
            PRIMARY_IP)        PRIMARY_IP="$value" ;;
            SECONDARY_IP)      SECONDARY_IP="$value" ;;
            SYNC_PEER_IPS)     SYNC_PEER_IPS="$raw_value" ;;
            SYNC_INTERVAL_MINUTES) SYNC_INTERVAL_MINUTES="$value" ;;
            SYNC_GRAVITY)          SYNC_GRAVITY="$value" ;;
            SYNC_CUSTOM_DNS)       SYNC_CUSTOM_DNS="$value" ;;
            SYNC_CNAME)            SYNC_CNAME="$value" ;;
            SYNC_DHCP_LEASES)      SYNC_DHCP_LEASES="$value" ;;
            SYNC_CONFIG)           SYNC_CONFIG_DHCP="$value"; SYNC_CONFIG_DNS="$value" ;;
            SYNC_CONFIG_DHCP)      SYNC_CONFIG_DHCP="$value" ;;
            SYNC_CONFIG_DNS)       SYNC_CONFIG_DNS="$value" ;;
            SYNC_CONFIG_DHCP_EXCLUDE_ACTIVE) SYNC_CONFIG_DHCP_EXCLUDE_ACTIVE="$value" ;;
            SYNC_RESTART_FTL)      SYNC_RESTART_FTL="$value" ;;
            SYNC_MAX_BACKUPS)      SYNC_MAX_BACKUPS="$value" ;;
            SYNC_CONFIG_DNS_EXCLUDE_UPSTREAMS) SYNC_CONFIG_DNS_EXCLUDE_UPSTREAMS="$value" ;;
        esac
    done < <(grep -v '^\s*#' "$SYNC_CONF" | grep '=')
fi

# Defaults (matching nebula-sync feature parity)
SYNC_GRAVITY="${SYNC_GRAVITY:-true}"
SYNC_CUSTOM_DNS="${SYNC_CUSTOM_DNS:-true}"
SYNC_CNAME="${SYNC_CNAME:-true}"
SYNC_DHCP_LEASES="${SYNC_DHCP_LEASES:-true}"
SYNC_CONFIG_DHCP="${SYNC_CONFIG_DHCP:-true}"
SYNC_CONFIG_DHCP_EXCLUDE_ACTIVE="${SYNC_CONFIG_DHCP_EXCLUDE_ACTIVE:-true}"
SYNC_CONFIG_DNS="${SYNC_CONFIG_DNS:-true}"
SYNC_RESTART_FTL="${SYNC_RESTART_FTL:-true}"
SYNC_MAX_BACKUPS="${SYNC_MAX_BACKUPS:-3}"
# Validate numeric (default 3, clamp 1-100)
if ! [[ "$SYNC_MAX_BACKUPS" =~ ^[0-9]+$ ]] || [ "$SYNC_MAX_BACKUPS" -lt 1 ] || [ "$SYNC_MAX_BACKUPS" -gt 100 ]; then
    SYNC_MAX_BACKUPS=3
fi
SYNC_CONFIG_DNS_EXCLUDE_UPSTREAMS="${SYNC_CONFIG_DNS_EXCLUDE_UPSTREAMS:-true}"

# Determine node type
NODE_TYPE=""
if [ -f "/etc/keepalived/.env" ]; then
    # Parse IPs and node state from keepalived env
    while IFS='=' read -r key value; do
        key=$(echo "$key" | tr -d '[:space:]')
        value=$(echo "$value" | tr -d '[:space:]' | tr -d '"')
        case "$key" in
            NODE_STATE)    NODE_TYPE="$value" ;;
            PRIMARY_IP)    PRIMARY_IP="${PRIMARY_IP:-$value}" ;;
            SECONDARY_IP)  SECONDARY_IP="${SECONDARY_IP:-$value}" ;;
        esac
    done < <(grep -v '^\s*#' /etc/keepalived/.env | grep '=')
else
    echo -e "${YELLOW}Warning: Could not determine node type from /etc/keepalived/.env${NC}"
    echo "Please specify node type as argument: primary or secondary"
    NODE_TYPE="$1"
fi

# Validate IPs are set
if [ -z "$PRIMARY_IP" ] || [ -z "$SECONDARY_IP" ]; then
    echo -e "${RED}[ERROR] PRIMARY_IP or SECONDARY_IP not set.${NC}"
    echo "Deploy sync via setup.py, or set IPs in /etc/pihole-sentinel/sync.conf"
    exit 1
fi

# Validate IP format (prevent injection via malformed values)
validate_ip() {
    local ip="$1"
    local label="$2"
    if ! [[ $ip =~ ^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$ ]]; then
        echo -e "${RED}[ERROR] ${label} is not a valid IP address: ${ip}${NC}"
        exit 1
    fi
    # Validate each octet is in range 0-255
    local IFS='.'
    read -ra octets <<< "$ip"
    for octet in "${octets[@]}"; do
        if (( 10#$octet < 0 || 10#$octet > 255 )); then
            echo -e "${RED}[ERROR] ${label} has invalid octet '${octet}': ${ip}${NC}"
            exit 1
        fi
    done
}
validate_ip "$PRIMARY_IP" "PRIMARY_IP"
validate_ip "$SECONDARY_IP" "SECONDARY_IP"

# Star-topology peers (nodes 2..N). The hub (node 1 / primary) pushes config to
# every peer in this list. Falls back to SECONDARY_IP for legacy 2-node setups
# where sync.conf predates SYNC_PEER_IPS.
SYNC_PEER_IPS="${SYNC_PEER_IPS:-}"
if [ -z "$SYNC_PEER_IPS" ] && [ -n "$SECONDARY_IP" ]; then
    SYNC_PEER_IPS="$SECONDARY_IP"
fi
# Validate every peer IP (prevents injection via malformed sync.conf values)
for peer in $SYNC_PEER_IPS; do
    validate_ip "$peer" "SYNC_PEER_IPS entry"
done

# Private working directory for temporary files (never fixed /tmp paths:
# this script runs as root and handles pihole.toml, which holds pwhash)
WORK_DIR=$(mktemp -d /tmp/pihole-sync.XXXXXXXX) || {
    echo -e "${RED}[ERROR] Could not create a temporary directory${NC}"
    exit 1
}
chmod 700 "$WORK_DIR"
trap 'rm -rf -- "$WORK_DIR"' EXIT

# Convert to lowercase
NODE_TYPE=$(echo "$NODE_TYPE" | tr '[:upper:]' '[:lower:]')

log_info() {
    echo -e "${GREEN}[INFO]${NC} $1"
}

log_warn() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

check_pihole_running() {
    if ! systemctl is-active --quiet pihole-FTL; then
        log_error "Pi-hole FTL service is not running!"
        return 1
    fi
    return 0
}

create_backup() {
    local backup_name="pihole-backup-$(date +%Y%m%d-%H%M%S)"
    log_info "Creating backup: $backup_name"

    mkdir -p "$BACKUP_DIR"

    # Backup important files
    tar czf "$BACKUP_DIR/$backup_name.tar.gz" \
        "$PIHOLE_DIR/gravity.db" \
        "$PIHOLE_DIR/custom.list" \
        "$PIHOLE_DIR/pihole.toml" \
        2>/dev/null || true

    # Keep only last N backups (configurable via SYNC_MAX_BACKUPS, default 3)
    cd "$BACKUP_DIR"
    ls -t pihole-backup-*.tar.gz | tail -n +$((SYNC_MAX_BACKUPS + 1)) | xargs -r rm

    log_info "Backup created successfully"
}

sync_from_primary() {
    log_info "Syncing configuration FROM primary ($PRIMARY_IP)..."

    # Create backup before sync
    create_backup

    # Stop Pi-hole temporarily (only if we'll restart it)
    if [ "$SYNC_RESTART_FTL" = "true" ]; then
        log_info "Stopping Pi-hole..."
        systemctl stop pihole-FTL
        local ftl_was_stopped=true
    fi

    # Sync gravity database (contains all lists, groups, clients, etc.)
    if [ "$SYNC_GRAVITY" = "true" ]; then
        log_info "Syncing gravity database..."
        rsync -avz --progress "root@${PRIMARY_IP}:${PIHOLE_DIR}/gravity.db" "${PIHOLE_DIR}/" || {
            log_error "Failed to sync gravity.db"
            if [ "$ftl_was_stopped" = "true" ]; then
                systemctl start pihole-FTL
            fi
            exit 1
        }
    else
        log_info "Skipping gravity database (SYNC_GRAVITY=false)"
    fi

    # Sync custom DNS records
    if [ "$SYNC_CUSTOM_DNS" = "true" ]; then
        log_info "Syncing custom DNS records..."
        if ssh "root@${PRIMARY_IP}" "[ -f ${PIHOLE_DIR}/custom.list ]"; then
            rsync -avz --progress "root@${PRIMARY_IP}:${PIHOLE_DIR}/custom.list" "${PIHOLE_DIR}/" || {
                log_error "Failed to sync custom.list - network or permission issue"
                if [ "$ftl_was_stopped" = "true" ]; then
                    systemctl start pihole-FTL
                fi
                exit 1
            }
        else
            log_warn "custom.list does not exist on primary (skipping)"
        fi
    else
        log_info "Skipping custom DNS records (SYNC_CUSTOM_DNS=false)"
    fi

    # Sync CNAME records
    if [ "$SYNC_CNAME" = "true" ]; then
        if ssh "root@${PRIMARY_IP}" "[ -f ${PIHOLE_DIR}/05-pihole-custom-cname.conf ]"; then
            rsync -avz --progress "root@${PRIMARY_IP}:${PIHOLE_DIR}/05-pihole-custom-cname.conf" "${PIHOLE_DIR}/" || {
                log_error "Failed to sync CNAME records - network or permission issue"
                if [ "$ftl_was_stopped" = "true" ]; then
                    systemctl start pihole-FTL
                fi
                exit 1
            }
        else
            log_warn "No custom CNAME records on primary (skipping)"
        fi
    else
        log_info "Skipping CNAME records (SYNC_CNAME=false)"
    fi

    # Sync DHCP static leases
    if [ "$SYNC_DHCP_LEASES" = "true" ]; then
        log_info "Syncing DHCP static leases..."
        if ssh "root@${PRIMARY_IP}" "[ -f ${PIHOLE_DIR}/dhcp.leases ]"; then
            rsync -avz --progress "root@${PRIMARY_IP}:${PIHOLE_DIR}/dhcp.leases" "${PIHOLE_DIR}/" || {
                log_warn "Failed to sync dhcp.leases"
            }
        fi
    else
        log_info "Skipping DHCP leases (SYNC_DHCP_LEASES=false)"
    fi

    # Remember owner and mode of pihole.toml (it holds pwhash); restored below
    touch "${WORK_DIR}/pihole.toml.ref"
    chown --reference="${PIHOLE_DIR}/pihole.toml" "${WORK_DIR}/pihole.toml.ref" 2>/dev/null || true
    chmod --reference="${PIHOLE_DIR}/pihole.toml" "${WORK_DIR}/pihole.toml.ref" 2>/dev/null || true

    # Sync Pi-hole DHCP configuration from pihole.toml
    # (Only the [dhcp] section — never overwrites the whole file)
    if [ "$SYNC_CONFIG_DHCP" = "true" ] || [ "$SYNC_CONFIG_DNS" = "true" ]; then
        log_info "Downloading remote pihole.toml for selective sync..."
        rsync -avz --progress "root@${PRIMARY_IP}:${PIHOLE_DIR}/pihole.toml" "${WORK_DIR}/pihole.toml.remote" || {
            log_warn "Failed to download pihole.toml"
        }
    fi

    if [ "$SYNC_CONFIG_DHCP" = "true" ] && [ -f "${WORK_DIR}/pihole.toml.remote" ]; then
        log_info "Syncing DHCP configuration..."

        # Extract [dhcp] section from remote (everything between [dhcp] and next [section])
        sed -n '/^\[dhcp\]/,/^\[/{ /^\[dhcp\]/p; /^\[/!p; }' "${WORK_DIR}/pihole.toml.remote" > "${WORK_DIR}/dhcp_remote.toml"

        if [ -s "${WORK_DIR}/dhcp_remote.toml" ]; then
            # Preserve local DHCP active state
            if [ "$SYNC_CONFIG_DHCP_EXCLUDE_ACTIVE" = "true" ]; then
                local_dhcp_active=$(sed -n '/^\[dhcp\]/,/^\[/{ /^[[:space:]]*active = /p; }' "${PIHOLE_DIR}/pihole.toml" | head -n1)
            fi

            # Replace local [dhcp] section with remote
            # 1) Delete old [dhcp] section from local
            sed -i '/^\[dhcp\]/,/^\[/{ /^\[dhcp\]/d; /^\[/!d; }' "${PIHOLE_DIR}/pihole.toml"
            # 2) Find insertion point (line before the section that followed [dhcp])
            # We insert just before the next section header after where [dhcp] was
            # Simpler: append [dhcp] block at the end (pihole-FTL tolerates section order)
            printf '\n' >> "${PIHOLE_DIR}/pihole.toml"
            cat "${WORK_DIR}/dhcp_remote.toml" >> "${PIHOLE_DIR}/pihole.toml"

            # Restore local DHCP active state
            if [ "$SYNC_CONFIG_DHCP_EXCLUDE_ACTIVE" = "true" ] && [ -n "$local_dhcp_active" ]; then
                sed -i "/^\[dhcp\]/,/^\[/ s/^[[:space:]]*active = .*/$local_dhcp_active/" "${PIHOLE_DIR}/pihole.toml"
                log_info "Preserved local DHCP active state: $local_dhcp_active"
            fi
            log_info "DHCP configuration synced"
        fi
        rm -f "${WORK_DIR}/dhcp_remote.toml"
    elif [ "$SYNC_CONFIG_DHCP" != "true" ]; then
        log_info "Skipping DHCP config (SYNC_CONFIG_DHCP=false)"
    fi

    # Sync DNS configuration from pihole.toml (hosts/upstream settings)
    if [ "$SYNC_CONFIG_DNS" = "true" ] && [ -f "${WORK_DIR}/pihole.toml.remote" ]; then
        log_info "Syncing DNS configuration..."

        # Extract [dns] section from remote
        sed -n '/^\[dns\]/,/^\[/{ /^\[dns\]/p; /^\[/!p; }' "${WORK_DIR}/pihole.toml.remote" > "${WORK_DIR}/dns_remote.toml"

        if [ -s "${WORK_DIR}/dns_remote.toml" ]; then
            # Preserve local DNS settings that are node-specific
            local_dns_listening=$(sed -n '/^\[dns\]/,/^\[/{ /^[[:space:]]*listeningMode = /p; }' "${PIHOLE_DIR}/pihole.toml" | head -n1)
            if [ "$SYNC_CONFIG_DNS_EXCLUDE_UPSTREAMS" = "true" ]; then
                local_dns_upstreams=$(sed -n '/^\[dns\]/,/^\[/{ /^[[:space:]]*upstreams = /p; }' "${PIHOLE_DIR}/pihole.toml" | head -n1)
            fi

            # Replace local [dns] section with remote
            sed -i '/^\[dns\]/,/^\[/{ /^\[dns\]/d; /^\[/!d; }' "${PIHOLE_DIR}/pihole.toml"
            printf '\n' >> "${PIHOLE_DIR}/pihole.toml"
            cat "${WORK_DIR}/dns_remote.toml" >> "${PIHOLE_DIR}/pihole.toml"

            # Restore node-specific DNS settings
            if [ -n "$local_dns_listening" ]; then
                sed -i "/^\[dns\]/,/^\[/ s/^[[:space:]]*listeningMode = .*/$local_dns_listening/" "${PIHOLE_DIR}/pihole.toml"
            fi
            if [ "$SYNC_CONFIG_DNS_EXCLUDE_UPSTREAMS" = "true" ] && [ -n "$local_dns_upstreams" ]; then
                sed -i "/^\[dns\]/,/^\[/ s/^[[:space:]]*upstreams = .*/$local_dns_upstreams/" "${PIHOLE_DIR}/pihole.toml"
                log_info "Preserved local DNS upstreams: $local_dns_upstreams"
            fi
            log_info "DNS configuration synced"
        fi
        rm -f "${WORK_DIR}/dns_remote.toml"
    elif [ "$SYNC_CONFIG_DNS" != "true" ]; then
        log_info "Skipping DNS config (SYNC_CONFIG_DNS=false)"
    fi

    # Cleanup remote toml
    rm -f "${WORK_DIR}/pihole.toml.remote"

    # Set correct permissions
    chown pihole:pihole "${PIHOLE_DIR}/gravity.db" 2>/dev/null || true
    chown pihole:pihole "${PIHOLE_DIR}/custom.list" 2>/dev/null || true
    chmod 644 "${PIHOLE_DIR}/gravity.db" 2>/dev/null || true
    chmod 644 "${PIHOLE_DIR}/custom.list" 2>/dev/null || true
    # pihole.toml keeps its original owner and mode (never world-readable by force)
    chown --reference="${WORK_DIR}/pihole.toml.ref" "${PIHOLE_DIR}/pihole.toml" 2>/dev/null || true
    chmod --reference="${WORK_DIR}/pihole.toml.ref" "${PIHOLE_DIR}/pihole.toml" 2>/dev/null || true

    # Restart Pi-hole
    log_info "Restarting Pi-hole..."
    systemctl start pihole-FTL

    # Wait for FTL to start
    sleep 3

    if check_pihole_running; then
        log_info "✓ Sync completed successfully!"
        log_info "✓ Pi-hole is running"

        # Show stats
        pihole status
    else
        log_error "Pi-hole failed to start after sync!"
        log_error "Attempting to restore from backup..."
        restore_from_backup
        exit 1
    fi
}

sync_to_peer() {
    # Shadow the global SECONDARY_IP with this peer's IP so the entire function
    # body (star topology) targets the given node without further edits.
    local SECONDARY_IP="$1"
    log_info "Syncing configuration TO peer ($SECONDARY_IP)..."

    if ! check_pihole_running; then
        log_error "Primary Pi-hole is not running. Cannot sync."
        exit 1
    fi

    # Test connection to secondary
    if ! ssh -o ConnectTimeout=5 "root@${SECONDARY_IP}" "echo Connected" &>/dev/null; then
        log_error "Cannot connect to secondary Pi-hole at $SECONDARY_IP"
        exit 1
    fi

    # Ask secondary to create backup (with rotation to prevent disk full)
    log_info "Creating backup on secondary (keeping last ${SYNC_MAX_BACKUPS})..."
    ssh "root@${SECONDARY_IP}" "mkdir -p $BACKUP_DIR && \
        tar czf $BACKUP_DIR/pihole-backup-\$(date +%Y%m%d-%H%M%S).tar.gz \
        $PIHOLE_DIR/gravity.db $PIHOLE_DIR/custom.list $PIHOLE_DIR/pihole.toml 2>/dev/null || true && \
        cd $BACKUP_DIR && ls -t pihole-backup-*.tar.gz 2>/dev/null | tail -n +$((SYNC_MAX_BACKUPS + 1)) | xargs -r rm"

    # Stop Pi-hole on secondary (only if restart enabled)
    if [ "$SYNC_RESTART_FTL" = "true" ]; then
        log_info "Stopping Pi-hole on secondary..."
        ssh "root@${SECONDARY_IP}" "systemctl stop pihole-FTL"
    fi

    # Push gravity database
    if [ "$SYNC_GRAVITY" = "true" ]; then
        log_info "Pushing gravity database..."
        rsync -avz --progress "${PIHOLE_DIR}/gravity.db" "root@${SECONDARY_IP}:${PIHOLE_DIR}/" || {
            log_error "Failed to push gravity.db"
            ssh "root@${SECONDARY_IP}" "systemctl start pihole-FTL"
            exit 1
        }
    else
        log_info "Skipping gravity database (SYNC_GRAVITY=false)"
    fi

    # Push custom DNS records
    if [ "$SYNC_CUSTOM_DNS" = "true" ]; then
        log_info "Pushing custom DNS records..."
        rsync -avz --progress "${PIHOLE_DIR}/custom.list" "root@${SECONDARY_IP}:${PIHOLE_DIR}/" 2>/dev/null || {
            log_warn "No custom.list to push"
        }
    else
        log_info "Skipping custom DNS records (SYNC_CUSTOM_DNS=false)"
    fi

    # Push CNAME records
    if [ "$SYNC_CNAME" = "true" ]; then
        rsync -avz --progress "${PIHOLE_DIR}/05-pihole-custom-cname.conf" "root@${SECONDARY_IP}:${PIHOLE_DIR}/" 2>/dev/null || {
            log_warn "No custom CNAME records to push"
        }
    else
        log_info "Skipping CNAME records (SYNC_CNAME=false)"
    fi

    # Push DHCP static leases
    if [ "$SYNC_DHCP_LEASES" = "true" ]; then
        log_info "Pushing DHCP static leases..."
        if [ -f "${PIHOLE_DIR}/dhcp.leases" ]; then
            rsync -avz --progress "${PIHOLE_DIR}/dhcp.leases" "root@${SECONDARY_IP}:${PIHOLE_DIR}/" || {
                log_warn "Failed to push dhcp.leases"
            }
        fi
    else
        log_info "Skipping DHCP leases (SYNC_DHCP_LEASES=false)"
    fi

    # Push Pi-hole configuration (section-based to preserve node-specific settings)
    if [ "$SYNC_CONFIG_DHCP" = "true" ] || [ "$SYNC_CONFIG_DNS" = "true" ]; then
        log_info "Pushing Pi-hole configuration (section-based)..."

        # Stage the primary toml in a private, unpredictable directory on the peer
        # (a fixed /tmp path could be pre-created as a symlink by another user)
        local remote_tmp
        remote_tmp=$(ssh "root@${SECONDARY_IP}" "mktemp -d /tmp/pihole-sync.XXXXXXXX") || {
            log_error "Could not create a staging directory on ${SECONDARY_IP}"
            exit 1
        }
        if ! [[ "$remote_tmp" =~ ^/tmp/pihole-sync\.[A-Za-z0-9]+$ ]]; then
            log_error "Unexpected staging directory on ${SECONDARY_IP}: ${remote_tmp}"
            exit 1
        fi
        local STAGED_REMOTE="${remote_tmp}/pihole.toml.new"

        rsync -avz --progress "${PIHOLE_DIR}/pihole.toml" "root@${SECONDARY_IP}:${STAGED_REMOTE}"
        # Ensure staging file is writable by root (rsync may preserve source owner)
        ssh "root@${SECONDARY_IP}" "chown root:root ${STAGED_REMOTE} && chmod 600 ${STAGED_REMOTE}"

        # ━━━ Preserve ALL node-specific values on the secondary ━━━
        # SECURITY: all operations run in a single remote heredoc session.
        # Sensitive values (pwhash, cert, domain, upstreams) are read by python3
        # directly from the live file — never exposed in process args, env, or logs.
        # Quoted heredoc prevents local variable expansion; PIHOLE_DIR is passed
        # via env to the remote shell.
        #
        # Preserved values:
        #   1. pwhash        — web API password (indented under [webserver.api])
        #   2. dhcp.active   — DHCP on/off state (top-level [dhcp])
        #   3. upstreams     — DNS upstream servers (top-level [dns])
        #   4. listeningMode — DNS listening scope (top-level [dns])
        #   5. domain        — webserver hostname (indented under [webserver])
        #   6. cert          — TLS certificate path (indented under [webserver.tls])
        #
        # All python3 preserve blocks read values from the live TOML file directly,
        # so no secrets are passed as command-line arguments or environment variables.

        ssh "root@${SECONDARY_IP}" PIHOLE_DIR="${PIHOLE_DIR}"             SYNC_DHCP="${SYNC_CONFIG_DHCP}"             SYNC_DHCP_EXCL="${SYNC_CONFIG_DHCP_EXCLUDE_ACTIVE}"             SYNC_DNS="${SYNC_CONFIG_DNS}"             SYNC_DNS_EXCL_UP="${SYNC_CONFIG_DNS_EXCLUDE_UPSTREAMS}"             STAGED="${STAGED_REMOTE}"             bash << 'REMOTE_PRESERVE'
set -e
LOGFILE="/var/log/pihole-sync.log"
ts() { date '+%Y-%m-%d %H:%M:%S'; }
LIVE="$PIHOLE_DIR/pihole.toml"
# STAGED (the private staging file) is passed in via the environment

# 1. Preserve pwhash (indented key, hash contains $, |, & — use python3 for safe swap)
# SECURITY: read pwhash directly from file, never expose in process args or env
python3 << 'PYPRESERVE_PWHASH'
import re, sys
import os
LIVE, STAGED = "/etc/pihole/pihole.toml", os.environ["STAGED"]
# Extract pwhash line from live file
pw_line = None
with open(LIVE) as f:
    for line in f:
        if line.lstrip().startswith("pwhash = "):
            pw_line = line
            break
if pw_line is None:
    sys.exit(0)
with open(STAGED) as f:
    lines = f.readlines()
with open(STAGED, "w") as f:
    for line in lines:
        if line.lstrip().startswith("pwhash = "):
            f.write(pw_line)
        else:
            f.write(line)
PYPRESERVE_PWHASH
echo "$(ts) - Preserved secondary pwhash" >> "$LOGFILE"

# 2. Preserve DHCP active state
if [ "$SYNC_DHCP" = "true" ] && [ "$SYNC_DHCP_EXCL" = "true" ]; then
    dhcp_active=$(sed -n '/^\[dhcp\]/,/^\[/{ /^[[:space:]]*active = /p; }' "$LIVE" | head -n1)
    if [ -n "$dhcp_active" ]; then
        sed -i "/^\[dhcp\]/,/^\[/ s/^[[:space:]]*active = .*/$dhcp_active/" "$STAGED"
        echo "$(ts) - Preserved secondary DHCP active: $dhcp_active" >> "$LOGFILE"
    fi
fi

# 3. Preserve DNS upstreams (e.g. local unbound 127.0.0.1#5335)
if [ "$SYNC_DNS" = "true" ] && [ "$SYNC_DNS_EXCL_UP" = "true" ]; then
    # Read live upstreams directly from file (never expose in process args)
    if python3 << 'PYPRESERVE_UPSTREAMS'
import sys
LIVE = "/etc/pihole/pihole.toml"
import os
STAGED = os.environ["STAGED"]
# Extract upstreams line from live [dns] section
up_line = None
in_dns = False
with open(LIVE) as f:
    for line in f:
        s = line.strip()
        if s == "[dns]":
            in_dns = True
        elif s.startswith("[") and s != "[dns]":
            in_dns = False
        if in_dns and s.startswith("upstreams = "):
            up_line = line
            break
if up_line is None:
    sys.exit(1)
with open(STAGED) as f:
    lines = f.readlines()
in_dns = False
with open(STAGED, "w") as f:
    for line in lines:
        s = line.strip()
        if s == "[dns]":
            in_dns = True
        elif s.startswith("[") and s != "[dns]":
            in_dns = False
        if in_dns and s.startswith("upstreams = "):
            f.write(up_line)
        else:
            f.write(line)
PYPRESERVE_UPSTREAMS
    then
        echo "$(ts) - Preserved secondary DNS upstreams" >> "$LOGFILE"
    fi
fi

# 4. Preserve DNS listeningMode
if [ "$SYNC_DNS" = "true" ]; then
    dns_lm=$(sed -n '/^\[dns\]/,/^\[/{ /^[[:space:]]*listeningMode = /p; }' "$LIVE" | head -n1)
    if [ -n "$dns_lm" ]; then
        sed -i "/^\[dns\]/,/^\[/ s/^[[:space:]]*listeningMode = .*/$dns_lm/" "$STAGED"
        echo "$(ts) - Preserved secondary DNS listeningMode" >> "$LOGFILE"
    fi
fi

# 5. Preserve webserver domain (indented key, e.g. 'pihole2.home')
# SECURITY: read directly from file, not via process args
if python3 << 'PYPRESERVE_DOMAIN'
import os
LIVE, STAGED = "/etc/pihole/pihole.toml", os.environ["STAGED"]
import sys
domain_line = None
with open(LIVE) as f:
    for line in f:
        if line.lstrip().startswith("domain = "):
            domain_line = line
            break
if domain_line is None:
    sys.exit(1)
with open(STAGED) as f:
    lines = f.readlines()
with open(STAGED, "w") as f:
    for line in lines:
        if line.lstrip().startswith("domain = "):
            f.write(domain_line)
        else:
            f.write(line)
PYPRESERVE_DOMAIN
then
    echo "$(ts) - Preserved secondary webserver domain" >> "$LOGFILE"
fi

# 6. Preserve TLS certificate path (indented key under [webserver.tls])
# SECURITY: read directly from file, not via process args
if python3 << 'PYPRESERVE_CERT'
import sys
import os
LIVE, STAGED = "/etc/pihole/pihole.toml", os.environ["STAGED"]
cert_line = None
with open(LIVE) as f:
    for line in f:
        if line.lstrip().startswith("cert = "):
            cert_line = line
            break
if cert_line is None:
    sys.exit(1)
with open(STAGED) as f:
    lines = f.readlines()
with open(STAGED, "w") as f:
    for line in lines:
        if line.lstrip().startswith("cert = "):
            f.write(cert_line)
        else:
            f.write(line)
PYPRESERVE_CERT
then
    echo "$(ts) - Preserved secondary TLS cert path" >> "$LOGFILE"
fi

echo "$(ts) - All node-specific values preserved" >> "$LOGFILE"
REMOTE_PRESERVE
        log_info "Preserved secondary node-specific settings"

        # Keep the peer's original owner and mode of pihole.toml, then swap it in
        ssh "root@${SECONDARY_IP}" "chown --reference=${PIHOLE_DIR}/pihole.toml ${STAGED_REMOTE} 2>/dev/null; \
            chmod --reference=${PIHOLE_DIR}/pihole.toml ${STAGED_REMOTE} 2>/dev/null; \
            mv -- ${STAGED_REMOTE} ${PIHOLE_DIR}/pihole.toml && rm -rf -- ${remote_tmp}"
        log_info "Pi-hole configuration pushed"
    else
        log_info "Skipping Pi-hole config (SYNC_CONFIG_DHCP and SYNC_CONFIG_DNS both false)"
    fi

    # Fix permissions on secondary
    ssh "root@${SECONDARY_IP}" "chown pihole:pihole ${PIHOLE_DIR}/gravity.db ${PIHOLE_DIR}/custom.list 2>/dev/null || true && \
        chmod 644 ${PIHOLE_DIR}/gravity.db ${PIHOLE_DIR}/custom.list 2>/dev/null || true"

    # Start Pi-hole on secondary
    log_info "Starting Pi-hole on secondary..."
    ssh "root@${SECONDARY_IP}" "systemctl start pihole-FTL"

    # Wait and check
    sleep 3
    if ssh "root@${SECONDARY_IP}" "systemctl is-active --quiet pihole-FTL"; then
        log_info "✓ Sync to secondary completed successfully!"
        log_info "✓ Secondary Pi-hole is running"
    else
        log_error "Secondary Pi-hole failed to start after sync!"
        exit 1
    fi
}

sync_to_all_peers() {
    # Star topology: the hub (node 1) pushes config to every peer (nodes 2..N).
    # Each peer is synced in a subshell so a failure on one node is reported but
    # does not abort syncing to the remaining peers.
    if ! check_pihole_running; then
        log_error "Primary Pi-hole is not running. Cannot sync."
        exit 1
    fi
    local failed=0 total=0 idx=0
    for peer in $SYNC_PEER_IPS; do
        idx=$((idx + 1))
        total=$((total + 1))
        log_info "─── Peer ${idx}: ${peer} ───"
        if ( sync_to_peer "$peer" ); then
            log_info "✓ Peer ${peer} synced"
        else
            log_error "✗ Sync to peer ${peer} failed"
            failed=$((failed + 1))
        fi
    done
    if [ "$total" -eq 0 ]; then
        log_error "No peers configured (SYNC_PEER_IPS empty and no SECONDARY_IP)"
        exit 1
    fi
    if [ "$failed" -gt 0 ]; then
        log_error "${failed}/${total} peer sync(s) failed"
        exit 1
    fi
    log_info "✓ All ${total} peer(s) synced successfully"
}

restore_from_backup() {
    log_warn "Restoring from latest backup..."

    local latest_backup=$(ls -t "$BACKUP_DIR"/pihole-backup-*.tar.gz 2>/dev/null | head -n1)

    if [ -z "$latest_backup" ]; then
        log_error "No backup found to restore!"
        return 1
    fi

    log_info "Restoring from: $(basename $latest_backup)"
    tar xzf "$latest_backup" -C / 2>/dev/null || {
        log_error "Failed to restore backup"
        return 1
    }

    systemctl start pihole-FTL
    log_info "Backup restored"
}

show_diff_peer() {
    # Shadow the global SECONDARY_IP with this peer's IP (star topology).
    local SECONDARY_IP="$1"
    log_info "Showing configuration differences vs peer ($SECONDARY_IP)..."

    local temp_dir=$(mktemp -d)

    # Get remote gravity.db stats
    ssh "root@${SECONDARY_IP}" "sqlite3 ${PIHOLE_DIR}/gravity.db 'SELECT COUNT(*) FROM adlist;'" > "$temp_dir/remote_adlist_count" 2>/dev/null || echo "0" > "$temp_dir/remote_adlist_count"
    ssh "root@${SECONDARY_IP}" "sqlite3 ${PIHOLE_DIR}/gravity.db 'SELECT COUNT(*) FROM domainlist WHERE type=0;'" > "$temp_dir/remote_whitelist_count" 2>/dev/null || echo "0" > "$temp_dir/remote_whitelist_count"
    ssh "root@${SECONDARY_IP}" "sqlite3 ${PIHOLE_DIR}/gravity.db 'SELECT COUNT(*) FROM domainlist WHERE type=1;'" > "$temp_dir/remote_blacklist_count" 2>/dev/null || echo "0" > "$temp_dir/remote_blacklist_count"

    # Get local gravity.db stats
    local_adlist=$(sqlite3 "${PIHOLE_DIR}/gravity.db" 'SELECT COUNT(*) FROM adlist;' 2>/dev/null || echo "0")
    local_whitelist=$(sqlite3 "${PIHOLE_DIR}/gravity.db" 'SELECT COUNT(*) FROM domainlist WHERE type=0;' 2>/dev/null || echo "0")
    local_blacklist=$(sqlite3 "${PIHOLE_DIR}/gravity.db" 'SELECT COUNT(*) FROM domainlist WHERE type=1;' 2>/dev/null || echo "0")

    remote_adlist=$(cat "$temp_dir/remote_adlist_count")
    remote_whitelist=$(cat "$temp_dir/remote_whitelist_count")
    remote_blacklist=$(cat "$temp_dir/remote_blacklist_count")

    echo ""
    echo "Configuration Comparison (peer ${SECONDARY_IP}):"
    echo "========================="
    printf "%-20s %10s %10s\n" "Item" "Primary" "Peer"
    printf "%-20s %10s %10s\n" "----" "-------" "---------"
    printf "%-20s %10d %10d\n" "Adlists" "$local_adlist" "$remote_adlist"
    printf "%-20s %10d %10d\n" "Whitelist" "$local_whitelist" "$remote_whitelist"
    printf "%-20s %10d %10d\n" "Blacklist" "$local_blacklist" "$remote_blacklist"
    echo ""

    if [ "$local_adlist" != "$remote_adlist" ] || [ "$local_whitelist" != "$remote_whitelist" ] || [ "$local_blacklist" != "$remote_blacklist" ]; then
        log_warn "Configurations are OUT OF SYNC"
    else
        log_info "Configurations are IN SYNC"
    fi

    rm -rf "$temp_dir"
}

show_diff() {
    # Compare the hub against every peer (nodes 2..N).
    for peer in $SYNC_PEER_IPS; do
        show_diff_peer "$peer"
    done
}

# Main script logic
case "$NODE_TYPE" in
    master|primary)
        log_info "Running as PRIMARY node"

        if [ "$1" == "--diff" ]; then
            show_diff
        elif [ "$1" == "--auto" ]; then
            log_info "Auto-sync mode enabled"
            sync_to_all_peers
        else
            echo ""
            echo "Pi-hole Configuration Sync - PRIMARY Mode"
            echo "=========================================="
            echo ""
            echo "Options:"
            echo "  1) Sync TO all peers"
            echo "  2) Show configuration differences"
            echo "  3) Exit"
            echo ""
            read -p "Choose option [1-3]: " choice

            case $choice in
                1) sync_to_all_peers ;;
                2) show_diff ;;
                3) exit 0 ;;
                *) log_error "Invalid choice"; exit 1 ;;
            esac
        fi
        ;;

    backup|secondary)
        log_info "Running as SECONDARY node"

        if [ "$1" == "--diff" ]; then
            show_diff
        elif [ "$1" == "--auto" ]; then
            log_info "Auto-sync mode enabled"
            sync_from_primary
        else
            echo ""
            echo "Pi-hole Configuration Sync - SECONDARY Mode"
            echo "============================================"
            echo ""
            echo "Options:"
            echo "  1) Sync FROM primary"
            echo "  2) Show configuration differences"
            echo "  3) Exit"
            echo ""
            read -p "Choose option [1-3]: " choice

            case $choice in
                1) sync_from_primary ;;
                2) show_diff ;;
                3) exit 0 ;;
                *) log_error "Invalid choice"; exit 1 ;;
            esac
        fi
        ;;

    *)
        log_error "Unknown node type: $NODE_TYPE"
        log_error "Please run with: $0 [primary|secondary]"
        exit 1
        ;;
esac

log_info "Done!"
