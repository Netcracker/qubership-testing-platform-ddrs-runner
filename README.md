# ATP3 DDRS Runner

Generic Seagull Diameter runner. The image contains Python, the Seagull binary, `s5cmd`,
the Cassandra driver, `openpyxl` and the shared ATP `/scripts` workflow. It contains no scenario,
dictionary, SQL, family template or subscriber data. Those come from the test repository.

Image and chart version: `2.0.0` (`app-chart`). The runner code version is `VERSION` in `ddrs-tools/ddrs_version.py`.

- [Deploy parameters](#deploy-parameters)
- [Test repository contract](#test-repository-contract)
  - [Generated layout](#generated-layout)
  - [Shared files](#shared-files)
- [Selecting scenarios (TEST_PARAMS)](#selecting-scenarios-test_params)
- [Bulk workbooks (xlsx)](#bulk-workbooks-xlsx)
  - [Test repository guide for bulk runs](#test-repository-guide-for-bulk-runs)
  - [Local bulk run (ddrs.pyz)](#local-bulk-run-ddrspyz)
- [Environment](#environment)
- [Parameter layers](#parameter-layers)
- [Verdicts and Allure](#verdicts-and-allure)
- [Kubernetes deployment](#kubernetes-deployment)
- [Build and publication](#build-and-publication)
- [Runner layout](#runner-layout)
- [Local tests](#local-tests)
- [Local container run](#local-container-run)

## Deploy parameters

| Parameter | Type | Mandatory | Default | Description |
| --- | --- | --- | --- | --- |
| `ATP_TESTS_GIT_REPO_URL` | string | **yes** | `""` | Git URL of the test repository. The runner clones it at `ATP_TESTS_GIT_REPO_BRANCH`. |
| `ATP_TESTS_GIT_REPO_BRANCH` | string | no | `main` | Git branch to check out. |
| `ATP_TESTS_GIT_TOKEN` | string | for private repos | `""` | Access token for private Git repositories. Not passed to the engine or the hook. |
| `TEST_PARAMS` | JSON | **yes** | `{}` | What to run, for example `'{"execution_list":[{"type":"scope","name":"lte-smoke"}]}'`. See [Selecting scenarios](#selecting-scenarios-test_params). An empty value or `{}` fails the run. |
| `ENVIRONMENT_NAME` | string | no | `undefined` | Environment metadata for Allure. |
| `ATP_RUN_TIMEOUT_SECONDS` | integer | no | `420` in the container, `1800` for `ddrs.pyz` | Total budget for all scenarios and bulk rows. No upper limit; must be a positive integer. The chart default is `420`. |
| `SEAGULL_TIMEOUT_SECONDS` | integer | no | `120` | Limit for one Seagull process, max `600`. |
| `SEAGULL_BINARY` | string | no | `seagull` from `PATH` | Seagull binary for bulk runs. `ddrs.pyz` also accepts `--seagull`. |
| `DDRS_PROFILE` | string | no | `ddrs-profile.json` from the `shared-ddrs` chain | Repo-relative bulk profile. |
| `DDRS_EVENT_TIME` | string | no | current UTC | ISO 8601 time of the first bulk row, with an explicit offset (`...+03:00` or `...Z`). |
| `DDRS_CONFIG` | string | no | scenario's `config.xml.tpl`, then `shared-ddrs/` | Repo-relative config template for every template run. |
| `DDRS_DICTIONARY` | string | no | scenario's `dictionary.xml`, then `shared-ddrs/` | Repo-relative dictionary for every template run. |
| `DDRS_PARAMS` | string | no | scenario's `params.py`, then `shared-ddrs/` | Repo-relative hook for every template run. |
| `DDRS_PARAMETERS` | string | no | scenario's `parameters.json`, then `shared-ddrs/` | Repo-relative defaults for every template run. |
| `ORIGIN_HOST`, `ORIGIN_REALM`, `ORIGIN_IP` | string | no | generated / route to peer | Diameter client identity for template runs. |
| `CASSANDRA_*`, `DB_*` | string | no | per scenario | Forwarded only to the hook process. |
| `DEBUG_DDRS_MODE` | boolean | no | `false` | `true` keeps the attachments of passed cases too. See [Verdicts and Allure](#verdicts-and-allure). |

Git credentials, storage credentials and the rendered environment variable are not passed to the engine or the hook.

## Test repository contract

The runner clones `ATP_TESTS_GIT_REPO_URL` at `ATP_TESTS_GIT_REPO_BRANCH`. That repository must provide:

| Path | Purpose |
| --- | --- |
| `environment-configuration/environment-configuration-template.json` | EnvGene document with `${VAR}` placeholders, rendered by the shared script into `$TMP_DIR/environment-configuration.json` |
| `<folder>/scenario.xml.tpl` | One scenario. A folder with this file is a scope. Any `<folder>/<name>.xml.tpl` is a test. Folders may be nested, for example `scenarios/smoke/lte-forward` |
| `<folder>/config.xml.tpl`, `<folder>/dictionary.xml` | Required. `config` is a template with `@@TOKEN@@` placeholders. Looked up through the shared chain below |
| `<folder>/parameters.json` (optional) | Default values for the tokens. Looked up through the shared chain below |
| `<folder>/params.py` (optional) | Hook `build(ctx) -> dict`, run in a child process, for computed values. Looked up through the shared chain below |
| `shared-ddrs/` (optional, any level) | Default files for scenarios that do not have their own |
| `<folder>/*.xlsx` (bulk) | A bulk workbook. See [Bulk workbooks](#bulk-workbooks-xlsx) |

The current example is `example-ddrs-atp`. The runner has no per-test code.

### Generated layout

A scope folder may instead hold the output of the scenario generator. It is recognised when it has
`scenario/NN-*.client.xml` files and no `scenario.xml.tpl`:

| Path | Purpose |
| --- | --- |
| `config/conf.client.xml` | Required. Only `dest`, `log-stat-file` and `external-data-file` are rewritten. Other `conf.*.xml` files are ignored |
| `dictionary/diameter-dictionary.xml` | Required |
| `scenario/NN-*.client.xml` | One step each, run in filename order, each in its own Seagull process |
| `scenario/NN-*.client.xml.tpl` + `.values` (optional) | If both exist, the step is rendered from the template with the `NAME=value` pairs of `.values` |
| `scenario/external-data.csv` (optional) | Copied beside the steps as `external-data.csv` |

- `dest` is the `ddrs.DIAMETER` endpoint of the environment. Origin and Destination AVPs in the steps are not changed.
- The whole scope is one Allure result. Step 1 prepares the files, then one Allure step per file.
  The first failing file stops the remaining files of that scope. Other scopes still run.
- Selection is the same as for legacy scopes: `{"type":"scope","name":"scenarios/Seagull-Scenario-19"}`.
  `DDRS_CONFIG`, `DDRS_DICTIONARY`, `DDRS_PARAMS` and `DDRS_PARAMETERS` apply only to legacy scopes.
- `config`, `dictionary` and `scenario` are reserved folder names. They are never discovered as scopes.

### Shared files

For `config.xml.tpl`, `dictionary.xml`, `params.py` and `parameters.json`, the first match wins. There is no merging:

1. Global override: `DDRS_CONFIG`, `DDRS_DICTIONARY`, `DDRS_PARAMS`, `DDRS_PARAMETERS` (repo-relative paths).
2. The scenario's own folder.
3. `shared-ddrs/` beside it, then `shared-ddrs/` in each higher folder, up to the repository root. For
   `scenarios/smoke/lte-forward` the order is `scenarios/smoke/lte-forward/`, `scenarios/smoke/shared-ddrs/`,
   `scenarios/shared-ddrs/`, `shared-ddrs/`.

If `config.xml.tpl` or `dictionary.xml` is not found, only that scenario is broken, and the message lists the paths
checked. A shared `params.py` can read sibling files with `ctx.read()`, which searches the same folders. The
`shared-ddrs/` folders are skipped by `all`.

## Selecting scenarios (`TEST_PARAMS`)

```json
{"execution_list":[{"type":"scope","name":"lte-smoke"}]}
```

```json
{"execution_list":[{"type":"scope","name":"lte-smoke,4g-regression"}]}
```

```json
{"execution_list":[{"type":"test","name":"lte-smoke/scenario.xml.tpl,4g-regression/full-scope.xml.tpl"}]}
```

```json
{"execution_list":[{"type":"scope","name":"all"}]}
```

- `scope` runs each folder's `scenario.xml.tpl`. `test` runs each named `<folder>/<file>.xml.tpl`.
- Names are comma-separated repo-relative folders. `"all"` is valid for either type and must be alone in its item.
- An empty value or `{}` fails the run.
- Syntax and path safety are checked before the first Seagull process starts. Malformed names, `..`,
  absolute paths, backslashes and symbolic links make the whole run broken.
- A scenario whose files are missing (for example no `config.xml.tpl` in its folder or any `shared-ddrs/`) is
  reported as broken on its own. The other scenarios still run.
- Scenarios run sequentially, each in its own Seagull process with its own temporary directory, hook call and
  Diameter session. A failed or broken scenario does not stop the next one.

## Bulk workbooks (xlsx)

A folder with `*.xlsx` and no `scenario.xml.tpl` is a bulk scope. Each workbook is one test; each row is one usage.
The runner creates the usages in Seagull, waits for the OCS to rate them, then checks the cost in ECA.

- Select one workbook: `{"type":"scope","name":"<folder>/<book>.xlsx"}`. A folder selection runs every `.xlsx` in it,
  including reference workbooks, so select the file.
- The profile `ddrs-profile.json` (version 2) and the usage families (`shared-ddrs/bulk/<family>/`) come from the
  test repository's `shared-ddrs` chain. Nothing is built into the runner.
- Environment: the OCS peer is `ddrs.DIAMETER`, the ECA credentials are `ddrs.ECA`.
- The result workbook `<book>.result.xlsx` gets `STATUS`, `SESSION ID`, `EVENT COST AR` and `TC STATUS`.
- One Allure suite per workbook, one case per row. Invalid rows are broken; the other rows still run.

### Test repository guide for bulk runs

A bulk test repository provides four kinds of input. The runner has no built-in data for any of them.

| Path | Required | Purpose |
| --- | --- | --- |
| `shared-ddrs/ddrs-profile.json` (or a nearer `shared-ddrs/`) | Yes | Profile: session format, ECA time zone, timing |
| `shared-ddrs/bulk/<family>/family.json` | Yes, at least one family | Usage types, variants and constants |
| `shared-ddrs/bulk/<family>/scenario.xml.tpl`, `conf.client.xml.tpl` | Yes, per family | Seagull templates with `@@TOKEN@@` placeholders |
| `shared-ddrs/bulk/dictionary.xml` or `shared-ddrs/bulk/<family>/dictionary.xml` | Yes, per family | Diameter dictionary |
| `<folder>/<book>.xlsx` | Yes, one per test | The usages: one row = one usage |

#### `ddrs-profile.json`

The runner searches `shared-ddrs/` from the workbook folder up to the repository root (nearest first). `DDRS_PROFILE`
overrides the search with a repository-relative path.

```json
{
  "version": 2,
  "session_id_format": "ocs01.example.com;{random:10};36733440;{random:10}",
  "eca": {"timezone": "+03:00"},
  "timing": {"pause_seconds": 1, "rating_wait_seconds": 120, "poll_budget_seconds": 300, "poll_interval_seconds": 10}
}
```

| Field | Required | Rule |
| --- | --- | --- |
| `version` | Yes | Must be `2`. Version 1 is rejected with a migration hint |
| `session_id_format` | Yes | Session-Id template. The only placeholder is `{random:N}`; any other `{...}` is an error |
| `eca.timezone` | Yes | `+HH:00` or `-HH:00` (ECA server time zone). Zone names such as `Asia/Riyadh` are not supported. It sets the ECA query window and groups rows by day |
| `timing` | No | Whole seconds, zero or more. Keys: `pause_seconds` (pause between usages, default 1), `rating_wait_seconds` (wait for the OCS to rate usages, default 120), `poll_budget_seconds` (maximum ECA polling per account and day, default 300), `poll_interval_seconds` (pause between ECA polls, default 10) |

Unknown fields at any level are errors. The profile layout is marked as a draft in `ddrs_bulk.py`: the timing defaults
may change without a contract version.

#### `family.json`

A family is one folder under `shared-ddrs/bulk/` that contains `family.json`. The folder name is free. Each family can
have several variants that share one template.

```json
{
  "kind": "data",
  "mt": false,
  "variants": {
    "data-domestic": {
      "usage_types": ["Data", "Domestic Data"],
      "values": {"USER_LOCATION_INFO": "0x8224f040520024f04003760188", "MCC_MNC": "42004",
                 "SGSN_ADDRESS": "0x000154176200", "RATING_GROUP": "10"}
    },
    "data-roaming": {
      "usage_types": ["Roaming Data", "Data Roaming"],
      "values": {"USER_LOCATION_INFO": "0x8204f470520004f47003760188", "MCC_MNC": "40407",
                 "SGSN_ADDRESS": "0x000155734060", "RATING_GROUP": "35"}
    }
  }
}
```

| Field | Required | Rule |
| --- | --- | --- |
| `kind` | Yes | `voice`, `data` or `sms`. Selects the values the runner computes and the tokens the template must use |
| `mt` | No, default `false` | Voice only. `true` swaps the parties: `B` goes to `CALLING_PARTY` and `CALLING NUMBER` to `CALLED_PARTY` |
| `variants` | Yes, not empty | Variant name `[a-z0-9][a-z0-9-]*`, unique across all families. The name appears as the `scenario` parameter in Allure |
| `variants.*.usage_types` | Yes, not empty | Values of the workbook column `USAGE TYPE`. Compared ignoring case, spaces, `-` and `_`. Unique across all variants |
| `variants.*.values` | No | `UPPER_CASE` name to string or integer: constants for the template. They cannot reuse runner token names, except `RATING_GROUP`, which is the default when the row's `RG` is empty |

A family with a bad `family.json` (invalid JSON, unknown field, duplicate usage type or variant name) makes the whole
workbook broken, because the runner cannot tell which rows belong to it. A family whose template fails the check breaks
only its own rows.

**Templates and tokens.** The runner fills these tokens for each row. A `@@TOKEN@@` that is neither in this list nor in
the variant's `values` is a template error.

| Token | Source | Kinds |
| --- | --- | --- |
| `SESSION_ID` | `session_id_format` of the profile | all |
| `DESTINATION_HOST`, `DESTINATION_PORT` | `ddrs.DIAMETER` of the environment | all |
| `EVENT_TS_I`, `CALL_TIMEOUT_MS` | computed by the runner | all |
| `EVENT_TS_U`, `EVENT_TS_T` | computed by the runner | voice, data |
| `CC_TIME` | `DURATION` (must appear in the voice template) | voice |
| `OCTETS_U_TOTAL`, `OCTETS_U_INPUT`, `OCTETS_U_OUTPUT`, `OCTETS_T_TOTAL`, `OCTETS_T_INPUT`, `OCTETS_T_OUTPUT` | `DURATION` (`OCTETS_T_TOTAL` must appear) | data |
| `MSISDN`, `CALLING_PARTY`, `CALLED_PARTY` | `CALLING NUMBER` and `B`, swapped when `mt` is true | all |
| `IMSI` | `IMSI` | all |
| `RATING_GROUP` | `RG`, otherwise `values.RATING_GROUP` | all |

The CCR sequence is read from the template: the `CC-Request-Type` values of the `CCR` commands, in order. Voice and data
templates send `1,2,3` (CCR-I, CCR-U, CCR-T); SMS sends `4` (CCR-E). The Seagull log must match this sequence.

#### Workbook columns

- First sheet, header in row 1, canonical column names, no duplicates.
- **Required:** `TC ID`, `CALLING NUMBER`, `ACCOUNT NUMBER`, `USAGE TYPE`, `EVENT COST ER`, `B`, `IMSI`, `RG`,
  `DURATION`. A missing one is a schema error and the workbook is broken.
- **Optional:** `ID`, `EVENT TYPE`, `DIRECTION`, `A`. The runner does not read them.
- **Output:** `STATUS`, `ERROR DESC`, `SESSION ID`, `BUCKET`, `EVENT COST AR`, `EVENT COST AR (ND)`, `TC STATUS`. They
  may be absent; the runner appends them to the result.
- Row checks: `USAGE TYPE` must match a family variant; `ACCOUNT NUMBER` is digits only; `CALLING NUMBER` is not empty
  (any characters); `EVENT COST ER` is a number. Depending on the template: `B` is not empty when the template uses it
  (any characters); `IMSI` is digits when the template uses it; `DURATION` is an integer above zero for voice and data;
  `RG` is digits when the template uses `RATING_GROUP`, and may be empty when the variant has a default. An invalid row
  is broken and is not sent to the OCS.
- To create an empty workbook with the schema: `python ddrs.pyz xlsx-template <file.xlsx>`. To check the whole
  repository without sending anything: `python ddrs.pyz validate <workbook.xlsx | folder>`.

Verdicts and the Allure layout: see [Verdicts and Allure](#verdicts-and-allure).

### Local bulk run (`ddrs.pyz`)

`ddrs.pyz` is the committed archive [`dist/ddrs.pyz`](dist/ddrs.pyz). Rebuild it after changing `ddrs-tools/` with
`ddrs-scripts/build-pyz.sh` (it vendors the pinned dependencies from the Python that runs it, so the machine that runs
the archive needs no `pip install`; it still needs a local Seagull binary, see `--seagull` below).

A developer machine runs a workbook with the runner's own code:

```sh
python ddrs.pyz run <workbook.xlsx | folder> [--env FILE] [--seagull PATH] [--results DIR] [--dry-run]
python ddrs.pyz validate <workbook.xlsx | folder>
python ddrs.pyz xlsx-template <file.xlsx>
python ddrs.pyz --version
```

- `--dry-run` renders every row and sends nothing. The result is not written next to the input.
- The Seagull binary comes from `--seagull` or `SEAGULL_BINARY`.
- The run budget is 1800 s unless `ATP_RUN_TIMEOUT_SECONDS` is set.
- On Windows, Seagull needs a real console, otherwise the rows break with `Fatal: Keyboard`. From `cmd`/PowerShell the
  console is inherited. From Git Bash, an IDE terminal or a pipe (stdin is not a console) Seagull is started through
  `cmd.exe` in its own windowless console. `SEAGULL_CONSOLE=inherit|hidden|window` forces a mode.
- `ddrs.pyz` runs bulk workbooks only. Template scenarios need the container runner.

## Environment

Exactly one source: `$TMP_DIR/environment-configuration.json`, produced by
`scripts/render-environment-configuration.sh`. The runner fails if it is missing, not valid JSON or has
unresolved `${VAR}` placeholders. Passwords, tokens and secrets are redacted from every report and error.

The runner uses these systems: `ddrs.DIAMETER` (`host`, `port`, `transport=tcp`, `destinationRealm`,
optional `destinationHost`) for the peer, `ddrs.ECA` for bulk cost checks, and whatever `params.py`
asks for through `ctx.connection()`.

## Parameter layers

Lowest to highest priority:

1. Built-ins: `RUN_ID`, `CHARGING_ID_HEX`, `EVENT_TIMESTAMP`, and default `ORIGIN_HOST`, `ORIGIN_REALM`,
   `ORIGIN_IP_HEX`.
2. `parameters.json` of the scenario (own folder, then `shared-ddrs/`).
3. The hook's returned dict.
4. Environment overrides `ORIGIN_HOST`, `ORIGIN_REALM`, `ORIGIN_IP`.
5. Endpoint from the environment: `OCS_HOST`, `OCS_PORT`, `DESTINATION_REALM`, `DESTINATION_HOST`.

Values are XML-escaped. Control characters, `@@` and `$(` are rejected. A parameter that no template
uses is reported as a warning in the step. Bulk workbooks do not use this layer; they take values from the family and
the row.

## Verdicts and Allure

- One Allure result per scenario, all in `ALLURE_RESULTS_DIR` (`/results/allure-results`). They share one
  `environment.properties` and one `executor.json`.
- Each result has two steps: parameters and rendering, then the Seagull session.
- A scenario passes when Seagull exits with 0 and each `<log format="DDRS_...">` checkpoint in the
  scenario appears exactly as often as it is declared. A scenario with no checkpoints gets a warning and uses the exit
  code only.
- `failed`: Seagull exit code is non-zero, the session timed out, or a checkpoint count is wrong.
- `broken`: setup, hook, template or infrastructure errors. Runs that were not started because the total
  time budget was used are also broken. The message names the variable and says how to raise it.
- Exit code: `0` all passed, `1` any failed, `2` any broken.
- Attachments: a `passed` case has none by default (`DEBUG_DDRS_MODE=false`). A `failed` or `broken` case keeps
  its attachments (`scenario.xml`, `seagull.log`, Diameter messages), and they
  are uploaded to S3 with `allure-results`. Set `DEBUG_DDRS_MODE=true` to keep the attachments of every case.

## Kubernetes deployment

`app-chart` runs one Job per release. Required value: `ATP_TESTS_GIT_REPO_URL`. Pass selections with
`TEST_PARAMS`, and add `DDRS_CONFIG`, `DDRS_DICTIONARY`, `SEAGULL_TIMEOUT_SECONDS` or `ATP_RUN_TIMEOUT_SECONDS`
through `extraEnv`. The chart default for `ATP_RUN_TIMEOUT_SECONDS` is `420`. The Job deadline is
`ATP_RUN_TIMEOUT_SECONDS + 300`. `/results` is an `emptyDir` unless `results.existingClaim` is set.
The ATP storage, report and upload contract is unchanged.

Use a new release name for each run. A completed Job is not re-executed by an unchanged `helm upgrade`.

## Build and publication

The repository holds three images:

| Image | Sources | Built by |
| --- | --- | --- |
| `qubership-testing-platform-ddrs-runner` (the runner) | repository root, `Dockerfile` | `Build and Publish Docker Image`, on every push and pull request; `Build and Publish Release Docker Image` for releases |
| `qubership-testing-platform-ddrs-runner-transfer` | `docker-transfer/Dockerfile` (carries the shared `scripts/` for delivery; not a runtime image) | `Build and Publish Docker Image`, same workflow as the runner |
| `seagull` (the Seagull base of the runner) | [`seagull/`](seagull/README.md) | `Build and Publish Seagull Docker Image`, run by hand; `Build and Smoke Test Seagull Image` checks changes in `seagull/` |

The runner copies the Seagull binary from the public Seagull image. `SEAGULL_BASE_IMAGE` at the top of the `Dockerfile`
pins it by digest, with the tag recorded in a comment beside it. To change Seagull, change `seagull/`, run the Seagull
publication workflow, then set the new tag and digest in the `Dockerfile`.

Build the runner from the repository root. The build copies the `scripts` Git submodule, so clone with
`--recurse-submodules` or run `git submodule update --init scripts` after a plain clone. All build arguments have
defaults, so this is enough:

```sh
docker build -t ddrs-runner:local .
```

To override a base image or the package index:

```sh
docker build \
  --build-arg SEAGULL_BASE_IMAGE=ghcr.io/netcracker/seagull:<tag> \
  --build-arg PYTHON_BASE_IMAGE=python:3.12-slim-bookworm \
  --build-arg PYTHON_PACKAGE_INDEX=https://pypi.org/simple \
  -t ddrs-runner:local .
```

`SEAGULL_BASE_IMAGE` must be a public image published by the Seagull workflow or built locally from `seagull/`
(`docker build -t seagull:local seagull`). Use named tags or `@sha256:` digest pins for base images.

Python packages are installed from `PYTHON_PACKAGE_INDEX` at build time, with `--only-binary=:all:`.
`requirements.txt` pins `cassandra-driver==3.29.2`, `openpyxl==3.1.5` and `et-xmlfile==2.0.0`. The Cassandra
version was not validated against that index and must be confirmed in the first build.

## Runner layout

The runner modules live in `ddrs-tools/`:

| Module | Role |
| --- | --- |
| `ddrs_engine.py` | Entry point for the container, started by `ddrs-test-runner.sh` |
| `ddrs_contract.py` | Scope discovery, selection grammar, path safety, shared-file chain |
| `ddrs_render.py`, `ddrs_families.py` | Template rendering; bulk family catalog and rendering |
| `ddrs_bulk.py`, `ddrs_xlsx.py`, `ddrs_eca.py` | Bulk pipeline, workbook I/O, ECA client |
| `ddrs_seagull.py`, `ddrs_decode.py`, `ddrs_allure.py` | Seagull adapter, Diameter log decoding, Allure output |
| `ddrs_cli.py`, `ddrs_version.py` | Local `ddrs.pyz` tool and version stamp |

`ddrs-scripts/` builds the local `ddrs.pyz` archive (`dist/ddrs.pyz`). `seagull_launch.py` and `seagull.sh` stay at the
root of the image. `scripts/` is the shared Git submodule copied to `/scripts`.

## Local tests

```sh
pip install -r requirements.txt
python -m unittest discover -s tests -v
```

Python 3.10 or newer is required (`ddrs_contract.py` uses `X | None` annotations). The tests need `openpyxl`;
without it `tests/test_pyz.py` fails at import.

These tests cover selection grammar, path safety, template rendering, bulk families, verdicts, hook isolation,
the time budget and redaction, and the multi-scenario Allure output. Seagull, ECA and Cassandra are mocked.
The scenario tests in the test repository run with `DDRS_RUNNER_DIR` set to this checkout.

## Local container run

```sh
docker run --rm \
  -e ATP_TESTS_GIT_REPO_URL=... -e ATP_TESTS_GIT_TOKEN=... \
  -e TEST_PARAMS='{"execution_list":[{"type":"scope","name":"lte-smoke"}]}' \
  --mount "type=bind,src=$RESULTS_PATH,dst=/results" \
  "$RUNNER_IMAGE_REPOSITORY:$RUNNER_IMAGE_TAG"
```

Create the results directory with write access for UID 1007 first.
