#!/usr/bin/env python3
# Copyright 2024-2025 NetCracker Technology Corporation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""DDRS scenario runner.

Reads TEST_PARAMS, selects scenario templates from the cloned test repository and runs each
one in its own Seagull process, sequentially. All runs write Allure results into one directory.
Exit code: 0 all passed, 1 any failed, 2 any broken (setup errors included).
"""

import ipaddress
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import ddrs_allure
import ddrs_contract
import ddrs_environment
import ddrs_render
import ddrs_seagull
import ddrs_version

HOOK = Path(__file__).resolve().with_name("ddrs_hook.py")
DIAMETER_EPOCH_OFFSET = 2208988800  # seconds from 1900-01-01 to 1970-01-01
HOOK_TIMEOUT_SECONDS = 120
HOOK_ENVIRONMENT_PREFIXES = ("CASSANDRA_", "DB_")  # limits forwarded to params.py


class SessionFailure(Exception):
    """Seagull ran, but the scenario verdict is a failure."""


def positive_int(name, default, maximum=None):
    value = int(os.environ.get(name, default))
    if value <= 0 or (maximum is not None and value > maximum):
        limit = f", between 1 and {maximum}" if maximum is not None else ""
        raise ValueError(f"{name} must be a positive integer{limit}")
    return value


def peer_values(document):
    peer = ddrs_environment.connection(document, "ddrs", "DIAMETER")
    if ddrs_environment.required(peer, "transport").lower() != "tcp":
        raise ValueError("ddrs.DIAMETER transport must be tcp")
    port = int(ddrs_environment.required(peer, "port"))
    if not 0 < port <= 65535:
        raise ValueError("ddrs.DIAMETER port is out of range")
    return {
        "OCS_HOST": ddrs_environment.required(peer, "host"),
        "OCS_PORT": str(port),
        "DESTINATION_REALM": ddrs_environment.required(peer, "destinationRealm"),
        "DESTINATION_HOST": str(peer.get("destinationHost") or ""),
    }


def route_hex(host, port):
    # A UDP connect only selects the local route; no Diameter packet is sent.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
        route.connect((host, port))
        address = route.getsockname()[0]
    return "0001" + ipaddress.IPv4Address(address).packed.hex()


def read_object(path):
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError as error:
        raise ValueError(f"{path.name} is not valid JSON: {error}") from error
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} must contain a JSON object")
    return data


def hook_environment():
    keep = {"PATH", "SYSTEMROOT", "LANG", "LC_ALL", "TMPDIR", "TEMP", "TMP"}
    env = {key: value for key, value in os.environ.items() if key in keep or key.startswith(HOOK_ENVIRONMENT_PREFIXES)}
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONUNBUFFERED="1")
    return env


def run_hook(run, environment_file, work):
    output = work / "hook-output.json"
    command = [
        sys.executable,
        str(HOOK),
        "--folder",
        str(run.scenario.parent),
        "--params",
        str(run.params),
        "--environment",
        str(environment_file),
        "--output",
        str(output),
    ]
    if run.parameters:
        command += ["--parameters", str(run.parameters)]
    for folder in run.search:
        command += ["--search-dir", str(folder)]
    process = subprocess.run(
        command,
        cwd=run.scenario.parent,
        env=hook_environment(),
        capture_output=True,
        text=True,
        timeout=HOOK_TIMEOUT_SECONDS,
        check=False,
    )
    if process.returncode != 0:
        lines = (process.stderr or "").strip().splitlines()
        raise ValueError(f"{run.folder}/{run.params.name} failed: " + (lines[-1] if lines else "no error output"))
    return json.loads(output.read_text(encoding="utf-8"))


def resolve_values(run, peer, environment_file, work):
    """Parameter layers, lowest to highest: built-ins, parameters.json, hook, environment, endpoint."""
    values = {"RUN_ID": uuid.uuid4().hex}
    values["CHARGING_ID_HEX"] = values["RUN_ID"][:8]
    values["EVENT_TIMESTAMP"] = str(int(time.time()) + DIAMETER_EPOCH_OFFSET)

    parameters = read_object(run.parameters) if run.parameters else {}
    values.update(parameters)
    attachments, hook_keys = [], set()
    if run.params:
        result = run_hook(run, environment_file, work)
        hook_keys = set(result["parameters"])
        values.update(result["parameters"])
        attachments = result["attachments"]

    origin_realm = os.environ.get("ORIGIN_REALM") or values.get("ORIGIN_REALM") or peer["DESTINATION_REALM"]
    values["ORIGIN_REALM"] = origin_realm
    values["ORIGIN_HOST"] = (
        os.environ.get("ORIGIN_HOST") or values.get("ORIGIN_HOST") or f"ddrs-ci-{values['RUN_ID'][:12]}.{origin_realm}"
    )
    if os.environ.get("ORIGIN_IP"):
        values["ORIGIN_IP_HEX"] = "0001" + ipaddress.IPv4Address(os.environ["ORIGIN_IP"]).packed.hex()
    elif not values.get("ORIGIN_IP_HEX"):
        values["ORIGIN_IP_HEX"] = route_hex(peer["OCS_HOST"], int(peer["OCS_PORT"]))
    values.update(peer)  # The runner-owned endpoint always wins.
    return values, attachments, set(parameters) | hook_keys


def execute_steps(run, peer, results, secrets, seagull_timeout):
    """Generated layout: one scenario made of ordered Seagull sessions, one Allure step per file.

    Every step is rendered before the first Seagull process starts. The first failure stops the
    remaining steps of this scenario; the other scenarios still run.
    """
    names = ["Step 1: Prepare endpoint and files"]
    names += [f"Step {number}: {client.name}" for number, (client, _template, _values) in enumerate(run.steps, 2)]
    allure = ddrs_allure.AllureResult(results, run, secrets, step_names=names)
    allure.add_parameter("steps", str(len(run.steps)))
    allure.start_step(0)
    try:
        rendered = [
            ddrs_render.render_step(
                config_path=run.config,
                dictionary_path=run.dictionary,
                scenario_path=client,
                endpoint=peer,
                template_path=template,
                values_path=values,
                csv_path=run.csv,
            )
            for client, template, values in run.steps
        ]
        allure.attach(
            0,
            "Diameter endpoint",
            json.dumps(
                {
                    "host": peer["OCS_HOST"],
                    "port": peer["OCS_PORT"],
                    "transport": "tcp",
                    "destinationHost": peer["DESTINATION_HOST"],
                    "destinationRealm": peer["DESTINATION_REALM"],
                }
            ),
            "application/json",
            "json",
        )
        allure.attach(0, "Steps", "\n".join(client.name for client, _t, _v in run.steps))
        allure.finish_step(0, "passed")
    except Exception as error:
        message = allure.redact(str(error) or type(error).__name__)
        allure.finish_step(0, "broken", message)
        allure.finish("broken", message)
        print(f"BROKEN {run.label}: {message}", file=sys.stderr)
        return "broken"

    status, message = "passed", None
    # Allure step 0 is the setup, so file N is Allure step N.
    for index, (step, scenario_rendered) in enumerate(zip(run.steps, rendered), start=1):
        allure.start_step(index)
        step_status, step_message = "passed", None
        try:
            execute_seagull(scenario_rendered, allure, seagull_timeout, step=index)
            if not scenario_rendered.checkpoints:
                allure.attach(
                    index, "Warning", "No DDRS_ checkpoints in scenario; verdict is the Seagull exit code only"
                )
        except SessionFailure as error:
            step_status, step_message = "failed", str(error)
        except Exception as error:
            step_status, step_message = "broken", str(error) or type(error).__name__
        step_message = allure.redact(step_message) if step_message else None
        allure.finish_step(index, step_status, step_message)
        if step_status != "passed":
            status, message = step_status, f"{step[0].name}: {step_message}"
            break
    allure.finish(status, message)
    if status == "passed":
        print(f"PASSED {run.label}")
    else:
        print(f"{status.upper()} {run.label}: {message}", file=sys.stderr)
    return status


def execute_run(run, peer, environment_file, results, secrets, seagull_timeout):
    if run.steps:
        return execute_steps(run, peer, results, secrets, seagull_timeout)
    allure = ddrs_allure.AllureResult(results, run, secrets)
    allure.start_step(0)
    try:
        with tempfile.TemporaryDirectory(prefix="ddrs-hook-") as hook_work:
            values, attachments, layer_keys = resolve_values(run, peer, environment_file, Path(hook_work))
        rendered = ddrs_render.render_scope(run.config, run.scenario, run.dictionary, values)
        for key, label in (
            ("USED_OCTETS", "usage_octets"),
            ("REQUESTED_OCTETS", "requested_octets"),
            ("RATING_GROUP", "rating_group"),
            ("SUBSCRIBER_ID", "subscriber_id"),
            ("USAGE_TYPE", "usage_type"),
        ):
            if key in values:
                allure.add_parameter(label, values[key])
        unused = sorted(layer_keys - rendered.tokens)
        if unused:
            allure.attach(0, "Warning", "Parameters not used by templates: " + ", ".join(unused))
        for item in attachments:
            allure.attach(0, item["name"], item["text"], item["type"], item["suffix"])
        allure.attach(
            0,
            "Diameter endpoint",
            json.dumps(
                {
                    "host": peer["OCS_HOST"],
                    "port": peer["OCS_PORT"],
                    "transport": "tcp",
                    "destinationHost": peer["DESTINATION_HOST"],
                    "destinationRealm": peer["DESTINATION_REALM"],
                }
            ),
            "application/json",
            "json",
        )
        allure.finish_step(0, "passed")
    except Exception as error:
        message = allure.redact(str(error) or type(error).__name__)
        allure.finish_step(0, "broken", message)
        allure.finish("broken", message)
        print(f"BROKEN {run.label}: {message}", file=sys.stderr)
        return "broken"

    allure.start_step(1)
    status, message = "passed", None
    try:
        execute_seagull(rendered, allure, seagull_timeout)
        if not rendered.checkpoints:
            allure.attach(1, "Warning", "No DDRS_ checkpoints in scenario; verdict is the Seagull exit code only")
    except SessionFailure as error:
        status, message = "failed", str(error)
    except Exception as error:
        status, message = "broken", str(error) or type(error).__name__
    message = allure.redact(message) if message else None
    allure.finish_step(1, status, message)
    allure.finish(status, message)
    if status == "passed":
        print(f"PASSED {run.label}")
    else:
        print(f"{status.upper()} {run.label}: {message}", file=sys.stderr)
    return status


def session_id_from_log(text):
    """Seagull wraps long log lines into fixed-width rows: |U|[CCR-I part1] |U|[part2]. Rejoin them.

    The wrap format is pinned by tests/test_engine.py against a captured log, where the Session-Id
    splits over two rows and the block ends at the next non-|U| row (the rows after a started block
    that name DDRS_ or CCR- checkpoints also end it, a rule the capture does not exercise).
    """
    parts = None
    for row in text.splitlines():
        match = re.match(r"\|U\|\[(.*?)\s*\]\s*$", row)
        if not match:
            if parts is not None:
                break
            continue
        content = match.group(1)
        if parts is None:
            if content.startswith("CCR-I "):
                parts = [content[6:]]
        elif content.startswith(("DDRS_", "CCR-")):
            break
        else:
            parts.append(content)
    return "".join(parts) if parts else None


def execute_seagull(rendered, allure, timeout, step=1):
    binary = ddrs_seagull.resolve_binary(os.environ.get("SEAGULL_BINARY"))
    if not binary:
        raise ValueError("Seagull executable is not available in the runner")
    with tempfile.TemporaryDirectory(
        prefix="ddrs-seagull-", dir=ddrs_seagull.scratch_root(binary), ignore_cleanup_errors=True
    ) as directory:
        work = Path(directory)
        for name, data in rendered.files.items():
            (work / name).write_bytes(data)
        console = work / "console.log"
        command = [
            binary,
            "-conf",
            "config.xml",
            "-dico",
            "dictionary.xml",
            "-scen",
            "scenario.xml",
            "-log",
            "seagull.log",
            "-notimelog",
            "-llevel",
            "ETVU",
        ]
        trace = None
        try:
            try:
                exit_code = ddrs_seagull.launch(command, work, console, timeout)
            except subprocess.TimeoutExpired as error:
                raise SessionFailure(f"Seagull session exceeded {timeout} seconds") from error
            trace = find_seagull_log(work)
            log = trace.read_text(encoding="utf-8", errors="replace") if trace else ""
            if exit_code != 0:
                raise SessionFailure(seagull_failure(exit_code, console, trace, log, rendered.checkpoints))
            mismatches = [
                f"{marker} expected {count}, found {log.count(marker)}"
                for marker, count in rendered.checkpoints.items()
                if log.count(marker) != count
            ]
            if mismatches:
                raise SessionFailure("Checkpoint mismatch: " + "; ".join(mismatches))
        finally:
            if trace is None:
                trace = find_seagull_log(work)
            if trace is not None and trace.exists():
                text = trace.read_text(encoding="utf-8", errors="replace")
                session = session_id_from_log(text)
                if session:
                    allure.add_parameter("session_id", session)
                allure.attach(step, "seagull.log", text)
            if console.exists():
                allure.attach(step, "console.log", console.read_text(encoding="utf-8", errors="replace"))


def find_seagull_log(work):
    """Seagull may add a timestamp to -log names unless files-no-timestamp is set."""
    exact = work / "seagull.log"
    if exact.exists():
        return exact
    stamped = sorted(work.glob("seagull.*.log"), key=lambda path: path.stat().st_mtime)
    return stamped[-1] if stamped else None


def seagull_failure(exit_code, console, trace, log, expected):
    """Prefer Seagull's own error lines; otherwise list which checkpoints were seen."""
    lines = []
    for path in (console, trace) if trace is not None else (console,):
        if path is None or not path.exists():
            continue
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            stripped = line.strip()
            if stripped and ("|E|" in stripped or stripped.startswith("E|")):
                lines.append(stripped)
    message = f"Seagull exited with code {exit_code}"
    if lines:
        return f"{message}: {' '.join(lines[-6:])}"
    if trace is None:
        return f"{message}: seagull.log was not created"
    if expected:
        seen = [marker for marker in expected if marker in log]
        missing = [marker for marker in expected if marker not in log]
        message += f": passed [{', '.join(seen) or 'none'}]; missing [{', '.join(missing) or 'none'}]"
    return message


def run_bulk(run, peer, document, results, secrets, deadline, seagull_timeout, links):
    """Bulk workbook: uses the same time budget as the Seagull templates (ATP_RUN_TIMEOUT_SECONDS)."""
    import ddrs_bulk  # imported here: needs openpyxl, which only bulk runs require

    try:
        return ddrs_bulk.execute(run, peer, document, results, secrets, deadline, seagull_timeout, links)
    except Exception as error:
        return [broken_run(run, results, secrets, str(error) or type(error).__name__)]


def budget_exhausted(action):
    """Message for a step skipped because ATP_RUN_TIMEOUT_SECONDS ran out, with the way to raise it."""
    return (
        f"{action}: the ATP_RUN_TIMEOUT_SECONDS budget is used up. "
        "To raise it, set a larger value and run again: "
        "for a local run, set the ATP_RUN_TIMEOUT_SECONDS environment variable before starting "
        "(default 1800 s); "
        "in the container, set ATP_RUN_TIMEOUT_SECONDS in app-chart/values.yaml or in EXTRA_VARS "
        "(default 420 s)."
    )


def broken_run(run, results, secrets, message):
    """A scenario that did not run: a missing file, or the time budget was used up."""
    allure = ddrs_allure.AllureResult(results, run, secrets)
    allure.finish_step(0, "broken", message)
    allure.finish("broken", message)
    print(f"BROKEN {allure.redact(run.label)}: {allure.redact(message)}", file=sys.stderr)
    return "broken"


def exit_code(statuses):
    if "broken" in statuses:
        return 2
    return 1 if "failed" in statuses else 0


def run(results_dir=None):
    results = None
    secrets = []
    try:
        work_text = os.environ.get("TMP_DIR") or ""
        if not work_text:
            raise ValueError("TMP_DIR is not set; set it to the runner work directory")
        work = Path(work_text)
        results = Path(results_dir or os.environ.get("ALLURE_RESULTS_DIR") or work / "allure-results")
        results.mkdir(parents=True, exist_ok=True)
        environment_file = work / ddrs_environment.ENVIRONMENT_FILE
        runs = ddrs_contract.resolve_runs(
            Path(os.environ.get("PROJECT_DIR") or work),
            ddrs_contract.parse_selection(os.environ.get("TEST_PARAMS", "")),
            os.environ,
        )
        budget = positive_int("ATP_RUN_TIMEOUT_SECONDS", 420)
        seagull_timeout = positive_int("SEAGULL_TIMEOUT_SECONDS", 120, 600)
        document = ddrs_environment.load(environment_file)
        peer = peer_values(document)
        secrets = ddrs_environment.secrets(document) if document is not None else []
    except Exception as error:
        message = str(error) or type(error).__name__
        if results is None:
            results = Path(results_dir or os.environ.get("ALLURE_RESULTS_DIR") or "allure-results")
        ddrs_allure.broken_result(results, message, secrets)
        print(f"BROKEN: {message}", file=sys.stderr)
        return 2

    deadline = time.monotonic() + budget
    statuses = []
    links = {}  # report links shown in the Allure Environment block
    links.update(ddrs_version.environment_rows(Path(os.environ.get("PROJECT_DIR") or work)))
    for scenario in runs:
        if scenario.error:
            statuses.append(broken_run(scenario, results, secrets, scenario.error))
        elif scenario.bulk:
            statuses.extend(run_bulk(scenario, peer, document, results, secrets, deadline, seagull_timeout, links))
        elif time.monotonic() >= deadline:
            statuses.append(
                broken_run(
                    scenario, results, secrets, budget_exhausted("not started: earlier scenarios used the budget")
                )
            )
        else:
            statuses.append(execute_run(scenario, peer, environment_file, results, secrets, seagull_timeout))
    ddrs_allure.write_metadata(results, links, secrets)
    if not list(results.glob("*-result.json")):
        ddrs_allure.broken_result(results, "No Allure results were produced", secrets)
        return 2
    return exit_code(statuses)


if __name__ == "__main__":

    def interrupted(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupted)
    try:
        code = run()
    except KeyboardInterrupt:
        results_dir = Path(os.environ.get("ALLURE_RESULTS_DIR") or "/results/allure-results")
        ddrs_allure.broken_result(results_dir, "Runner interrupted by SIGTERM")
        code = 2
    sys.exit(code)
