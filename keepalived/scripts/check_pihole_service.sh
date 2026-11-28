#!/bin/bash

# 1. Check if the FTL service is active at all
if ! systemctl is-active --quiet pihole-FTL; then
    exit 1
fi

# 2. Check if DNS functionality responds locally
if ! timeout 2 dig @127.0.0.1 pi.hole +short &>/dev/null; then
    exit 1
fi

# 3. DHCP port check: only when Pi-hole itself reports DHCP as active.
# Read the value through pihole-FTL instead of parsing pihole.toml: a sed
# section range starting at [dhcp] runs on into later nested tables (such as
# [ntp.ipv4], which has its own "active = true") and then fails this check on
# nodes where DHCP is disabled, e.g. in a DNS-only setup.
if pihole-FTL --config dhcp.active 2>/dev/null | grep -qx "true"; then
    if ! ss -ulnp 2>/dev/null | grep -q ':67'; then
        exit 1
    fi
fi

# If all checks pass, the service is healthy
exit 0
