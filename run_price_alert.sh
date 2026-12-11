#!/usr/bin/env bash
# Run the price check. Any arguments are passed to price_alert.py, e.g.:
#   ./run_price_alert.sh
#   ./run_price_alert.sh --dry-run
#   ./run_price_alert.sh "https://www.amazon.it/dp/XXXXXXXXXX" 49.99
#
# --at-login (used by the autostart entry) waits for the network first and
# appends the output to logs/price_alert.log instead of printing it.
set -euo pipefail

cd "$(dirname "$(readlink -f "$0")")"

if [[ "${1:-}" == "--at-login" ]]; then
    shift
    mkdir -p logs
    exec >>logs/price_alert.log 2>&1
    nm-online -q -t 120 || echo "$(date '+%F %T') network not up after 120s, trying anyway"
fi

exec /home/flavio/MyPyEnv/bin/python price_alert.py "$@"
