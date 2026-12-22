# Transfer image: carries the shared /scripts (and, once the Helm chart is added, /deployments) for delivery.
# It is not a runtime image; the runner itself is built from the root Dockerfile.
FROM alpine:latest

COPY scripts/ /scripts/
