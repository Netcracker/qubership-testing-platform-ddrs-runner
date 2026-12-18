# Provide Diameter over SCTP through an optional socat bridge

## Status

Proposed

#### Date

#### Owner

kagw95

#### Participants and approvers

kagw95

#### Related ADRs

Extends [0003](0003-pin-sources-and-verify-downloads.md), which leaves the SCTP transport of Seagull unusable in the
image.
[0001](0001-run-seagull-from-patched-fork-in-docker.md)

## Context

Diameter is often carried over SCTP, and some OCS peers accept nothing else. Seagull has an SCTP transport, but it
implements SCTP in user space (sctplib and socketapi over raw sockets). On start it checks whether the kernel offers
SCTP, and if it does, it exits with `ERROR: Kernel SCTP seems to be available! You cannout use sctplib and kernel SCTP
simultaneously!`. A container uses the kernel of its Docker host, so on a host with the `sctp` module Seagull's own
transport cannot run. The transport libraries are also not part of the image (see
[ADR 0003](0003-pin-sources-and-verify-downloads.md)).

Kernel SCTP is available to any process in the container. A bridge process can accept TCP from Seagull and speak SCTP
to the peer, and the other way round. We ran `socat` this way on the loopback of one container, with a Seagull client
and a Seagull server at the two ends: 5 successful Credit-Control calls and 0 failed calls, and the kernel listed the
SCTP association during the run.

Options:

| Option | Notes |
| --- | --- |
| A. Do nothing | The image speaks only Diameter over TCP. Nothing to maintain |
| B. Make Seagull's own SCTP transport work | Needs a host without kernel SCTP, the transport libraries copied into the image, and root. Not usable on common Docker hosts |
| C. Install `socat` and start bridges only when asked | Seagull stays unchanged. The bridge needs kernel SCTP on the host |
| D. Install `socat` and always start bridges | Changes what every container does, including the ones that need no SCTP |
| E. Put the bridge in a separate image or sidecar container | Keeps this image as it is. Needs a second image and a shared network |

## Decision

We will install `socat` in the runtime image and start TCP-to-SCTP bridges only when the user sets one of two
environment variables. With neither variable set, which is the default, the container starts no bridge and behaves as
before.

- `SEAGULL_SCTP_BRIDGE_OUT` holds space-separated `<tcp-port>=<host>:<sctp-port>` entries. Seagull, as a client,
  connects to `127.0.0.1:<tcp-port>`, and the bridge forwards the connection over SCTP to `<host>:<sctp-port>`.
- `SEAGULL_SCTP_BRIDGE_IN` holds space-separated `<sctp-port>=<tcp-port>` entries. The bridge listens for SCTP on
  `<sctp-port>` and forwards to `127.0.0.1:<tcp-port>`, where Seagull, as a server, listens.

An entrypoint script, `docker-entrypoint.sh`, starts the bridges and then runs the command of the container. It stops
the container with an error if a bridge does not start.

### Justification

- Options C and D put the bridge next to Seagull in the same network namespace, so `127.0.0.1` means the same address
  for both. Option E needs a second image and shared networking for a small tool.
- Option C over D: most uses need no SCTP, and a default bridge would open ports that the user did not ask for.
- Option B depends on the host and on root, so it fails where a bridge works.
- The bridge needs no change to Seagull and no rebuild of the old sources.
- `socat` adds well under 1 MB to the image: 87 MB before, 87.7 MB after.

## Consequences

- The Docker host kernel must provide SCTP (the `sctp` module). Without it `socat` exits at once, the entrypoint
  reports it, and the container stops. A container started without the variables is not affected.
- `SEAGULL_SCTP_BRIDGE_IN` makes the container listen for SCTP on all its addresses. To reach it from outside, publish
  the port with `-p <port>:<port>/sctp`.
- A bridge opens one SCTP association per TCP connection. It does not do SCTP multi-homing or multi-streaming, and the
  peer sees `socat` and not Seagull as the SCTP endpoint. We ran it only on the loopback of one container, not against
  an OCS over a real network.
- The entrypoint runs `socat` in the background and then replaces itself with the command of the container, so no
  process supervises the bridges. We did not check whether finished connections leave defunct processes in a
  long-running container; `docker run --init` is the usual remedy.
- `sctp-bridge-test.sh` checks both the default and the bridge. It is not part of the CI workflow, because a GitHub
  runner may lack SCTP in its kernel. We did not check that.
- The image has one more package, `socat`, to keep current. A rebuild picks up the version that Ubuntu 24.04 provides.
- TLS stays unsupported (see [ADR 0003](0003-pin-sources-and-verify-downloads.md)); this decision covers SCTP only.
