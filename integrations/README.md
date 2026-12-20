# Integrations

Own code, no third-party snippets: `status_cli.py` reads the aggregator and prints one line for a status bar. Python 3.8+ standard library only, so it runs on Windows and Linux.

```
python status_cli.py --url http://aggregator.example:8300 --token-file ~/.config/status/token --format waybar
```

Create the token with `python -m aggregator.tokens_cli add <client>` on the aggregator host and keep the file private. If the aggregator is down the script prints `Home ?` instead of failing. The word is `--label` (or `STATUS_LABEL`); the state covers every source, so the default is neutral.

## YASB (Windows)

```yaml
widgets:
  home_status:
    type: yasb.custom.CustomWidget
    options:
      label: "{data[dot]} {data[label]}"
      tooltip: true
      tooltip_label: "{data[tooltip]}"
      class_name: home-status-widget
      callbacks:
        on_left: "exec cmd /c start http://aggregator.example:8300/"  # open the web panel
        on_middle: do_nothing
        on_right: exec_custom  # refresh now
      exec_options:
        run_cmd: python C:\path\to\integrations\status_cli.py --url http://aggregator.example:8300 --token-file C:\path\to\token --format yasb
        run_interval: 30000
        return_format: json
        encoding: utf-8
```

`{data[dot]}` is a coloured emoji (green, amber, red, white when unreachable). Do not wrap the label in a `<span>`: YASB turns spans into icon labels and would not fill in the placeholders. Then add `home_status` to the bar's widget list.

**Round dot, one widget per colour.** On some setups the colour emoji is clipped by its text cell (the circle looks cut on one side). A reliable alternative is one widget per state, each hidden when empty, with the dot as a plain icon coloured in the stylesheet. `--only green|amber|red|unknown` prints only when the overall state matches:

```yaml
  home_status_green:
    type: yasb.custom.CustomWidget
    options:
      label: "<span>\u25CF</span> {data[label]}"
      class_name: home-status-widget home-status-green
      exec_options:
        run_cmd: python C:\path\to\integrations\status_cli.py --url http://aggregator.example:8300 --token-file C:\path\to\token --format yasb --only green
        return_format: json
        hide_empty: true
        encoding: utf-8
```

Repeat for `amber`, `red` and `unknown` (list all four in the bar) and colour each dot with `.home-status-green .icon { color: #4ade80; }` and so on.

## Waybar (Linux)

```json
"custom/status": {
  "exec": "python3 /path/to/integrations/status_cli.py --url http://aggregator.example:8300 --token-file ~/.config/status/token --format waybar",
  "return-type": "json",
  "interval": 30
}
```

Style the three states with the CSS classes `green`, `amber`, `red` and `unknown` (`#custom-status.red { ... }`).
