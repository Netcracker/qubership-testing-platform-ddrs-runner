# Seagull image built from seagull/Dockerfile of this repository by the "Build and Publish Seagull Docker Image" workflow.
# Pinned by digest so a rebuild cannot silently pick up a different Seagull build; this extends
# ADR-0003's pin-and-verify decision from the Seagull sources to the runner's base image.
# Update the digest together with the tag after publishing a new one.
# main-20261218091804 = sha256:81386dcb6eb1c9f6f2cfae2048212a35d87ad56c5bcc2f55956e9887d499bbd4
ARG SEAGULL_BASE_IMAGE=ghcr.io/netcracker/seagull@sha256:81386dcb6eb1c9f6f2cfae2048212a35d87ad56c5bcc2f55956e9887d499bbd4
ARG PYTHON_BASE_IMAGE=python:3.12-slim-bookworm
ARG PYTHON_PACKAGE_INDEX=https://pypi.org/simple

# Build s5cmd (used by the shared upload scripts).
FROM golang:1.26.6-bookworm AS s5cmd
RUN git clone --depth 1 --branch v2.3.0 https://github.com/peak/s5cmd.git /src
WORKDIR /src
RUN CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -ldflags="-s -w" -o /s5cmd .

FROM ${SEAGULL_BASE_IMAGE} AS seagull

# The public image runs as "seagull"; become root to stage the files. C++ runtime libraries come from the Python base image.
USER root
RUN mkdir -p /seagull-runtime/bin /seagull-runtime/lib \
    && cp /usr/local/bin/seagull /usr/local/bin/libtrans_ip.so \
          /usr/local/bin/lib_generalmethods.so /seagull-runtime/bin/

FROM ${PYTHON_BASE_IMAGE}
ARG PYTHON_PACKAGE_INDEX

USER root
WORKDIR /opt/ddrs-runner

# Tools required by the shared /scripts workflow.
RUN apt-get update && apt-get install -y --no-install-recommends bash git jq unzip file inotify-tools ca-certificates libstdc++6 tzdata \
    && rm -rf /var/lib/apt/lists/*

# Remove PAM (CVE-2025-6020, CVE-2024-22365 in libpam 1.5.2-6+deb12u2; fixed in +deb12u3).
# The runner starts as a fixed non-root UID and never uses su/login/passwd, and neither Python, Seagull,
# git nor jq link against libpam. login is Essential, hence --force-remove-essential. su and runuser come
# from util-linux and link libpam, so they are removed as well instead of being left broken.
RUN dpkg --purge --force-depends --force-remove-essential \
      libpam-runtime libpam-modules libpam-modules-bin libpam0g passwd login \
    && rm -rf /etc/pam.d /etc/security /bin/su /usr/bin/su /sbin/runuser /usr/sbin/runuser \
    && ! dpkg -l | grep -qE '^.. +(libpam|login|passwd)' \
    && dpkg --audit

COPY --from=s5cmd /s5cmd /usr/local/bin/s5cmd
COPY --from=seagull /seagull-runtime /opt/seagull
COPY requirements.txt /opt/ddrs-runner/requirements.txt
# Upgrade the base image pip (25.0.1 carries CVE-2026-133949, fixed in 26.2.2) and remove the old
# bundled wheel from ensurepip, otherwise the scanner keeps reporting pip 25.0.1 from disk.
RUN python -m pip install --no-cache-dir --only-binary=:all: --index-url "${PYTHON_PACKAGE_INDEX}" --upgrade "pip>=26.2.2" \
    && find /usr/local/lib -path '*ensurepip/_bundled/pip-*.whl' -delete
RUN python -m pip install --no-cache-dir --only-binary=:all: --index-url "${PYTHON_PACKAGE_INDEX}" \
      -r /opt/ddrs-runner/requirements.txt \
  && python -m pip uninstall -y pip setuptools wheel \
  && rm -f /usr/local/bin/pip /usr/local/bin/pip3 /usr/local/bin/pip3.* \
  && rm -rf /usr/local/lib/python3.12/site-packages/pip /usr/local/lib/python3.12/site-packages/pip-*.dist-info \
  && find /usr/local/lib -path '*ensurepip/_bundled/*.whl' -delete
COPY seagull.sh /usr/local/bin/seagull
COPY seagull_launch.py /opt/ddrs-runner/seagull_launch.py
COPY ddrs-tools/ /opt/ddrs-runner/ddrs-tools/
COPY entrypoint.sh ddrs-test-runner.sh /opt/ddrs-runner/
COPY scripts/ /scripts/
COPY scripts/runtimes/python-setup.sh /scripts/runtime-setup.sh
RUN chmod -R 755 /scripts \
    && chmod 0555 /opt/ddrs-runner/entrypoint.sh /scripts/runtime-setup.sh /usr/local/bin/seagull \
    && LD_LIBRARY_PATH=/opt/seagull/lib:/opt/seagull/bin \
       ldd /opt/seagull/bin/seagull /opt/seagull/bin/libtrans_ip.so > /tmp/seagull-libraries \
    && ! grep -q 'not found' /tmp/seagull-libraries \
    && mkdir -p /results \
    && chown 1007:1007 /results

ENV ALLURE_RESULTS_DIR=/results/allure-results \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1


USER 1007:1007
ENTRYPOINT ["/opt/ddrs-runner/entrypoint.sh"]
