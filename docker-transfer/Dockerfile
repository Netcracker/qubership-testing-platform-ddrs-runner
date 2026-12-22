# Transfer image: carries the shared /scripts (and, once the Helm chart is added, /deployments) for delivery.
# It is not a runtime image; the runner itself is built from the root Dockerfile.
# Pinned by digest so a rebuild cannot silently pick up a different base; the digest is what
# alpine:3.25, alpine:3 and alpine:latest point at today. Update it together with a base bump.
FROM alpine@sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e

COPY scripts/ /scripts/
