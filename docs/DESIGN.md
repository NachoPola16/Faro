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

PingPoint's own intent is respected: a guest it reports as `powered_off` and an alert it reports as silenced are not counted as down or firing.

ntfy is a stream of messages, not a state: an alert counts as active for `FARO_NTFY_ACTIVE_HOURS` (default 6) unless a resolution message (title or tags matching `FARO_NTFY_RESOLVED_PATTERN`) of the same topic and base title arrives. Topics that never send a resolution (a SIEM, say) can expire sooner with `FARO_NTFY_TOPIC_HOURS="topic=hours,..."`. Uptime Kuma, Wazuh, TrueNAS or Proxmox enter through ntfy; a direct Uptime Kuma source is postponed.

## Overall state
- **red**: a device or service is down, or a critical alert is firing, or the key source (PingPoint) is `unavailable`.
- **amber**: stale data, a firing warning alert, a non-key source unavailable, or PingPoint's alert engine not `ok`.
- **green**: none of the above. Informational alerts never colour the state.
- "Critical" = ntfy priority ≥ 4 or severity `critical`.
- A source becomes `stale` after 3 consecutive failed polls and `unavailable` after 300 s without valid data. If the poll loop itself stalls for 300 s, `/api/v1/state` reports red and `/healthz` answers 503: a frozen green is never served.

## Aggregator
- Python 3.13, FastAPI, uv. In-memory state; one asynchronous poll per source with a total per-source deadline (`FARO_FETCH_TIMEOUT_SECONDS`).
- `GET /api/v1/state`: versioned JSON (`schema_version`, `generated_at`, `overall`, `overall_since` (when the colour last changed; additive, same schema version), `sources`, `down`, `alerts{counts, recent≤10}`).
- `GET /api/v1/events` (Server-Sent Events): `alert_new`, `alert_resolved`, `down_new`, `down_resolved`, `overall_changed`, each with a monotonically increasing id; `Last-Event-ID` resumes; a heartbeat comment keeps idle streams alive; slow subscribers are dropped and must reconnect; at most `FARO_MAX_STREAMS_PER_CLIENT` streams per token.
- `GET /healthz`: open liveness check.
- Auth: Bearer token per client (`pc`, `tablet`, …), stored as SHA-256 hashes in a file, managed with `python -m aggregator.tokens_cli`. Revocation takes effect without restarting and closes that client's open streams. The service refuses to start without at least one token. No CORS, no API docs endpoint.

## Clients

All clients are read-only and talk to the aggregator with their own Bearer token. Faro is the home / server layer; PC telemetry (CPU, GPU, volume, workspaces, battery) stays in whatever bar the user already runs.

- **Bar integration** (`integrations/`, implemented): `status_cli.py`, own code and standard library only, prints one line (label, tooltip, state class) for YASB, Waybar or polybar. A glance shows colour and a count; hovering lists what is down and the latest alerts.
- **Web panel** (`aggregator/src/aggregator/web/`, implemented): a deliberately minimal page served by the aggregator and installable as a PWA: overall colour, what is down, the latest alerts, source freshness and links to the tools behind them (`FARO_WEB_LINKS`, returned by `/api/v1/links`). It is not a second NOC. It is meant to be opened as an app window pinned on a spare monitor, and the same page serves a wall tablet or a phone. Design rules: dark, the state colour is the only accent and fills a band at the top, large type for reading at 2 m, state never conveyed by colour alone (words, tags, shapes).
  - The HTML, JS and CSS are public and carry no data; the page asks for a client token and keeps it in `localStorage` (LAN, read-only token; "Forget token" clears it). A rejected token clears it too.
  - Strict CSP (`default-src 'self'`, no inline script or style), `nosniff`, `no-referrer`; files are served from a fixed whitelist, never from a path taken from the request. Everything from the API is written with `textContent`.
  - Live updates: `fetch` streaming of `/api/v1/events` (EventSource cannot send the Authorization header) with `Last-Event-ID` and exponential back-off; any event reloads the state. A failed refresh turns the panel grey ("no connection") at once and a state older than 120 s is never shown as healthy.
  - The service worker caches only the static shell and never touches `/api/`.
  - `FARO_WEB_ENABLED=false` turns the panel off.
- **Demo mode** (`FARO_DEMO=1`): a synthetic source with invented names cycles green, amber and red and replaces the real sources, to try the panel and the bar without a lab.
- **Desktop shell** (`desktop/`, optional, Rust with Tauri 2): tray icon, desktop notifications only for critical alerts and outages, and the local "no internet on this PC" check. Built only if the panel plus ntfy turn out not to be enough. Precedence of local conditions: "no internet on this PC" > "aggregator unreachable" > aggregator state. On Linux the tray needs a StatusNotifierItem host (KDE, XFCE, Cinnamon and MATE have one; GNOME needs the AppIndicator extension).
- **Own status bar** (not planned): if a richer bar is ever needed, prefer proposing a generic widget to an existing MIT-licensed bar (for example YASB), or keep a fork under `bar/` with its licence and notice in `THIRD_PARTY_NOTICES.md`. Bars written in different languages and toolkits cannot share code, so only ideas are shared between them.

Repository layout: `aggregator/` (includes the web panel), `integrations/`, `deploy/` (Docker, systemd), `assets/` (icons), `tools/`; `desktop/` if it is ever built.

### Licensing
Faro is MIT. Third-party code is not copied unless its licence allows it: MIT/BSD/Apache code keeps its copyright notice and licence text (listed in `THIRD_PARTY_NOTICES.md`), and GPL code is never used. The integrations, the panel and any future bar are original code; ideas and behaviours of other projects are not code and need no notice.

## Roadmap

Validate before building more. Order:

1. Deploy the aggregator (`deploy/` is ready; needs the real accounts).
2. Bar integration (`integrations/`) in the bar the user already has (done, tested against the demo mode).
3. Minimal web panel, opened as an app window pinned on a spare monitor (done).
4. Use it for a week or two and adjust what is shown and when it notifies.
5. Desktop shell (tray and notifications), only if something is still missing.
6. Own status bar: not planned; see the note under Clients if that changes.

## Constraints
- No real addresses, hostnames, topics or keys in the repository or in test fixtures.
- Nothing is deployed or published without the author's go-ahead.

## Panel as a wall display

The panel is meant to be left on all day on a secondary monitor or a tablet: a clock fills the band next to the state word, the content shifts a few pixels every five minutes (burn-in), the band dims between 23:00 and 07:00, and full screen (button, `f` key or double click on the band) also asks the browser to keep the screen awake. The state word is the only `aria-live` region, and it is rewritten only when it changes.
