#!/bin/sh
# Install or upgrade Faro as a systemd service from a checkout of this repository.
#   sh deploy/install-systemd.sh            (run as root, from the repository root)
# It creates the `faro` user, a virtualenv in /opt/faro/venv and /etc/faro/faro.env (empty, mode 600) if missing,
# and installs the unit. It does NOT start the service: fill /etc/faro/faro.env and create a client token first.
set -eu

[ "$(id -u)" -eq 0 ] || { echo "run as root" >&2; exit 1; }
here=$(cd "$(dirname "$0")/.." && pwd)
[ -f "$here/aggregator/pyproject.toml" ] || { echo "run it from a checkout of the repository" >&2; exit 1; }

id faro >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin faro
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 13) else 1)' || { echo "Python 3.13 or newer is required" >&2; exit 1; }

python3 -m venv /opt/faro/venv
/opt/faro/venv/bin/pip install --quiet --upgrade pip
/opt/faro/venv/bin/pip install --quiet --upgrade "$here/aggregator"

install -d -m 750 -o root -g faro /etc/faro
[ -f /etc/faro/faro.env ] || install -m 640 -o root -g faro /dev/null /etc/faro/faro.env
install -d -m 700 -o faro -g faro /var/lib/faro
install -m 644 "$here/deploy/faro.service" /etc/systemd/system/faro.service
systemctl daemon-reload
echo "Installed. Fill /etc/faro/faro.env, create a token, then: systemctl enable --now faro"
echo "Create a token:  runuser -u faro -- env FARO_TOKENS_FILE=/var/lib/faro/tokens.json /opt/faro/venv/bin/python -m aggregator.tokens_cli add NAME"
