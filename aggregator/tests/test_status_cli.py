import importlib.util
import io
import json
from contextlib import redirect_stdout
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[2] / "integrations" / "status_cli.py"
spec = importlib.util.spec_from_file_location("status_cli", MODULE)
status_cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(status_cli)


def state(overall="green", down=(), critical=0, warning=0, recent=(), sources=None):
    return {
        "schema_version": 1,
        "overall": overall,
        "sources": sources or {"pingpoint": {"freshness": "current"}, "ntfy": {"freshness": "current"}},
        "down": [{"name": n, "source": "pingpoint"} for n in down],
        "alerts": {"counts": {"critical": critical, "warning": warning, "info": 0}, "recent": list(recent)},
    }


def alert(title, state_="firing", severity="warning"):
    return {"id": title, "title": title, "state": state_, "severity": severity, "source": "ntfy"}


def test_green_label_and_class():
    out = status_cli.render(state(), "waybar")
    assert out["text"] == "Home ✓" and out["class"] == "green"
    assert "all good" in out["tooltip"].lower()


def test_red_counts_down_and_critical():
    out = status_cli.render(state("red", down=["host-a"], critical=1), "waybar")
    assert out["text"] == "Home ✕ 2" and out["class"] == "red"


def test_amber_counts_warnings_and_omits_zero():
    assert status_cli.render(state("amber", warning=3), "waybar")["text"] == "Home ⚠ 3"
    stale = state("amber", sources={"pingpoint": {"freshness": "stale"}, "ntfy": {"freshness": "current"}})
    assert status_cli.render(stale, "waybar")["text"] == "Home ⚠"


def test_tooltip_lists_down_and_only_firing_alerts_capped_at_five():
    recent = [alert(f"firing {i}") for i in range(7)] + [alert("old one", state_="resolved")]
    tip = status_cli.render(state("red", down=["host-a", "host-b"], recent=recent), "waybar")["tooltip"]
    assert "host-a" in tip and "host-b" in tip
    assert "firing 0" in tip and "firing 4" in tip and "firing 5" not in tip
    assert "old one" not in tip


def test_tooltip_mentions_sources_that_are_not_current():
    stale = state("amber", sources={"pingpoint": {"freshness": "unavailable"}, "ntfy": {"freshness": "current"}})
    tip = status_cli.render(stale, "waybar")["tooltip"]
    assert "pingpoint" in tip and "unavailable" in tip


def test_label_is_configurable_and_defaults_to_a_neutral_word():
    assert status_cli.render(state("red", down=["a"]), "text", label="Casa") == "Casa ✕ 1"
    assert status_cli.render_error("x", "text", label="Casa") == "Casa ?"


def test_main_takes_the_label_from_the_option(monkeypatch):
    monkeypatch.setattr(status_cli, "fetch_state", lambda url, token, timeout=5.0: state())
    buf = io.StringIO()
    monkeypatch.setattr("sys.stdout", buf)
    status_cli.main(["--url", "http://x", "--format", "text", "--label", "Casa"])
    assert buf.getvalue().strip() == "Casa ✓"


def test_yasb_format_carries_a_coloured_dot_per_state():
    """YASB treats <span> in a label as an icon, so the colour travels as a coloured emoji."""
    dots = {status_cli.render(state(overall=o), "yasb")["dot"] for o in ("green", "amber", "red")}
    assert dots == {"🟢", "🟡", "🔴"}
    assert status_cli.render_error("x", "yasb")["dot"] == "⚪"


def test_yasb_format_carries_a_colour_per_state():
    colours = {status_cli.render(state(overall=o), "yasb")["color"] for o in ("green", "amber", "red")}
    assert len(colours) == 3 and all(c.startswith("#") and len(c) == 7 for c in colours)
    assert status_cli.render_error("x", "yasb")["color"].startswith("#")


def test_yasb_format_has_label_tooltip_and_overall():
    out = status_cli.render(state(), "yasb")
    assert set(out) == {"label", "tooltip", "overall", "color", "dot"} and out["overall"] == "green"


def test_error_render_says_unknown_and_unreachable():
    out = status_cli.render_error("timed out", "waybar")
    assert out["text"] == "Home ?" and out["class"] == "unknown"
    assert "unreachable" in out["tooltip"] and "timed out" in out["tooltip"]


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://host", "host:8000", ""])
def test_fetch_state_rejects_non_http_urls(url):
    with pytest.raises(ValueError):
        status_cli.fetch_state(url, "token")


def test_main_prints_json_and_never_prints_the_token(monkeypatch, tmp_path):
    token_file = tmp_path / "token"
    token_file.write_text("super-secret-token\n", encoding="utf-8")
    seen = {}

    def fake_fetch(url, token, timeout=5.0):
        seen["url"], seen["token"] = url, token
        return state()

    monkeypatch.setattr(status_cli, "fetch_state", fake_fetch)
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = status_cli.main(["--url", "http://x.test", "--token-file", str(token_file), "--format", "waybar"])
    assert code == 0
    assert json.loads(buf.getvalue())["class"] == "green"
    assert seen == {"url": "http://x.test", "token": "super-secret-token"}
    assert "super-secret-token" not in buf.getvalue()


def test_main_reports_unknown_when_the_fetch_fails(monkeypatch):
    def boom(url, token, timeout=5.0):
        raise OSError("connection refused")

    monkeypatch.setattr(status_cli, "fetch_state", boom)
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = status_cli.main(["--url", "http://x.test", "--format", "waybar"])
    assert code == 0  # the bar must keep showing something
    assert json.loads(buf.getvalue())["class"] == "unknown"


def test_tooltip_says_since_when_the_state_has_been_like_this():
    s = state("red", down=["host-a"])
    s["overall_since"] = "2026-12-20T12:05:00+00:00"
    expected = "Since " + __import__("datetime").datetime.fromisoformat(s["overall_since"]).astimezone().strftime("%H:%M")
    assert status_cli.render(s, "waybar")["tooltip"].splitlines()[-1] == expected


def test_tooltip_ignores_a_missing_or_malformed_since():
    for bad in (None, "yesterday", 5):
        s = state("green")
        s["overall_since"] = bad
        assert status_cli.render(s, "waybar")["tooltip"] == "All good"
    assert status_cli.render(state("green"), "waybar")["tooltip"] == "All good"


def _run(monkeypatch, fetched, *extra):
    def fake(url, token, timeout=5.0):
        if isinstance(fetched, Exception):
            raise fetched
        return fetched

    monkeypatch.setattr(status_cli, "fetch_state", fake)
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = status_cli.main(["--url", "http://x.test", "--format", "yasb", *extra])
    assert code == 0
    return buf.getvalue().strip()


@pytest.mark.parametrize("current", ["green", "amber", "red"])
def test_only_prints_for_the_matching_state_and_nothing_otherwise(monkeypatch, current):
    for wanted in ("green", "amber", "red", "unknown"):
        out = _run(monkeypatch, state(current), "--only", wanted)
        assert (out != "") == (wanted == current)


def test_only_unknown_matches_when_the_aggregator_cannot_be_reached(monkeypatch):
    assert json.loads(_run(monkeypatch, OSError("down"), "--only", "unknown"))["overall"] == "unknown"
    assert _run(monkeypatch, OSError("down"), "--only", "green") == ""
