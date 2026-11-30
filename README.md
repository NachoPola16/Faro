# Faro

<p align="center">
  <a href="https://github.com/NachoPola16/Faro/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/NachoPola16/Faro/ci.yml?label=CI"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue"></a>
  <img alt="Python 3.13" src="https://img.shields.io/badge/python-3.13-3776AB?logo=python&logoColor=white">
  <img alt="Linux, Windows, macOS" src="https://img.shields.io/badge/platform-Linux%20%7C%20Windows%20%7C%20macOS-555555">
</p>

**One colour for your whole home lab: green, amber or red.**

Faro is a **read-only aggregator** that merges [PingPoint NOC](https://github.com/pingpoint-noc/pingpoint-noc), [ntfy](https://ntfy.sh) (which can carry alerts from Wazuh, Uptime Kuma, TrueNAS, Proxmox…) and more into a single overall state, with the list of what is down and the latest alerts. Clients (tray app, status-bar widgets, dashboards) show it without opening anything.

## Why

Home labs end up with five dashboards and a pile of notifications. Faro answers one question, "is everything fine?", with a single API and a push stream, so a status bar or a wall display can show it at a glance. It only reads: it never restarts or changes anything.

- Design: [docs/DESIGN.md](docs/DESIGN.md).
- Status: the aggregator is implemented and tested. Clients (web panel, desktop shell, status bar) are designed in [docs/DESIGN.md](docs/DESIGN.md); the bar integration is already here: [integrations/](integrations/README.md).

## Aggregator

Requirements: Python 3.13 and [uv](https://docs.astral.sh/uv/). Works on Linux, Windows and macOS.

```bash
cd aggregator
uv sync
uv run pytest -q                           # run the tests
uv run python -m aggregator.tokens_cli add pc    # create a client token (shown once)
uv run python -m aggregator                      # start the service
```

It is configured with `FARO_*` environment variables (see `aggregator/src/aggregator/config.py`): PingPoint URL and read-only account, ntfy URL, token and topics, the tokens file, polling and timeouts.

API (Bearer token, LAN only):

| Endpoint | Purpose |
|---|---|
| `GET /healthz` | liveness (503 if polling has stalled) |
| `GET /api/v1/state` | overall colour, sources, what is down, recent alerts |
| `GET /api/v1/events` | Server-Sent Events: `alert_new`, `alert_resolved`, `down_new`, `down_resolved`, `overall_changed` |

## License

MIT, see [LICENSE](LICENSE).

## Changing the project name

The name lives in `aggregator/src/aggregator/branding.py` (name and environment prefix), `pyproject.toml` and the docs. Run `python tools/rename.py NewName` (try `--dry-run` first), then `uv lock` in `aggregator/` and `gh repo rename NewName`.
