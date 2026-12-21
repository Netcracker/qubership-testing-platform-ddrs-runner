# Seagull Docker image

This directory of [qubership-testing-platform-ddrs-runner](../README.md) builds [Seagull](https://gull.sourceforge.net/), a multi-protocol traffic generator, into a Docker
image. Use it to send Diameter traffic (for example Credit-Control requests) to an online charging system (OCS), or to
run a stand-in OCS for a client that you test. The image contains Seagull 1.8.3 built from the patched
[codeghar/Seagull](https://github.com/codeghar/Seagull) sources on Ubuntu 18.04. It runs on Ubuntu 24.04 and is about
87 MB.

Seagull itself has not been developed since 2013. Read [the decisions behind this setup](docs/adr/) before you rely on
it for anything but a test environment. Run every command in this document from the `seagull` directory of the
repository.

## Requirements

- Docker with BuildKit. The image was built and tested with Docker 28.4.0 and Compose 2.39.4 in WSL 2 on Windows.
- Internet access during the build, to reach github.com, sctp.de, and openssl.org.

### Docker on Windows

The `docker` command in this setup exists only inside WSL; Windows itself has no Docker installed. In PowerShell, prefix
each command in this document with `wsl` and run it from the `seagull` directory. `wsl` starts in the same directory, which
WSL sees as `/mnt/c/...`:

```powershell
wsl docker build -t seagull:local .
wsl sh smoke-test.sh
wsl docker compose run --rm seagull
```

Without `wsl`, PowerShell reports that `docker` is not recognized.

## Build

```bash
docker build -t seagull:local .
```

The build takes about four minutes. It stops with an error if a downloaded archive does not match its SHA-256 value,
or if Seagull does not link. See [ADR 0003](docs/adr/0003-pin-sources-and-verify-downloads.md).

## Check the build

```bash
sh smoke-test.sh
```

The script starts a Seagull server (the OCS side) and a Seagull client in one container. The client sends 5
Credit-Control requests with the bundled `ccr-cca` scenarios. A successful run prints the following line and exits
with status 0:

```text
successful calls: 5, failed calls: 0
```

## Test against another Seagull

Use this to check the container against a Seagull that runs outside it, for example Seagull for Windows from
[SourceForge](https://sourceforge.net/projects/gull/). In the Windows installation that we compared, all 22 bundled
configuration, dictionary, and scenario files matched the ones in the image, ignoring line endings.

### The container as the server

1. Start the server in the container. It listens on port 3868, published on the Docker host, and stops after 15 minutes:

   ```bash
   sh interop-server.sh
   ```

2. Run a client with `ccr-cca.client.xml` and `base_cc.xml` against `127.0.0.1:3868`. With Seagull for Windows, copy the
   `config` and `scenario` folders of its `diameter-env` into a working directory next to empty `run` and `logs`
   folders, and add the `number-calls` definition from [Limitations](#limitations) with the value 5 to the copy of
   `conf.client.xml`. Then run the following from the `run` folder:

   ```powershell
   $env:LD_LIBRARY_PATH = "C:\Program Files (x86)\Seagull"
   Start-Process -WindowStyle Hidden -FilePath "C:\Program Files (x86)\Seagull\seagull.exe" -ArgumentList `
       '-conf ../config/conf.client.xml -dico ../config/base_cc.xml -scen ../scenario/ccr-cca.client.xml -log ../logs/win-client.log -llevel ET'
   ```

   The client stops after 5 calls. Its `logs\client-stat.*.csv` file then shows `TrafficSuccessfulCall(C)` 5 and
   `FailedCall(C)` 0.
3. Stop the server: `docker rm -f seagull-interop-server`.

Run the Windows client without `-bg`. With `-bg`, `seagull.exe` stopped intermittently with `Fatal: Forking error`.
This path was run successfully: the Windows client sent 5 calls, and the container server counted 6 incoming messages
(the CER and 5 CCR requests) and 5 successful calls.

### The container as the client

Start a Seagull server elsewhere with `ccr-cca.server.xml` and `base_cc.xml`, listening on an address the container can
reach (`source=0.0.0.0:3868` in `open-args`, not the default `127.0.0.1`). Then run:

```bash
sh interop-client.sh <server-host:port>
```

The script exits with a non-zero status unless all 5 calls succeed. We ran it against a Seagull server in another
container. It did not reach Seagull for Windows on the machine where we tried: the server listened, but a TCP
connection from WSL to the Windows host failed. The Windows Firewall rules for `seagull.exe` there allow the Private
profile and block the Public profile, and we assume the WSL network is treated as Public. We did not change the
firewall.

## Run

Start a shell in the Seagull run directory with your own files mounted:

```bash
docker compose run --rm seagull
```

The shell starts in `/opt/seagull/diameter-env/run`. The container user is `seagull` (UID 1000). Compose mounts two
directories of the `seagull` directory; it creates them on the first run if they do not exist:

| Host directory | In the container | Holds |
| --- | --- | --- |
| `custom/` | `/opt/seagull/diameter-env/custom` | Your scenarios, dictionaries, and configuration files |
| `logs/` | `/opt/seagull/diameter-env/logs` | Seagull logs and statistics CSV files |

Reference your own files from the run directory as `../custom/<file>`. On a Linux host, files that Seagull writes to
`logs/` belong to UID 1000. Writing to the mount was verified only from WSL 2.

To run the bundled Credit-Control pair against each other, keep one container running and open two terminals in it:

```bash
docker compose up -d
docker compose exec seagull ksh ./start_server_cc.ksh
docker compose exec seagull ksh ./start_client_cc.ksh
docker compose down
```

Run the second `exec` command in a second terminal. Both processes then share the container's `127.0.0.1`, which is the
address the client uses by default (`dest=127.0.0.1:3868` in the `open-args` of `config/conf.client.xml`). To point the
client at your own OCS, copy `config/conf.client.xml` into `custom/`, change `dest=` there, and pass the copy with
`-conf ../custom/<file>`.

## Diameter over SCTP

Seagull speaks Diameter over TCP. For SCTP, the image can run `socat` bridges between Seagull's TCP and the SCTP of the
Docker host's kernel. The bridges are off unless you set one of these environment variables:

| Variable | Format | Effect |
| --- | --- | --- |
| `SEAGULL_SCTP_BRIDGE_OUT` | `<tcp-port>=<host>:<sctp-port>`, space-separated | Seagull as a client connects to `127.0.0.1:<tcp-port>`, and the connection continues over SCTP to `<host>:<sctp-port>` |
| `SEAGULL_SCTP_BRIDGE_IN` | `<sctp-port>=<tcp-port>`, space-separated | The container listens for SCTP on `<sctp-port>` and forwards to `127.0.0.1:<tcp-port>`, where Seagull as a server listens |

For example, to test an OCS that listens for SCTP on `ocs.example.com:3868`, start the container with
`SEAGULL_SCTP_BRIDGE_OUT=3870=ocs.example.com:3868` and set `dest=127.0.0.1:3870` in a copy of `conf.client.xml`. To act
as an OCS that accepts SCTP, set `SEAGULL_SCTP_BRIDGE_IN=3868=3869`, publish the port with `-p 3868:3868/sctp`, and let
the Seagull server listen on `127.0.0.1:3869`. With Compose, set the variables in your shell or in a `.env` file.

The host kernel must provide SCTP (the `sctp` module). If a bridge cannot start, the container exits with an error. We
ran the bridges only on the loopback of one container, with Seagull on both ends; `sh sctp-bridge-test.sh` repeats that
run and also checks that no bridge starts by default. The reasons are in
[ADR 0005](docs/adr/0005-optional-sctp-bridge-with-socat.md).

## Bundled dictionaries and scenarios

The image ships with Diameter dictionaries and example scenarios under `/opt/seagull/diameter-env`. The ones that matter
for charging:

| File | Kind | Notes |
| --- | --- | --- |
| `config/base_cc.xml` | Dictionary | Diameter base and Credit-Control (RFC 4006) |
| `config/base_ro.xml` | Dictionary | Ro |
| `config/base_ro_3gpp.xml` | Dictionary | Ro, 3GPP variant |
| `scenario/ccr-cca.client.xml` | Scenario | CER/CEA, then one CCR/CCA per call. Pairs with `base_cc.xml` |
| `scenario/ccr-cca.server.xml` | Scenario | An OCS that answers CER and CCR with result code 2001 |
| `scenario/ccr-cca.ro.client.xml` | Scenario | The same client flow for `base_ro.xml`. Not run together with a server |

The bundled CCR scenarios send only the initial request (`CC-Request-Type` 1). A session with update and termination
requests needs your own scenario, and the AVPs it carries depend on your OCS.

## Limitations

- **A terminal is needed for the interactive screen.** Seagull's foreground mode draws a text screen and reads the
  keyboard. Run it from `docker compose run` or `docker run --tty`. Without a terminal, add `-bg` to the `seagull`
  command line: the process detaches, so the shell command returns at once and you must wait for the log to end with
  `STOP  log`. `smoke-test.sh` does this.
- **`number-calls` is off in the bundled client configuration.** The client then runs until you stop it. Add
  `<define entity="traffic-param" name="number-calls" value="N"></define>` to a copy of the configuration to stop after
  N calls.
- **The TLS and SCTP transports do not load.** `ldd` reports `libssl.so.1.0.0` and `libcrypto.so.1.0.0` (needed by
  `libtrans_iptls.so`) and `libsctplib.so.1` and `libsctpsocket.so.2` (needed by `libtrans_extsctp.so`) as not found,
  because the build copies none of them into the image. The image therefore contains no OpenSSL. Diameter over plain
  TCP works; that is what `smoke-test.sh` exercises. We did not run a TLS scenario.
- **Seagull's own SCTP transport cannot run next to kernel SCTP.** It implements SCTP in user space and exits with
  `ERROR: Kernel SCTP seems to be available! You cannout use sctplib and kernel SCTP simultaneously!` when the host
  kernel provides SCTP, and a container uses the host kernel. Use the optional bridge described in
  [Diameter over SCTP](#diameter-over-sctp) instead.

## Documentation

- [ADR 0001: Run Seagull from a patched fork in Docker](docs/adr/0001-run-seagull-from-patched-fork-in-docker.md)
- [ADR 0002: Use Ubuntu 18.04 as the base image](docs/adr/0002-ubuntu-18-04-base-image.md)
- [ADR 0003: Pin sources and verify downloads](docs/adr/0003-pin-sources-and-verify-downloads.md)
- [ADR 0004: Use Ubuntu 24.04 for the runtime image](docs/adr/0004-ubuntu-24-04-runtime-image.md)
- [ADR 0005: Provide Diameter over SCTP through an optional socat bridge](docs/adr/0005-optional-sctp-bridge-with-socat.md)
- [ADR 0006: Convert the project dictionaries to the Seagull format with a script](docs/adr/0006-convert-project-dictionaries-with-a-script.md)
- [Seagull Diameter documentation](https://gull.sourceforge.net/doc/diameter.html)
