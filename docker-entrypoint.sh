#!/bin/sh
# Starts the optional TCP-to-SCTP bridges, then runs the command of the container.
# Both variables are unset by default, and then no bridge starts. See docs/adr/0005-optional-sctp-bridge-with-socat.md.
#
#   SEAGULL_SCTP_BRIDGE_OUT  Space-separated <tcp-port>=<host>:<sctp-port> entries. Seagull, as a client, connects to
#                            127.0.0.1:<tcp-port>; the bridge forwards the connection over SCTP to <host>:<sctp-port>.
#   SEAGULL_SCTP_BRIDGE_IN   Space-separated <sctp-port>=<tcp-port> entries. The bridge listens for SCTP on <sctp-port>
#                            and forwards to 127.0.0.1:<tcp-port>, where Seagull, as a server, listens.
set -eu

start_bridge() {
    socat "$1" "$2" &
    pid=$!
    # socat exits at once if it cannot open the address, for example when the host kernel has no SCTP.
    sleep 0.2
    if ! kill -0 "${pid}" 2>/dev/null; then
        echo "docker-entrypoint: socat $1 $2 did not start" >&2
        exit 1
    fi
}

for entry in ${SEAGULL_SCTP_BRIDGE_OUT:-}; do
    start_bridge "TCP-LISTEN:${entry%%=*},reuseaddr,fork" "SCTP:${entry#*=}"
done

for entry in ${SEAGULL_SCTP_BRIDGE_IN:-}; do
    start_bridge "SCTP-LISTEN:${entry%%=*},reuseaddr,fork" "TCP:127.0.0.1:${entry#*=}"
done

exec "$@"
