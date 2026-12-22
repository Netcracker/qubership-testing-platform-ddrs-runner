#!/bin/sh
# Runs the bundled Credit-Control scenarios end to end inside one container: a Seagull server that plays the
# OCS, and a Seagull client that sends 5 CCR requests to it. Exits non-zero unless all 5 calls succeed.
set -eu

IMAGE="${1:-seagull:local}"

docker run --rm --tty "$IMAGE" sh -c '
    export LD_LIBRARY_PATH=/usr/local/bin
    # The bundled client config leaves number-calls commented out, so the client would run forever.
    sed "s#</configuration>#<define entity=\"traffic-param\" name=\"number-calls\" value=\"5\"></define></configuration>#" \
        ../config/conf.client.xml > ../custom/conf.client.5calls.xml

    # -bg detaches the process, which is what a run without a terminal needs: the interactive screen
    # exits immediately when it has no keyboard to read. The client log gets a "STOP  log" line when it ends.
    seagull -conf ../config/conf.server.xml -dico ../config/base_cc.xml \
        -scen ../scenario/ccr-cca.server.xml -log ../logs/smoke.server.log -llevel ET -bg >/dev/null 2>&1
    sleep 2
    seagull -conf ../custom/conf.client.5calls.xml -dico ../config/base_cc.xml \
        -scen ../scenario/ccr-cca.client.xml -log ../logs/smoke.client.log -llevel ET -bg >/dev/null 2>&1

    for i in $(seq 1 30); do
        grep -q "STOP  log" ../logs/smoke.*.client.log 2>/dev/null && break
        sleep 1
    done

    stat=$(ls ../logs/client-stat.*.csv | tail -n 1)
    awk -F";" "
        NR == 1 { for (i = 1; i <= NF; i++) col[\$i] = i; next }
        { ok = \$col[\"TrafficSuccessfulCall(C)\"]; failed = \$col[\"FailedCall(C)\"] }
        END {
            print \"successful calls: \" ok \", failed calls: \" failed
            exit !(ok == 5 && failed == 0)
        }" "$stat"
'
