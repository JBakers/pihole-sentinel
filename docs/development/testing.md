# Testing Guide

**Last Updated:** 2026-11-28
**Current Tests:** 632 collected (`pytest --collect-only`)
**Coverage:** `dashboard/monitor.py` 73%, `install.py` 28% (default suite);
integration tests available via Docker

> This document consolidates the former TESTING_WORKFLOW.md and TEST_COVERAGE_PLAN.md
> into a single testing reference.

---

## Quick Start

```bash
source venv/bin/activate
make test             # Run all tests with coverage
make test-cov         # HTML coverage report (htmlcov/)
make lint             # Code quality (pylint, flake8)
make format           # Auto-format (black, isort)
```

---

## Test Suite Overview

### Current Test Files

| File                                  | Tests | Coverage Area                                          |
| ------------------------------------- | ----- | ------------------------------------------------------ |
| `test_access_hardening.py`            | 19    | Restricted monitor key, forced command, password hash  |
| `test_additional_coverage.py`         | 34    | Masking, settings merge, reminders, snooze             |
| `test_api_handlers.py`                | 25    | Pi-hole API calls, response handling                   |
| `test_audit_fixes.py`                 | 17    | Installer key/sync.conf reuse, sync temp dirs          |
| `test_check_pihole_service_script.py` | 5     | `check_pihole_service.sh` behaviour                    |
| `test_check_pihole_simple.py`         | 19    | Per-node Pi-hole health check                          |
| `test_cleanup_db.py`                  | 7     | Database retention cleanup                             |
| `test_database_schema.py`             | 9     | Schema and migration                                   |
| `test_debug_override.py`              | 13    | Test-mode node override                                |
| `test_dhcp_auto_detection.py`         | 28    | DHCP auto-detection and SSH push                       |
| `test_dhcp_parsing.py`                | 29    | DHCP config parsing, state detection                   |
| `test_dns_latency.py`                 | 11    | DNS latency health check                               |
| `test_event_debounce.py`              | 17    | Event/fault debounce timing                            |
| `test_install.py`                     | 46    | install.py preflight, rollback, uninstall              |
| `test_integration.py`                 | 18    | Two-node Docker integration (skipped without Docker)   |
| `test_integration_nnode.py`           | 8     | Three-node Docker integration (skipped without Docker) |
| `test_mock_pihole_dns.py`             | 3     | UDP DNS mock response builder                          |
| `test_monitor_coverage.py`            | 153   | API endpoints, login, sessions, helpers                |
| `test_monitor_helpers.py`             | 46    | Webhook validation, snooze, node issues                |
| `test_node_config.py`                 | 16    | Multi-node configuration loading                       |
| `test_notification_transitions.py`    | 5     | Notification state machine                             |
| `test_send_notification.py`           | 29    | Notification providers and templates                   |
| `test_system_settings.py`             | 11    | System settings loading/saving                         |
| `test_update_check.py`                | 21    | Update check and version comparison                    |
| `test_validation.py`                  | 30    | Input validation, injection prevention                 |
| `test_vip_detection.py`               | 13    | VIP location, MAC extraction, ARP                      |

### Well Tested

- Input validation (IP, subnet, interface, port, username)
- Injection attack prevention (SQL, XSS)
- DHCP configuration parsing and state detection
- VIP/MAC detection logic
- Pi-hole API authentication

### Not Yet Fully Tested (Gaps)

- Full async monitor loop branching in `dashboard/monitor.py`
- Database operations under load (SQLite retention/cleanup scenarios)
- Notification provider delivery behaviour with real remote APIs
- Reverse proxy / forwarded-header deployment paths
- Long-running failover soak tests (multi-day)

---

## Test Architecture

```
                    ▲
                   / Manual    \   Failover, DHCP, browser compat
                  /  Tests      \
                 ▲               ▼
                / Integration    \   API endpoints, async ops, DB
               /  Tests          \
              ▲                   ▼
            / Unit Tests         \   Validation, models, handlers
           / (220+ default tests) \
           ▲▲▲▲▲▲▲▲▲▲▲▲▲▲▲▲▲▲▲▲▲▼
           Automated & Fast (CI/CD)
```

---

## Running Tests

```bash
# All tests
pytest

# Specific file
pytest tests/test_validation.py -v

# Specific test class
pytest tests/test_error_handling.py::TestExceptionHierarchy -v

# With print output visible
pytest tests/test_install.py -s

# With debugger on failure
pytest tests/test_vip_detection.py --pdb

# Only async tests
pytest -m asyncio

# Coverage report
pytest --cov=dashboard --cov=install --cov-report=html
```

---

## Automated Quality Scripts

Located in `.github/scripts/`:

| Script                     | Purpose                                    |
| -------------------------- | ------------------------------------------ |
| `run-all-tests.sh`         | Master runner: syntax + quality + security |
| `run-syntax-checks.sh`     | Python & Bash syntax validation            |
| `run-quality-checks.sh`    | print() statements, CRLF, required files   |
| `run-security-scans.sh`    | Hardcoded secrets, bandit, permissions     |

```bash
# Run all quality checks
./.github/scripts/run-all-tests.sh
```

---

## Coverage

`make test` enforces the 60% coverage gate for `dashboard/` (`fail_under` in
`pytest.ini`). The largest
untested areas are the async monitor loop and the SSH deployment paths in
`install.py`, which are exercised by the Docker integration suites instead.

### Test Infrastructure

- **pytest** — Test runner
- **pytest-asyncio** — Async test support
- **pytest-cov** — Coverage reporting
- **unittest.mock** — Mocking/patching
- **aioresponses** — Mock aiohttp responses

---

## CI/CD Integration

### GitHub Actions Workflows

| Workflow                      | Trigger              | Purpose                          |
| ----------------------------- | -------------------- | -------------------------------- |
| `code-quality.yml`            | Push to develop/main | Syntax, quality, security checks |
| `enforce-merge-direction.yml` | Pull requests        | Validate merge direction         |

### Makefile Targets

```bash
make help              # Show all commands
make test              # Run all tests with coverage
make test-cov          # HTML coverage report
make lint              # Code quality (pylint, flake8)
make format            # Auto-format (black, isort)
SAFETY_API_KEY=<key> make check-security    # Bandit plus Safety project scan
```

---

## Manual Testing (Production)

### Pre-Deployment Checklist

- [ ] Backup existing configuration
- [ ] Dependencies updated (`pip install -r requirements.txt`)
- [ ] `.env` file configured with API_KEY
- [ ] Services restarted after update

### Failover Test Procedure

1. **Verify initial state:** both Pi-holes online, VIP on primary
2. **Trigger failover:** `systemctl stop pihole-FTL` on primary
3. **Verify:** VIP moves to secondary within 5s, DNS still resolves
4. **Restore:** `systemctl start pihole-FTL` on primary
5. **Verify:** VIP returns to primary, recovery notification sent

### Dashboard Verification

```bash
# API authentication
curl -s http://<monitor>:8080/api/status                    # -> 403
curl -s -H "X-API-Key: <key>" http://<monitor>:8080/api/status  # -> 200

# Core endpoints
curl -s -H "X-API-Key: <key>" http://<monitor>:8080/api/events?limit=10
curl -s -H "X-API-Key: <key>" http://<monitor>:8080/api/history?hours=1
curl -s -H "X-API-Key: <key>" http://<monitor>:8080/api/notifications/settings
```

### Release Sign-Off Criteria (develop -> main)

Record release evidence with
[`release-test-report-template.md`](release-test-report-template.md).

- [ ] All automated tests pass
- [ ] Failover tested and working (< 5s)
- [ ] DNS disruption < 3s
- [ ] Release candidate stable in the target environment
- [ ] No critical bugs
- [ ] Browser compatibility verified
- [ ] Security audit passed

---

## Docker Integration Tests

### Setup

```bash
make docker-up              # Start mock environment
make docker-integration     # Run automated integration tests
make docker-status          # Manual status overview
make docker-down            # Cleanup
```

> Integration tests are marked with `@pytest.mark.integration` and excluded
> from `make test` by default to keep the default suite fast.

### Automated Tests (pytest)

Run via `make docker-integration`. Tests use the mock Pi-hole control API
to simulate failures and verify monitor responses.

| Test                                      | Scenario                     | Validates                               |
| ----------------------------------------- | ---------------------------- | --------------------------------------- |
| `test_primary_offline_detected`           | Primary FTL stops            | Monitor detects offline                 |
| `test_primary_failure_logs_event`         | Primary FTL stops            | Event appears in timeline               |
| `test_secondary_offline_detected`         | Secondary FTL stops          | Monitor detects offline                 |
| `test_secondary_failure_logs_event`       | Secondary FTL stops          | Event appears in timeline               |
| `test_dhcp_disabled_on_primary_detected`  | DHCP crash on primary        | DHCP=false in status                    |
| `test_secondary_dhcp_state_reported`      | Steady state                 | DHCP field exists in response           |
| `test_primary_stats_nonzero`              | Healthy state                | queries, blocked, clients > 0           |
| `test_secondary_stats_nonzero`            | Healthy state                | queries > 0                             |
| `test_primary_mock_has_dhcp_enabled`      | MASTER config                | DHCP=true                               |
| `test_secondary_dhcp_disabled`            | BACKUP config                | DHCP=false                              |
| `test_primary_dns_resolving_when_healthy` | Healthy DNS mock             | `primary.dns=true`                      |
| `test_primary_dns_failure_detected`       | DNS disabled via control API | `primary.dns=false`                     |
| `test_failure_and_recovery_events`        | Failure + recovery           | Both events logged                      |
| `test_leases_present`                     | Fake clients active          | leases >= 3                             |
| `test_full_recovery`                      | Offline → reset → check      | All systems healthy                     |
| `test_history_has_entries`                | After polling                | History not empty                       |
| `test_vip_status_present`                 | Healthy state                | VIP field present in status             |
| `test_history_entries_have_fields`        | After polling                | History entries include expected fields |

### Visual Checklist (Manual)

After `make docker-up`, open `http://localhost:8080` in a browser.

#### V1. Dashboard Layout

- [ ] Both node cards visible and correctly labeled (Primary / Secondary)
- [ ] Stats show values > 0 (queries, blocked, clients)
- [ ] DHCP leases indicator shows a count
- [ ] Status graph loads and renders data points

#### V2. Failover Visual

- [ ] Run `make docker-failover`
- [ ] Primary card turns red / shows offline status within ~15s
- [ ] Events timeline shows failure event with timestamp
- [ ] Run `make docker-recover`
- [ ] Primary card returns to green / healthy
- [ ] Events timeline shows recovery event

#### V3. DHCP Indicator

- [ ] "DHCP Active" badge visible when DHCP is in use (green)
- [ ] Toggle primary DHCP off: `curl -X POST localhost:8001/mock/set-state -H 'Content-Type: application/json' -d '{"dhcp_enabled":false}'`
- [ ] After ~30s, indicator updates to reflect DHCP state change

#### V4. Dark Mode

- [ ] Toggle dark mode via UI switch
- [ ] All text remains readable
- [ ] Cards, graphs, and indicators adapt correctly

#### V5. Mobile Responsive

- [ ] Open dashboard at 375px width (phone)
- [ ] Cards stack vertically
- [ ] No horizontal scrolling required

---

## References

- [pytest Documentation](https://docs.pytest.org/)
- [pytest-asyncio Documentation](https://pytest-asyncio.readthedocs.io/)
- [Coverage.py Documentation](https://coverage.readthedocs.io/)
- [tests/README.md](../../tests/README.md) — Test organization and execution guide
