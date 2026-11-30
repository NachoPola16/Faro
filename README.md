# Faro

Home-lab status at a glance. A **read-only aggregator** merges PingPoint NOC, [ntfy](https://ntfy.sh) (which can carry alerts from Wazuh, Uptime Kuma, TrueNAS, Proxmox…) and more into a single green / amber / red state with the list of what is down and the latest alerts. Clients (tray app, status-bar widgets, dashboards) show it without opening anything.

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
