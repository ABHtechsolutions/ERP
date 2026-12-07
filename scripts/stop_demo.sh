#!/bin/sh
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
if [ "$#" -gt 1 ]; then
    printf '%s\n' "Usage: scripts/stop_demo.sh [port]" >&2
    exit 2
fi
port=${1-8000}
case "$port" in
    ''|0*|*[!0-9]*|??????*) printf '%s\n' "Choose a port from 1024 to 65535." >&2; exit 2 ;;
esac
if [ "$port" -lt 1024 ] || [ "$port" -gt 65535 ]; then
    printf '%s\n' "Choose a port from 1024 to 65535." >&2
    exit 2
fi
instance=.demo/api
if [ "$port" != 8000 ]; then instance="$instance-$port"; fi
if [ -f "$instance.pid" ]; then
    read -r pid < "$instance.pid"
    case "$pid" in
        ''|0|*[!0-9]*) printf '%s\n' "Invalid $instance.pid. No process was stopped." >&2; exit 1 ;;
    esac
    if kill -0 "$pid" 2>/dev/null; then
        command_line=$(ps -ww -p "$pid" -o command=)
        case "$command_line" in
            *"app.main:create_app --factory --app-dir $PWD --host 127.0.0.1 --port $port --no-proxy-headers") ;;
            *) printf '%s\n' "The recorded PID does not belong to this demo. No process was stopped." >&2; exit 1 ;;
        esac
        kill "$pid"
        attempt=0
        while kill -0 "$pid" 2>/dev/null; do
            attempt=$((attempt + 1))
            if [ "$attempt" -ge 20 ]; then
                printf '%s\n' "The demo is still shutting down. Try again before restarting." >&2
                exit 1
            fi
            sleep 1
        done
    fi
    rm -f "$instance.pid"
fi
printf '%s\n' "Demo API stopped."
