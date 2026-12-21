#!/bin/sh
# Checks the optional SCTP bridges inside one container, with Seagull on both ends:
#   Seagull client -> TCP 3870 -> socat -> SCTP 3869 -> socat -> TCP 3868 -> Seagull server
# The bridge is off by default, so the script first checks that a container without the variables runs no socat.
# Needs a Docker host whose kernel has SCTP (the sctp module). Exits non-zero unless all 5 calls succeed.
set -eu

IMAGE="${1:-seagull:local}"

if docker run --rm "$IMAGE" sh -c 'pgrep -x socat' >/dev/null 2>&1; then
    echo "socat runs although no bridge is configured" >&2
    exit 1
fi
echo "default: no socat process"

docker run --rm --tty \
    --env SEAGULL_SCTP_BRIDGE_IN="3869=3868" \
    --env SEAGULL_SCTP_BRIDGE_OUT="3870=127.0.0.1:3869" \
    "$IMAGE" sh -c '
    export LD_LIBRARY_PATH=/usr/local/bin
    sed -e "s#</configuration>#<define entity=\"traffic-param\" name=\"number-calls\" value=\"5\"></define></configuration>#" \
        -e "s#dest=127.0.0.1:3868#dest=127.0.0.1:3870#" \
        ../config/conf.client.xml > ../custom/conf.client.bridge.xml
    grep -q "127.0.0.1:3870" ../custom/conf.client.bridge.xml

    seagull -conf ../config/conf.server.xml -dico ../config/base_cc.xml \
        -scen ../scenario/ccr-cca.server.xml -log ../logs/bridge.server.log -llevel ET -bg >/dev/null 2>&1
    sleep 2
    seagull -conf ../custom/conf.client.bridge.xml -dico ../config/base_cc.xml \
        -scen ../scenario/ccr-cca.client.xml -log ../logs/bridge.client.log -llevel ET -bg >/dev/null 2>&1

    for i in $(seq 1 30); do
        grep -q "STOP  log" ../logs/bridge.*.client.log 2>/dev/null && break
        sleep 1
    done

    stat=$(ls ../logs/client-stat.*.csv | tail -n 1)
    awk -F";" "
        NR == 1 { for (i = 1; i <= NF; i++) col[\$i] = i; next }
        { ok = \$col[\"TrafficSuccessfulCall(C)\"]; failed = \$col[\"FailedCall(C)\"] }
        END {
            print \"through the bridge, successful calls: \" ok \", failed calls: \" failed
            exit !(ok == 5 && failed == 0)
        }" "$stat"
'
