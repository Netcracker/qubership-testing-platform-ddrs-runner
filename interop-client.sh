#!/bin/sh
# Usage: sh interop-client.sh <server-host:port>
# Runs the container as a Seagull client that sends 5 CCR requests to a Seagull server started elsewhere with
# ccr-cca.server.xml and base_cc.xml. Exits non-zero unless all 5 calls succeed.
set -eu

DEST="$1"

docker run --rm --tty seagull:local sh -c '
    export LD_LIBRARY_PATH=/usr/local/bin
    sed -e "s#</configuration>#<define entity=\"traffic-param\" name=\"number-calls\" value=\"5\"></define></configuration>#" \
        -e "s#dest=127.0.0.1:3868#dest='"$DEST"'#" ../config/conf.client.xml > ../custom/conf.client.interop.xml
    grep -n "dest=" ../custom/conf.client.interop.xml
    seagull -conf ../custom/conf.client.interop.xml -dico ../config/base_cc.xml -scen ../scenario/ccr-cca.client.xml \
        -log ../logs/interop.client.log -llevel ET -bg >/dev/null 2>&1
    for i in $(seq 1 30); do grep -q "STOP  log" ../logs/interop.*.client.log 2>/dev/null && break; sleep 1; done
    stat=$(ls ../logs/client-stat.*.csv | tail -n 1)
    awk -F";" "
        NR == 1 { for (i = 1; i <= NF; i++) col[\$i] = i; next }
        { ok = \$col[\"TrafficSuccessfulCall(C)\"]; failed = \$col[\"FailedCall(C)\"] }
        END { print \"successful calls: \" ok \", failed calls: \" failed; exit !(ok == 5 && failed == 0) }" "$stat"
'
