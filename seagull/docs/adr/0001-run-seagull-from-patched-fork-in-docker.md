# Run Seagull from a patched fork in Docker

## Status

Proposed

#### Date

#### Owner

kagw95

#### Participants and approvers

kagw95

#### Related ADRs

[0002](0002-ubuntu-18-04-base-image.md), [0003](0003-pin-sources-and-verify-downloads.md)

## Context

We need a traffic generator that speaks Diameter, to send Credit-Control requests to an online charging system (OCS)
and to stand in for an OCS. [Seagull](https://gull.sourceforge.net/) fits: it supports Diameter (RFC 3588) over TCP and
SCTP, scenarios are XML files, and it reports rates and response times.

Seagull has not been developed since 2013. The original sources do not build on current Linux distributions. The
Windows installer suits one developer's machine but not shared or automated test runs, which need a Unix build.

Options we found:

| Option | What it is | Findings |
| --- | --- | --- |
| A. Original release | [SourceForge releases](https://osdn.net/projects/sfnet_gull/releases/) | Linux binaries are built for RHEL 3 and 4 |
| B. [codeghar/Seagull](https://github.com/codeghar/Seagull) | GitHub fork with build patches | Tested on CentOS 7, openSUSE 13.2, Ubuntu 14.04, 16.04, 18.04. Has Dockerfiles. Last commit 2018-07-31 |
| C. [mnowa/Seagull](https://github.com/mnowa/Seagull) | Older GitHub fork with build patches | Tested up to Ubuntu 15.10 and CentOS 7.1. No Dockerfile in the visible file list |
| D. Docker Hub images | [atesgoral/seagull](https://hub.docker.com/r/atesgoral/seagull), [platinumthinker/docker-seagull](https://hub.docker.com/r/platinumthinker/docker-seagull), [waitingkuo/seagull](https://hub.docker.com/r/waitingkuo/seagull) | Built from option B or of unknown origin. Last updated about 8 to 10 years ago. The pages do not show a Dockerfile |
| E. Other tools | Rhino/OpenCloud scenario simulator, GL MAPS, EXFO | The commercial products cost money. We did not verify the license of the Rhino simulator |
| F. Own client | A Diameter client on jDiameter or freeDiameter | We did not evaluate it |

Assumption: the load is moderate and the tests are functional or light load tests, so a custom traffic generator is not
worth building.

## Decision

We will build Seagull ourselves in a Docker image from option B, the codeghar/Seagull fork, and keep the Dockerfile in
this repository.

### Justification

- Option B is the only source that is both patched for current toolchains and shipped with Dockerfiles. It supersedes
  option C, which targets older distributions.
- Building the image ourselves lets us read every step and pin every input (see ADR 0003). The Docker Hub images in
  option D come without a visible Dockerfile and have not been updated for years.
- A container gives the same Unix environment on Windows, Linux, and in CI. It avoids the RHEL-only binaries of
  option A and the Windows installer.
- Seagull ships with the Credit-Control and Ro dictionaries and with CCR/CCA scenarios, so the image is usable for OCS
  testing without writing a dictionary. `smoke-test.sh` shows 5 successful CCR/CCA exchanges.
- Options E and F stay open. Rejecting them now costs nothing if Seagull proves too limiting.

## Consequences

- Nobody maintains Seagull. A bug that blocks us, for example in SCTP handling, is ours to fix in a copy of the sources.
- The TLS and SCTP transports do not load in the image as built (see ADR 0003), so Seagull talks Diameter over plain
  TCP only. A customer network that requires Diameter over TLS needs a further decision.
- Seagull is licensed under GPLv2. Internal use needs no action; a distributed image must offer the sources.
- Seagull's interactive screen needs a terminal. Automated runs use the `-bg` mode, as `smoke-test.sh` does.
- We have to write the scenarios for our OCS. The bundled ones send only the initial CCR.
