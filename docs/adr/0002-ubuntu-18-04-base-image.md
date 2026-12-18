# Use Ubuntu 18.04 as the base image

## Status

Proposed

#### Date

#### Owner

kagw95

#### Participants and approvers

kagw95

#### Related ADRs

[0001](0001-run-seagull-from-patched-fork-in-docker.md); [0004](0004-ubuntu-24-04-runtime-image.md) moves the
runtime stage to Ubuntu 24.04 and leaves this decision in force for the builder stage

## Context

The codeghar/Seagull fork builds on a small set of old distributions. Its repository has a Dockerfile for each of
three: `centos-7`, `ubuntu-16.04`, and `ubuntu-18.04`. The readme also lists openSUSE 13.2 and Ubuntu 14.04 as tested.

The base image has to be one the build is known to work on, because Seagull's sources are not maintained and newer
compilers are untested.

| Candidate | Notes |
| --- | --- |
| Ubuntu 18.04 | Newest tested platform. Standard security support ended in May 2023, and its package archive remains available |
| Ubuntu 16.04 | Older than 18.04 |
| CentOS 7 | Tested. Reached end of life in June 2024 |
| Ubuntu 20.04 and newer | Not tested by the fork |

## Decision

We will use `ubuntu:18.04` as the base image of the build stage. ADR 0004 chooses the base of the runtime stage.

### Justification

- It is the newest platform the fork lists as tested, so it is the closest to a maintained system.
- Ubuntu 16.04 and CentOS 7 are older or end-of-life, and we saw no benefit that outweighs that.
- We built Seagull on 18.04 and ran the bundled Credit-Control scenarios against each other. We did not build the
  other two Dockerfiles.
- Newer Ubuntu releases would need us to find and patch compiler and library incompatibilities in the Seagull sources.
  We have no reason to take that on while 18.04 works.

## Consequences

- The build needed one change relative to the fork's Dockerfile. With `--no-install-recommends`, linking failed with
  `cannot find -lfl`, and installing `libfl-dev` fixed it. Seagull's `build.ksh` exits with status 0 after a compile or
  link error, so the Dockerfile checks that `bin/seagull` exists.
- The base tag `ubuntu:18.04` is not pinned to a digest. A rebuild picks up whatever the tag points to at that time.
- Ubuntu 18.04 receives no standard security updates. Only the build stage uses it, and the delivered image does not
  contain it (see ADR 0004).
- When 18.04 packages stop being available, we have to move the image to a newer base and rebuild and test Seagull on
  it. That would replace this ADR.
