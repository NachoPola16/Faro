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
- Status: the aggregator, the web panel and the status-bar integration ([integrations/](integrations/README.md)) are implemented and tested. A desktop tray client is designed but not built.

<p align="center">
  <img alt="The panel when something is down: a red band saying Problem, the list of what is down and the latest alerts" src="docs/img/panel-red.png" width="49%">
  <img alt="The panel with a warning: an amber band saying Attention" src="docs/img/panel-amber.png" width="49%">
</p>

```mermaid
flowchart LR
    PP[PingPoint NOC] --> A
    N[ntfy topics<br>Wazuh, Kuma, TrueNAS...] --> A
    A["Aggregator<br>(read-only)"] -->|"/api/v1/state<br>/api/v1/events (SSE)"| P[Web panel / PWA]
    A --> B[Status bar<br>YASB, Waybar, polybar]
    A -.-> T[Tray client<br>planned]
```

## Try it in one minute

No lab needed: demo mode serves invented data that cycles green, amber and red.

```bash
cd aggregator
uv sync
FARO_TOKENS_FILE=demo-tokens.json uv run python -m aggregator.tokens_cli add me   # prints a token once
FARO_TOKENS_FILE=demo-tokens.json FARO_DEMO=1 uv run python -m aggregator
```

Open <http://127.0.0.1:8300/>, paste the token and watch the colour change every 10 s.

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
| `GET /` | the web panel (static, no data in it; the token is asked in the browser) |
| `GET /healthz` | liveness (503 if polling has stalled) |
| `GET /api/v1/state` | overall colour, sources, what is down, recent alerts |
| `GET /api/v1/events` | Server-Sent Events: `alert_new`, `alert_resolved`, `down_new`, `down_resolved`, `overall_changed` |
| `GET /api/v1/links` | the tool links configured for the panel (`FARO_WEB_LINKS`) |

## Docker

```bash
cd deploy
cp env.example faro.env        # fill in the read-only accounts; never commit it
docker compose -f compose.example.yml up -d --build
docker compose -f compose.example.yml exec faro /app/.venv/bin/python -m aggregator.tokens_cli add pc
```

The client token travels in an `Authorization` header and the panel keeps it in the browser, so serve it over HTTPS (a reverse proxy) on any network you do not fully trust. Demo mode refuses to start next to real sources, so a stray `FARO_DEMO=1` cannot hide a real outage.

Without Docker, `sh deploy/install-systemd.sh` (as root, from a checkout; needs Python 3.13) sets up a virtualenv and the hardened unit [deploy/faro.service](deploy/faro.service). Keep it on the LAN or behind a VPN: it is not meant for the internet.

## License

MIT, see [LICENSE](LICENSE).

## Changing the project name

The name lives in `aggregator/src/aggregator/branding.py` (name and environment prefix), `pyproject.toml` and the docs. Run `python tools/rename.py NewName` (try `--dry-run` first), then `uv lock` in `aggregator/` and `gh repo rename NewName`.
