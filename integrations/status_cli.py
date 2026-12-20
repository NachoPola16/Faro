"""Print the aggregator state as one line for a status bar (YASB, Waybar, polybar...). Standard library only.

    python status_cli.py --url http://host:8300 --token-file ~/.config/status/token --format waybar

Formats: `waybar` ({"text","tooltip","class"}), `yasb` ({"label","tooltip","overall","color","dot"}) and `text` (label only).
Settings can also come from the environment: STATUS_URL, STATUS_TOKEN, STATUS_TOKEN_FILE, STATUS_LABEL (or --label).
It always exits 0 and prints something, so the bar keeps showing "?" instead of breaking when the aggregator is down.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

LABEL = "Home"  # neutral on purpose: the state covers NOC, SOC and more. Override with --label or STATUS_LABEL.
SYMBOLS = {"green": "✓", "amber": "⚠", "red": "✕"}
# Hex colours for bars that cannot switch a CSS class per state (YASB: use them in an inline span style).
COLORS = {"green": "#4ade80", "amber": "#fbbf24", "red": "#f87171", "unknown": "#9ca3af"}
DOTS = {"green": "🟢", "amber": "🟡", "red": "🔴", "unknown": "⚪"}  # YASB turns <span> into an icon: use an emoji
MAX_BYTES = 2_000_000
MAX_ALERTS_IN_TOOLTIP = 5


def fetch_state(url: str, token: str, timeout: float = 5.0) -> dict:
    if not url.lower().startswith(("http://", "https://")):
        raise ValueError("the URL must start with http:// or https://")
    request = urllib.request.Request(
        url.rstrip("/") + "/api/v1/state", headers={"Authorization": f"Bearer {token}"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 (scheme checked above)
        body = response.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("response too large")
    return json.loads(body)


def _count(state: dict) -> int:
    counts = state.get("alerts", {}).get("counts", {})
    overall = state.get("overall")
    if overall == "red":
        return len(state.get("down", [])) + counts.get("critical", 0)
    if overall == "amber":
        return counts.get("warning", 0)
    return 0


def _tooltip(state: dict) -> str:
    lines = []
    down = [d.get("name", "?") for d in state.get("down", [])]
    if down:
        lines.append("Down: " + ", ".join(down))
    counts = state.get("alerts", {}).get("counts", {})
    if counts.get("critical") or counts.get("warning"):
        lines.append(f"Alerts: {counts.get('critical', 0)} critical, {counts.get('warning', 0)} warning")
    firing = [a for a in state.get("alerts", {}).get("recent", []) if a.get("state") == "firing"]
    lines += [f"- {a.get('title', '?')}" for a in firing[:MAX_ALERTS_IN_TOOLTIP]]
    for name, source in state.get("sources", {}).items():
        if source.get("freshness") != "current":
            lines.append(f"Source {name}: {source.get('freshness')}")
    text = "\n".join(lines) if lines else "All good"
    since = state.get("overall_since")
    if isinstance(since, str):
        try:
            text += "\nSince " + datetime.fromisoformat(since).astimezone().strftime("%H:%M")
        except ValueError:
            pass  # an unreadable timestamp is simply left out
    return text


def render(state: dict, fmt: str, label: str = LABEL) -> dict | str:
    overall = state.get("overall", "red")
    count = _count(state)
    label = f"{label} {SYMBOLS.get(overall, '?')}" + (f" {count}" if count else "")
    tooltip = _tooltip(state)
    if fmt == "text":
        return label
    if fmt == "yasb":
        return {"label": label, "tooltip": tooltip, "overall": overall, "color": COLORS.get(overall, COLORS["unknown"]), "dot": DOTS.get(overall, DOTS["unknown"])}
    return {"text": label, "tooltip": tooltip, "class": overall}


def render_error(reason: str, fmt: str, label: str = LABEL) -> dict | str:
    label = f"{label} ?"
    tooltip = f"Aggregator unreachable: {reason}"
    if fmt == "text":
        return label
    if fmt == "yasb":
        return {"label": label, "tooltip": tooltip, "overall": "unknown", "color": COLORS["unknown"], "dot": DOTS["unknown"]}
    return {"text": label, "tooltip": tooltip, "class": "unknown"}


def _token(args: argparse.Namespace) -> str:
    token_file = args.token_file or os.environ.get("STATUS_TOKEN_FILE")
    if token_file:
        return Path(token_file).expanduser().read_text(encoding="utf-8").strip()
    return os.environ.get("STATUS_TOKEN", "")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Aggregator state for a status bar.")
    parser.add_argument("--url", default=os.environ.get("STATUS_URL", ""))
    parser.add_argument("--token-file", default=None)
    parser.add_argument("--format", choices=("waybar", "yasb", "text"), default="waybar")
    parser.add_argument("--label", default=os.environ.get("STATUS_LABEL", LABEL), help="word shown before the symbol")
    parser.add_argument(
        "--only",
        choices=("green", "amber", "red", "unknown"),
        help="print only when the overall state is this one, otherwise nothing (one bar widget per colour, "
        "each hidden when empty, for bars that cannot colour a symbol by state)",
    )
    args = parser.parse_args(argv)
    try:
        state = fetch_state(args.url, _token(args))
        overall = state.get("overall") if state.get("overall") in SYMBOLS else "unknown"
        output = render(state, args.format, args.label)
    except Exception as exc:  # the bar must always get an answer
        overall = "unknown"
        output = render_error(str(exc) or type(exc).__name__, args.format, args.label)
    if args.only and args.only != overall:
        print("")
        return 0
    print(output if isinstance(output, str) else json.dumps(output, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
