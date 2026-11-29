"""
Dashboard GUI review (0.33.0).

- Chart.js is bundled and served by the monitor: the dashboard works
  without internet access and never waits forever for a CDN.
- DNS-only mode hides the DHCP parts of the dashboard.
- The pages follow the system dark-mode setting and use English text.
"""

import base64
import hashlib
import importlib
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

REPO_ROOT = Path(__file__).parent.parent
DASHBOARD = REPO_ROOT / "dashboard"
sys.path.insert(0, str(REPO_ROOT))

# SRI hash of chart.js@3.9.1/dist/chart.min.js on jsdelivr and cdnjs
CHART_SRI = "9MhbyIRcBVQiiC7FSd7T38oJNj2Zh+EfxS7/vjhBi4OOT78NlHSnzM31EZRWR1LZ"


def _read(name):
    return (DASHBOARD / name).read_text()


def test_bundled_chart_js_is_the_pinned_release():
    data = (DASHBOARD / "chart.min.js").read_bytes()
    digest = base64.b64encode(hashlib.sha384(data).digest()).decode()
    assert digest == CHART_SRI
    assert b"Chart.js v3.9.1" in data[:200]


def test_dashboard_loads_local_chart_first():
    html = _read("index.html")
    local = html.index('<script src="/static/chart.min.js"></script>')
    assert "cdnjs.cloudflare.com" not in html
    # The CDN copy is only a fallback, pinned with the same SRI hash
    assert html.index("cdn.jsdelivr.net/npm/chart.js@3.9.1") > local
    assert CHART_SRI in html


def test_dashboard_does_not_wait_forever_for_chart_js():
    html = _read("index.html")
    assert "function waitForChart(timeoutMs = 5000)" in html
    init = html[html.index("async function initializeApp()") :]
    # Node cards (status) are loaded before waiting for the chart library
    assert init.index("await fetchStatus();") < init.index("await waitForChart();")


def test_installer_and_updater_ship_chart_js():
    install = (REPO_ROOT / "install.py").read_text()
    assert '"dashboard/chart.min.js", "/opt/pihole-monitor/"' in install
    assert '("dashboard/chart.min.js", f"{staging_dir}/chart.min.js")' in install
    assert "cp {staging_dir}/chart.min.js /opt/pihole-monitor/" in install
    rollout = _read("sentinel_rollout.py")
    assert '"dashboard/chart.min.js": f"{MONITOR_DIR}/chart.min.js"' in rollout


def test_dns_only_hides_dhcp_ui():
    html = _read("index.html")
    assert "indicator.style.display = dhcpEnabled ? '' : 'none';" in html
    assert "leasesPill.style.display = dhcpEnabled ? '' : 'none';" in html
    assert '${dhcpMonitoring ? `<div class="status-item" title="${dhcpTooltip}">' in html
    assert "hidden: !showLeases," in html
    assert "display: showLeases," in html


@pytest.mark.parametrize("page", ["index.html", "settings.html", "login.html"])
def test_pages_follow_system_dark_mode(page):
    assert "prefers-color-scheme: dark" in _read(page)


@pytest.mark.parametrize("page", ["index.html", "settings.html", "login.html"])
def test_pages_are_english(page):
    html = _read(page)
    for dutch in ["Laden", "Geen recente", "nl-NL"]:
        assert dutch not in html, dutch


def test_settings_shows_system_card_and_all_nodes_wording():
    html = _read("settings.html")
    assert 'id="system-card"' in html
    assert "/api/settings/system" in html
    assert "both nodes" not in html


def test_env_example_documents_login_settings():
    example = _read(".env.example")
    for key in ["DASHBOARD_PASSWORD_HASH=", "SESSION_TTL_DAYS=", "BIND_PORT=", "DHCP_MODE"]:
        assert key in example, key


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    import _pytest.monkeypatch

    tmp = tmp_path_factory.mktemp("gui")
    mp = _pytest.monkeypatch.MonkeyPatch()
    for k, v in {
        "PRIMARY_IP": "10.10.101.10",
        "PRIMARY_PASSWORD": "pw",
        "SECONDARY_IP": "10.10.101.20",
        "SECONDARY_PASSWORD": "pw",
        "VIP_ADDRESS": "10.10.101.2",
        "DB_PATH": str(tmp / "monitor.db"),
        "API_KEY": "test_api_key_gui",
        "NOTIFY_CONFIG_PATH": str(tmp / "notify.json"),
    }.items():
        mp.setenv(k, v)
    sys.modules.pop("dashboard.monitor", None)
    monitor = importlib.import_module("dashboard.monitor")
    from fastapi.testclient import TestClient

    with (
        patch.object(monitor, "monitor_loop", new=AsyncMock(return_value=None)),
        patch.object(monitor, "daily_cleanup_loop", new=AsyncMock(return_value=None)),
    ):
        with TestClient(monitor.app, raise_server_exceptions=False) as c:
            yield c
    mp.undo()


def test_chart_js_is_served_without_login(client):
    resp = client.get("/static/chart.min.js")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/javascript")
    assert resp.content == (DASHBOARD / "chart.min.js").read_bytes()


def test_csp_no_longer_allows_cdnjs(client):
    csp = client.get("/login").headers["content-security-policy"]
    assert "cdnjs.cloudflare.com" not in csp
    assert "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net;" in csp
