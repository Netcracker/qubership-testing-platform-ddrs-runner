#!/bin/sh
# Starts the container as a Seagull server (ccr-cca.server.xml, base_cc.xml) that an external client can reach.
# Port 3868 is published on the Docker host. The server stops after 15 minutes; stop it earlier with
# `docker rm -f seagull-interop-server`.
set -eu

docker rm -f seagull-interop-server >/dev/null 2>&1 || true
docker run -d --name seagull-interop-server -p 3868:3868 seagull:local sh -c '
    export LD_LIBRARY_PATH=/usr/local/bin
    # The bundled server configuration listens on 127.0.0.1, which a published port cannot reach.
    sed "s#source=127.0.0.1:3868#source=0.0.0.0:3868#" ../config/conf.server.xml > ../custom/conf.server.any.xml
    seagull -conf ../custom/conf.server.any.xml -dico ../config/base_cc.xml -scen ../scenario/ccr-cca.server.xml \
        -log ../logs/interop.server.log -llevel ET -bg
    sleep 900
'
sleep 3
docker ps --filter name=seagull-interop-server --format '{{.Names}} {{.Ports}}'
