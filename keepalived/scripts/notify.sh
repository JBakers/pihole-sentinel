#!/bin/bash
# Pi-hole Sentinel Notification System
# Supports: Telegram, Discord, Pushover, Ntfy, and custom webhooks

# Configuration file (create this with your credentials)
CONFIG_FILE="/etc/pihole-sentinel/notify.conf"

# Default event settings (can be overridden in config)
NOTIFY_FAILOVER="${NOTIFY_FAILOVER:-true}"
NOTIFY_RECOVERY="${NOTIFY_RECOVERY:-true}"
NOTIFY_FAULT="${NOTIFY_FAULT:-true}"
NOTIFY_STARTUP="${NOTIFY_STARTUP:-false}"

# Load configuration without executing it.
# This script runs as root (from keepalived), while notify.conf may be written
# by the unprivileged monitor service when both run on the same host. The file
# is therefore parsed as KEY="value" data with an allowlist of keys and never
# sourced, so its contents can not run commands as root.
load_notify_config() {
    local file="$1" line key value file_perms
    [ -f "$file" ] || return 0
    if [ -L "$file" ]; then
        echo "ERROR: $file is a symlink — refusing to load" >&2
        return 1
    fi
    file_perms=$(stat -c %a "$file" 2>/dev/null)
    if [ -n "$file_perms" ] && (( (8#$file_perms & 8#002) != 0 )); then
        echo "ERROR: $file is world-writable — refusing to load (fix: chmod 600 $file)" >&2
        return 1
    fi

    local re_quoted='^([A-Z_]+)="(([^"\\]|\\.)*)"[[:space:]]*(#.*)?$'
    local re_plain='^([A-Z_]+)=([^[:space:]"#]*)[[:space:]]*(#.*)?$'
    while IFS= read -r line || [ -n "$line" ]; do
        if [[ "$line" =~ $re_quoted ]]; then
            key="${BASH_REMATCH[1]}"
            value="${BASH_REMATCH[2]}"
            # Undo the escaping written by monitor.py: \\ \" \$ \` \!
            value=$(printf '%s' "$value" | sed -e 's/\\\([\\"$`!]\)/\1/g')
        elif [[ "$line" =~ $re_plain ]]; then
            key="${BASH_REMATCH[1]}"
            value="${BASH_REMATCH[2]}"
        else
            continue
        fi
        case "$key" in
            NOTIFY_FAILOVER | NOTIFY_RECOVERY | NOTIFY_FAULT | NOTIFY_STARTUP | \
                TELEGRAM_BOT_TOKEN | TELEGRAM_CHAT_ID | DISCORD_WEBHOOK_URL | \
                PUSHOVER_USER_KEY | PUSHOVER_APP_TOKEN | NTFY_TOPIC | NTFY_SERVER | \
                CUSTOM_WEBHOOK_URL)
                printf -v "$key" '%s' "$value"
                ;;
        esac
    done <"$file"
}

load_notify_config "$CONFIG_FILE" || exit 1

# Function to escape special characters for JSON
escape_json() {
    local text="$1"
    # Escape backslashes, quotes, and control characters
    text="${text//\\/\\\\}"      # Backslash
    text="${text//\"/\\\"}"      # Quote
    text="${text//$'\n'/\\n}"    # Newline
    text="${text//$'\r'/\\r}"    # Carriage return
    text="${text//$'\t'/\\t}"    # Tab
    echo "$text"
}

# Function to send Telegram notification
send_telegram() {
    local message="$1"
    if [ -n "$TELEGRAM_BOT_TOKEN" ] && [ -n "$TELEGRAM_CHAT_ID" ]; then
        curl -sS --fail -X POST "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage" \
            --data-urlencode "chat_id=${TELEGRAM_CHAT_ID}" \
            --data-urlencode "text=${message}" \
            --data-urlencode "parse_mode=HTML" \
            > /dev/null 2>&1 \
            || logger -t pihole-sentinel "WARNING: Telegram notification failed (exit $?)"
    fi
}

# Function to send Discord notification
send_discord() {
    local message="$1"
    local color="$2"  # Decimal color (e.g., 16711680 for red, 65280 for green)
    
    if [ -n "$DISCORD_WEBHOOK_URL" ]; then
        # Escape message for JSON safety
        local escaped_message
        escaped_message=$(escape_json "$message")
        local json_payload=$(cat <<EOF
{
  "embeds": [{
    "title": "🛡️ Pi-hole Sentinel Alert",
    "description": "${escaped_message}",
    "color": ${color},
    "timestamp": "$(date -u +%Y-%m-%dT%H:%M:%S.000Z)",
    "footer": {
      "text": "Pi-hole Sentinel HA Monitor"
    }
  }]
}
EOF
)
        curl -sS --fail -H "Content-Type: application/json" \
            -X POST -d "$json_payload" \
            "$DISCORD_WEBHOOK_URL" \
            > /dev/null 2>&1 \
            || logger -t pihole-sentinel "WARNING: Discord notification failed (exit $?)"
    fi
}

# Function to send Pushover notification
send_pushover() {
    local message="$1"
    local priority="$2"  # -2 to 2 (2 requires acknowledgment)
    
    if [ -n "$PUSHOVER_USER_KEY" ] && [ -n "$PUSHOVER_APP_TOKEN" ]; then
        curl -sS --fail -X POST https://api.pushover.net/1/messages.json \
            --data-urlencode "token=${PUSHOVER_APP_TOKEN}" \
            --data-urlencode "user=${PUSHOVER_USER_KEY}" \
            --data-urlencode "message=${message}" \
            --data-urlencode "title=Pi-hole Sentinel" \
            --data-urlencode "priority=${priority}" \
            > /dev/null 2>&1 \
            || logger -t pihole-sentinel "WARNING: Pushover notification failed (exit $?)"
    fi
}

# Function to send Ntfy notification
send_ntfy() {
    local message="$1"
    local priority="$2"  # max, high, default, low, min
    
    if [ -n "$NTFY_TOPIC" ]; then
        local ntfy_server="${NTFY_SERVER:-https://ntfy.sh}"
        curl -sS --fail -X POST "${ntfy_server}/${NTFY_TOPIC}" \
            -H "Title: Pi-hole Sentinel Alert" \
            -H "Priority: ${priority}" \
            -H "Tags: shield,pihole" \
            --data-raw "${message}" \
            > /dev/null 2>&1 \
            || logger -t pihole-sentinel "WARNING: Ntfy notification failed (exit $?)"
    fi
}

# Function to send custom webhook
send_webhook() {
    local message="$1"
    local state="$2"
    
    if [ -n "$CUSTOM_WEBHOOK_URL" ]; then
        # Escape message and hostname for JSON safety
        local escaped_message
        local escaped_hostname
        escaped_message=$(escape_json "$message")
        escaped_hostname=$(escape_json "$(hostname)")
        local json_payload=$(cat <<EOF
{
  "service": "pihole-sentinel",
  "hostname": "${escaped_hostname}",
  "state": "${state}",
  "message": "${escaped_message}",
  "timestamp": "$(date -u +%Y-%m-%dT%H:%M:%S.000Z)"
}
EOF
)
        curl -sS --fail -H "Content-Type: application/json" \
            -X POST -d "$json_payload" \
            "$CUSTOM_WEBHOOK_URL" \
            > /dev/null 2>&1 \
            || logger -t pihole-sentinel "WARNING: Webhook notification failed (exit $?)"
    fi
}

# Main notification function
notify() {
    local state="$1"
    local hostname=$(hostname)
    local timestamp=$(date "+%Y-%m-%d %H:%M:%S")
    local message=""
    local color=""
    local priority=""
    local should_notify=false
    
    case $state in
        MASTER)
            # Check if this is recovery (BACKUP->MASTER) or startup
            if [ "$NOTIFY_RECOVERY" = "true" ]; then
                should_notify=true
            fi
            message="🟢 <b>${hostname}</b> is now MASTER\n⏰ ${timestamp}\n✅ DHCP server enabled\n🌐 Virtual IP active"
            color="65280"  # Green
            priority="high"
            ;;
        BACKUP)
            # This means another node took over (failover event)
            if [ "$NOTIFY_FAILOVER" = "true" ]; then
                should_notify=true
            fi
            message="🟡 <b>${hostname}</b> is now BACKUP\n⏰ ${timestamp}\n⏸️ DHCP server disabled\n👀 Monitoring MASTER"
            color="16776960"  # Yellow
            priority="default"
            ;;
        FAULT)
            if [ "$NOTIFY_FAULT" = "true" ]; then
                should_notify=true
            fi
            message="🔴 <b>${hostname}</b> entered FAULT state\n⏰ ${timestamp}\n❌ DHCP server disabled\n⚠️ Service issues detected"
            color="16711680"  # Red
            priority="2"  # Emergency for Pushover
            ;;
        STARTUP)
            if [ "$NOTIFY_STARTUP" = "true" ]; then
                should_notify=true
            fi
            message="ℹ️ <b>${hostname}</b> monitoring started\n⏰ ${timestamp}\n🚀 Pi-hole Sentinel active"
            color="3447003"  # Blue
            priority="default"
            ;;
        *)
            message="ℹ️ <b>${hostname}</b> state changed to ${state}\n⏰ ${timestamp}"
            color="3447003"  # Blue
            priority="default"
            should_notify=true
            ;;
    esac
    
    # Only send if event is enabled
    if [ "$should_notify" = "true" ]; then
        send_telegram "$message"
        send_discord "$message" "$color"
        send_pushover "$message" "$priority"
        send_ntfy "$message" "$priority"
        send_webhook "$message" "$state"
    fi
}

# Execute if called directly with state parameter
if [ $# -eq 1 ]; then
    notify "$1"
fi
