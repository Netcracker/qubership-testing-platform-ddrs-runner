# Pin sources and verify downloads

## Status

Proposed

#### Date

#### Owner

kagw95

#### Participants and approvers

kagw95

#### Related ADRs

[0001](0001-run-seagull-from-patched-fork-in-docker.md), [0002](0002-ubuntu-18-04-base-image.md)

## Context

The fork's Dockerfile clones the `master` branch of codeghar/Seagull and downloads three source archives with `curl`:
sctplib 1.0.15 and socketapi 2.2.8 from sctp.de, and OpenSSL 1.0.2e from openssl.org. It does not verify the archives.
`build-ext-lib.conf` in the sources selects exactly these versions.

OpenSSL 1.0.2e is old and no longer receives security fixes. Seagull's TLS transport is built against it.

Options:

| Topic | Options |
| --- | --- |
| Seagull sources | Follow `master`; pin to a commit |
| Archives | Download without a check; check a SHA-256 value |
| OpenSSL | Keep 1.0.2e; build with a newer release |

## Decision

We will pin the Seagull sources to commit `1721fc505192d5c89fbd5dd2f3d907f92a83f8e1` (2018-07-31, the last commit on
`master`), and verify each archive against a SHA-256 value written in the Dockerfile. We will keep OpenSSL 1.0.2e and
download it from `https://www.openssl.org/source/old/1.0.2/`.

### Justification

- A pinned commit and checksums make the build repeatable, and a changed or tampered archive fails the build.
- The three SHA-256 values were computed from the downloaded files on 2026-10-23. The OpenSSL value matches the
  `.sha256` file that openssl.org publishes next to the archive. sctp.de publishes no checksums, so those two values
  record what we downloaded.
- Keeping OpenSSL 1.0.2e is the only combination the fork's authors tested. We did not try a newer OpenSSL, and a
  patched codebase from 2013 may not compile against it. An upgrade would be a separate change with its own test.
- The `old/1.0.2/` path is the permanent location of the archive. The path in the fork's Dockerfile also worked when we
  checked.

## Consequences

- Builds are repeatable for as long as github.com, sctp.de, and openssl.org keep serving the same files. If one
  disappears, the build fails at the clone or at the checksum.
- Moving to a newer Seagull commit or a newer library means updating the pinned commit or the SHA-256 value in the
  Dockerfile by hand.
- The build compiles OpenSSL 1.0.2e and sctplib for Seagull's TLS and SCTP transports, but the runtime stage copies
  only `bin/` and `exe-env/`. In the final image `libssl.so.1.0.0`, `libcrypto.so.1.0.0`, and the sctplib libraries are
  absent, `ldd` reports them as not found, and those two transports cannot load. The image has no OpenSSL, and the
  OpenSSL pin affects only the build stage.
- The pin has no effect on the Ubuntu packages that the build installs. See ADR 0002.
