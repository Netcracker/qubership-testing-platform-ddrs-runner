# syntax=docker/dockerfile:1
#
# Seagull traffic generator, built from the patched codeghar/Seagull sources.
# Why these bases, this fork, and these pins: docs/adr/.

FROM ubuntu:18.04 AS builder

# Upstream commit of https://github.com/codeghar/Seagull (2018-07-31, last commit on master).
ARG SEAGULL_REF=1721fc505192d5c89fbd5dd2f3d907f92a83f8e1

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
        build-essential bison ca-certificates curl flex git ksh libfl-dev libglib2.0-dev \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /build
RUN git clone https://github.com/codeghar/Seagull.git seagull \
 && git -C seagull checkout "${SEAGULL_REF}"

WORKDIR /build/seagull/seagull/trunk/src

# build-ext-lib.conf expects exactly these three versions in external-lib-src.
# SHA-256 values were computed on 2026-10-23; the OpenSSL one matches the .sha256 file published by openssl.org.
RUN mkdir external-lib-src \
 && cd external-lib-src \
 && curl -fsSLO http://www.sctp.de/download/sctplib-1.0.15.tar.gz \
 && curl -fsSLO http://www.sctp.de/download/socketapi-2.2.8.tar.gz \
 && curl -fsSLO https://www.openssl.org/source/old/1.0.2/openssl-1.0.2e.tar.gz \
 && printf '%s\n' \
        'eb653422dc3cd458b7f2b1fefdce5ede1935a2506a7e5179210335d02920450a  sctplib-1.0.15.tar.gz' \
        '22c62e7eb01fc4631a489860cb0f16f9830857c369ade8f4ccfafb597424eda6  socketapi-2.2.8.tar.gz' \
        'e23ccafdb75cfcde782da0151731aa2185195ac745eea3846133f2e05c0e0bff  openssl-1.0.2e.tar.gz' \
    | sha256sum -c -

# build.ksh exits with status 0 even when compiling or linking fails, so check for the binary explicitly.
RUN ksh build-ext-lib.ksh \
 && ksh build.ksh -target all \
 && test -x bin/seagull


# The runtime stage uses a newer, supported base than the builder: the binaries built on 18.04 run on 24.04
# (see docs/adr/0004-ubuntu-24-04-runtime-image.md).
FROM ubuntu:24.04

# ubuntu:24.04 ships a user named "ubuntu" with UID 1000; remove it so that "seagull" can take that UID.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ksh socat \
 && rm -rf /var/lib/apt/lists/* \
 && userdel --remove ubuntu \
 && useradd --create-home --uid 1000 seagull

COPY --from=builder /build/seagull/seagull/trunk/src/bin/ /usr/local/bin/
COPY --from=builder /build/seagull/seagull/trunk/src/exe-env/ /opt/seagull/

# Starts the SCTP bridges when SEAGULL_SCTP_BRIDGE_IN or SEAGULL_SCTP_BRIDGE_OUT is set, and does nothing otherwise
# (see docs/adr/0005-optional-sctp-bridge-with-socat.md).
COPY --chmod=0755 docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh

# One logs directory per protocol environment, plus a place for scenarios that are not part of the image.
RUN for env in diameter h248 http msrp octcap radius sip synchro xcap; do \
        mkdir -p "/opt/seagull/${env}-env/logs"; \
    done \
 && mkdir -p /opt/seagull/diameter-env/custom \
 && chown -R seagull:seagull /opt/seagull

USER seagull
WORKDIR /opt/seagull/diameter-env/run
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["ksh"]
