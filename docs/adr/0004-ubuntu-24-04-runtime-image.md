# Use Ubuntu 24.04 for the runtime image

## Status

Proposed

#### Date

#### Owner

kagw95

#### Participants and approvers

kagw95

#### Related ADRs

Refines [0002](0002-ubuntu-18-04-base-image.md): the builder stays on Ubuntu 18.04, the runtime stage moves.
[0001](0001-run-seagull-from-patched-fork-in-docker.md)

## Context

[ADR 0002](0002-ubuntu-18-04-base-image.md) chose Ubuntu 18.04 for both stages of the image, because it is the newest
platform on which the codeghar/Seagull fork is known to build. That also made the delivered image an Ubuntu 18.04
image, which no longer receives standard security updates. A customer security scan of the image lists the findings of
its base operating system, whatever Seagull itself does.

The build is multi-stage. The runtime stage holds the compiled Seagull binaries and one package, `ksh`. The compiled
binaries need no shared library that Ubuntu 18.04 provides and 24.04 does not: `ldd` on `seagull` reports no missing
library on 24.04.

Options:

| Option | Notes |
| --- | --- |
| A. Keep 18.04 for both stages | The setup ADR 0002 describes. The delivered image has an unsupported base |
| B. Build and run on 24.04 | Needs the Seagull sources to compile with the 24.04 toolchain. Not tried |
| C. Build on 18.04, run on 24.04 | Keeps the tested build and moves only the runtime base |
| D. A minimal runtime base, such as a distroless image | The scripts need `ksh` and a shell. Not tried |

## Decision

We will keep Ubuntu 18.04 for the builder stage and use `ubuntu:24.04` for the runtime stage of the Dockerfile.

### Justification

- Option C leaves the build as tested and changes what the customer receives. The delivered image then has a base that
  gets security updates (Ubuntu 24.04 LTS).
- We ran the binaries built on 18.04 on 24.04 and passed `smoke-test.sh`: 5 successful Credit-Control calls and 0
  failed calls, using the runtime image from the Dockerfile.
- Option B would make us find and fix compiler incompatibilities in 2013-era sources, and gives nothing the runtime
  move does not: the compiler never reaches the delivered image.
- Option D is a bigger change than the problem needs. The image already contains little besides `ksh` and Seagull.

## Consequences

- The build still depends on Ubuntu 18.04 package archives (see ADR 0002). If they disappear, the builder has to move
  and the Seagull sources have to be proven on that release.
- The Seagull binaries were linked against the glibc of Ubuntu 18.04. A newer base only has to stay compatible with
  older glibc, which holds for Ubuntu; we checked it by the smoke test, not by a guarantee in Seagull's documentation.
- `ubuntu:24.04` provides a user called `ubuntu` with UID 1000. The Dockerfile removes it so that the `seagull` user
  can take UID 1000.
- Neither base tag is pinned to a digest. A rebuild picks up whatever the tags point to at that time.
- The delivered image carries no OpenSSL, so the OpenSSL findings a scan would report for the old base do not apply.
  Seagull's TLS and SCTP transports are not available in it (see ADR 0003).
