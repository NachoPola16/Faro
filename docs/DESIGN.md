# Faro: design

Faro shows the state of a home lab at a glance: is anything down, are there alerts, is the internet up. A **read-only aggregator** merges several sources into one state, and **clients** (a desktop tray app, status-bar widgets, a wall tablet, a web dashboard) display it so nobody has to open each tool.

## Goals
- One reliable green / amber / red state, the list of what is down and the recent alerts.
- Tell apart three situations: "a service is failing", "this PC has no internet" and "a source is not answering / data is stale".
- Desktop notifications only for critical alerts and outages; everything else just changes the colour and shows in the list.
- One source of truth shared by every client. Credentials live only in the aggregator; each client holds its own read-only token.

## Non-goals (v1)
- Actions (acknowledge, silence, restart, terminals). Read-only.
- Replacing the tools it reads from (PingPoint NOC, Uptime Kuma, a SOC): Faro reads them, it does not replace them.
- Exposure to the internet: LAN or VPN only.
- Persistent history: only the latest state is kept, in memory.

## Failure modes it must avoid
- Reporting "all good" when a source is down or its data is stale.
- Nagging with notifications for minor alerts.
- Any credential reaching a client or the repository.

## Sources (v1)
Each source is polled with a timeout and labelled `current`, `stale` or `unavailable` with its timestamp.

| Source | Provides | Access |
|---|---|---|
| PingPoint NOC | devices (`/api/overview`), firing alerts (`/api/alerts`) | read-only account: `POST /api/login` then a Bearer token |
| ntfy | latest messages of the configured topics (`/<topics>/json?poll=1&since=…`) | read-only token |

ntfy is a stream of messages, not a state: an alert counts as active for `FARO_NTFY_ACTIVE_HOURS` (default 6) unless a resolution message (title or tags matching `FARO_NTFY_RESOLVED_PATTERN`) of the same topic and base title arrives. Uptime Kuma, Wazuh, TrueNAS or Proxmox enter through ntfy; a direct Uptime Kuma source is postponed.

## Overall state
- **red**: a device or service is down, or a critical alert is firing, or the key source (PingPoint) is `unavailable`.
- **amber**: stale data, a firing warning alert, a non-key source unavailable, or PingPoint's alert engine not `ok`.
- **green**: none of the above. Informational alerts never colour the state.
- "Critical" = ntfy priority ≥ 4 or severity `critical`.
- A source becomes `stale` after 3 consecutive failed polls and `unavailable` after 300 s without valid data. If the poll loop itself stalls for 300 s, `/api/v1/state` reports red and `/healthz` answers 503: a frozen green is never served.

## Aggregator
- Python 3.13, FastAPI, uv. In-memory state; one asynchronous poll per source with a total per-source deadline (`FARO_FETCH_TIMEOUT_SECONDS`).
- `GET /api/v1/state`: versioned JSON (`schema_version`, `generated_at`, `overall`, `sources`, `down`, `alerts{counts, recent≤10}`).
- `GET /api/v1/events` (Server-Sent Events): `alert_new`, `alert_resolved`, `down_new`, `down_resolved`, `overall_changed`, each with a monotonically increasing id; `Last-Event-ID` resumes; a heartbeat comment keeps idle streams alive; slow subscribers are dropped and must reconnect; at most `FARO_MAX_STREAMS_PER_CLIENT` streams per token.
- `GET /healthz`: open liveness check.
- Auth: Bearer token per client (`pc`, `tablet`, …), stored as SHA-256 hashes in a file, managed with `python -m aggregator.tokens_cli`. Revocation takes effect without restarting and closes that client's open streams. The service refuses to start without at least one token. No CORS, no API docs endpoint.

## Clients (planned)

All clients are read-only and talk to the aggregator with their own Bearer token.

- **Web panel** (`web/`): a dashboard served by the aggregator itself, installable as a PWA. One UI for any browser, phone or wall tablet, with nothing to install.
- **Desktop shell** (`desktop/`, Rust with Tauri 2): tray icon coloured by state, desktop notifications only for critical alerts and outages, and a window that shows the web panel. Precedence of local conditions: "no internet on this PC" > "aggregator unreachable" > aggregator state. It exposes a read-only endpoint on `127.0.0.1` so other tools can read the combined state. On Linux the tray needs a StatusNotifierItem host (KDE, XFCE, Cinnamon and MATE have one; GNOME needs the AppIndicator extension).
- **Status bar** (`bar/`): a bar written from scratch, as one more window of the same Tauri app (a webview positioned as an application bar), so it shares the UI code with the panel. Windows: the app-bar API through the `windows` crate. Linux: layer-shell on Wayland compositors that implement it (KDE, wlroots-based; GNOME does not) and struts on X11. Known risk: there is little prior art for a Windows app-bar in Rust, so it starts as a prototype.
- **Integrations** (`integrations/`): until the bar exists, snippets for existing bars (YASB, Waybar, polybar) that read the local endpoint.

Repository layout: `aggregator/`, `web/`, `desktop/`, `bar/`, `integrations/`, `assets/` (icons), `tools/`.

### Licensing
Faro is MIT. Third-party code is not copied unless its licence allows it: MIT/BSD/Apache code keeps its copyright notice and licence text (listed in `THIRD_PARTY_NOTICES.md`), and GPL code is never used. The bar and the panel are original code; ideas and behaviours of other projects are not code and need no notice.

## Roadmap

Validate before building more. Order:

1. Deploy the aggregator.
2. Show it in an existing status bar with a small script that reads `/api/v1/state` (nothing new to build).
3. Use it for a week or two and adjust what is shown and when it notifies.
4. Minimal web panel.
5. Desktop shell (tray and notifications).
6. Own status bar, only if the earlier steps still leave a need for it.

The web panel is deliberately minimal: overall colour, what is down, the latest alerts and links to the tools behind them. It is not a second NOC; the source tools keep their own dashboards.

## Constraints
- No real addresses, hostnames, topics or keys in the repository or in test fixtures.
- Nothing is deployed or published without the author's go-ahead.
