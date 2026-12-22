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

"""Allure result files. One result per scenario, all written to one results directory."""

import hashlib
import json
import os
import re
import shutil
import socket
import time
import uuid
from pathlib import Path

# A secret is only redacted when it stands alone as a token. It must not be glued to
# word characters or to a domain/path continuation, so a password such as "qubership"
# leaves "cube.qubership.org" and "/u02/qubership/cube" readable.
_TOKEN_BEFORE = r"(?<![\w./@-])"
_TOKEN_AFTER = r"(?![\w/-]|\.\w)"


def redact_text(text, secrets):
    values = sorted({value for value in secrets if value}, key=len, reverse=True)
    if not values or not text:
        return text
    alternatives = "|".join(re.escape(value) for value in values)
    return re.sub(_TOKEN_BEFORE + "(?:" + alternatives + ")" + _TOKEN_AFTER, "[REDACTED]", text)


STEP_NAMES = ("Step 1: Resolve parameters and render templates", "Step 2: Run Seagull session")


DEBUG_ENV = "DEBUG_DDRS_MODE"


def debug_mode():
    """DEBUG_DDRS_MODE=true keeps the attachments of every case. Otherwise a passed case has none."""
    return os.environ.get(DEBUG_ENV, "false").strip().lower() == "true"


def now():
    return time.time_ns() // 1_000_000


def _sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


class AllureResult:
    def __init__(self, directory, run, secrets=(), step_names=None, case=None):
        """case: one result per bulk workbook row, a dict with "id" and "name"."""
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.secrets = sorted({value for value in secrets if value}, key=len, reverse=True)
        environment = os.environ.get("ENVIRONMENT_NAME", "undefined")
        stem = run.scenario.name.removesuffix(".xml.tpl")
        name = run.label
        if case is not None:
            name = f"{run.folder} / {case['name']}"
            stem = case["id"]
        # The test repository supplies name, id and folder (workbook row name, scenario file name),
        # so a secret can reach them. They are redacted on the way in: the final pass over the
        # serialized JSON in finish() cannot match a secret that json escaping has transformed.
        folder = self.redact(run.folder)
        stem = self.redact(stem)
        name = self.redact(name)
        step_labels = [self.redact(name) for name in (step_names or STEP_NAMES)]
        self.result = {
            "uuid": str(uuid.uuid4()),
            "name": name,
            "fullName": f"ddrs.{folder.replace('/', '.')}.{stem}",
            "testCaseId": _sha(name),
            "historyId": _sha(name + ":" + environment),
            "start": now(),
            "stage": "running",
            "status": "broken",
            "attachments": [],
            "parameters": [],
            "labels": [
                {"name": label, "value": value}
                for label, value in [
                    ("parentSuite", "DDRS"),
                    ("suite", folder),
                    ("subSuite", stem),
                    ("framework", "seagull"),
                    ("language", "python"),
                    ("severity", "critical"),
                    ("host", socket.gethostname()),
                    ("thread", str(os.getpid())),
                    ("tag", folder),
                ]
                if case is None or label != "subSuite"
            ],  # script cases sit directly under the folder suite
            "steps": [
                {"name": name, "status": "skipped", "stage": "pending", "attachments": []} for name in step_labels
            ],
        }

    def redact(self, value):
        return redact_text(value, self.secrets)

    def add_parameter(self, name, value):
        self.result["parameters"].append({"name": name, "value": self.redact(str(value))})

    def start_step(self, index):
        self.result["steps"][index].update(start=now(), stage="running")

    def finish_step(self, index, status, message=None):
        step = self.result["steps"][index]
        step.update(stop=now(), stage="finished", status=status)
        if message:
            step["statusDetails"] = {"message": self.redact(message)}

    def _attachments(self, index):
        """index None means a test-level attachment."""
        return self.result["attachments"] if index is None else self.result["steps"][index]["attachments"]

    def attach(self, index, name, text, content_type="text/plain", suffix="txt"):
        self.attach_bytes(index, name, self.redact(text).encode("utf-8"), content_type, suffix)

    def attach_test(self, name, text, content_type="text/plain", suffix="txt"):
        self.attach(None, name, text, content_type, suffix)

    def attach_bytes(self, index, name, data, content_type, suffix):
        """Binary attachments (for example the workbook) are copied as they are, without redaction."""
        source = f"{uuid.uuid4()}-attachment.{suffix}"
        (self.directory / source).write_bytes(data)
        self._attachments(index).append({"name": name, "source": source, "type": content_type})

    def _drop_attachments(self):
        """Remove the attachments of this case and their files (not written to the report)."""
        containers = [self.result["attachments"], *(step["attachments"] for step in self.result["steps"])]
        for container in containers:
            for item in container:
                (self.directory / item["source"]).unlink(missing_ok=True)
            container.clear()

    def finish(self, status, message=None):
        self.result.update(stop=now(), stage="finished", status=status)
        if status == "passed" and not debug_mode():
            self._drop_attachments()
        if message:
            self.result["statusDetails"] = {"message": self.redact(message)}
        for step in self.result["steps"]:
            if step["stage"] == "pending":
                step.update(stage="finished", status="skipped", start=now(), stop=now())
        path = self.directory / f"{self.result['uuid']}-result.json"
        # The final pass over the serialized JSON is a safety net: ensure_ascii=False keeps non-ASCII
        # text literal, so a secret that slipped through is still recognizable in the serialized form.
        path.write_text(self.redact(json.dumps(self.result, indent=2, ensure_ascii=False)), encoding="utf-8")
        return path


# Non-secret ddrs connection vars from environment-configuration-template.json (no passwords).
CONNECTION_ENV_KEYS = (
    "DDRS_ECA_HOST",
    "DDRS_ECA_PORT",
    "DDRS_ECA_USER",
    "DDRS_DESTINATION_HOST",
    "DDRS_DESTINATION_REALM",
    "DDRS_OCS_HOST",
    "DDRS_OCS_PORT",
)
VERSION_ENV_KEYS = ("DDRS_Runner_Version", "DDRS_Pyz_Version")


def write_metadata(directory, extra=None, secrets=()):
    """Environment and executor files, written once per run for the whole report.

    Order in Allure Environment: Report_* links (top), connection hosts, other extras / run meta,
    versions (bottom).
    extra: more Environment rows (for example report links to published files, runner versions).
    secrets: redacted from every Environment value; without them the values are written as they are.
    """
    directory = Path(directory)
    extra = dict(extra or {})
    versions = {key: extra.pop(key) for key in VERSION_ENV_KEYS if key in extra}
    reports = {key: extra.pop(key) for key in list(extra) if key.startswith("Report_")}
    environment = dict(reports)
    environment.update({key: os.environ.get(key, "") for key in CONNECTION_ENV_KEYS})
    environment.update(extra)
    environment.update(
        Environment=os.environ.get("ENVIRONMENT_NAME", "undefined"),
        Target_Environment=os.environ.get("TEST_ENVIRONMENT_NAME", ""),
        Test_Engine="Seagull",
        Test_Git_Branch=os.environ.get("ATP_TESTS_GIT_REPO_BRANCH", ""),
        ATP_Application_Version=os.environ.get("ATP_APPLICATION_VERSION", ""),
    )
    environment.update(versions)
    values = {key: redact_text(value, secrets) for key, value in environment.items()}
    (directory / "environment.properties").write_text(
        "\n".join(f"{key}={value.replace(chr(10), ' ').replace(chr(13), ' ')}" for key, value in values.items()) + "\n",
        encoding="utf-8",
    )
    executor = {
        "name": os.environ.get("TRIGGER_AUTHOR", "Atlas"),
        "type": "gitlab",
        "buildName": os.environ.get("BUILD_TAG", "DDRS scenarios"),
    }
    build_url = os.environ.get("CI_PIPELINE_URL") or os.environ.get("BUILD_URL")
    if build_url:
        executor["buildUrl"] = build_url
    (directory / "executor.json").write_text(json.dumps(executor), encoding="utf-8")


def broken_result(directory, message, secrets=()):
    """A setup failure that prevented any scenario from running."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    message = redact_text(message, secrets)
    stamp = now()
    result = {
        "uuid": str(uuid.uuid4()),
        "name": "DDRS runner setup",
        "fullName": "ddrs.runner.setup",
        "status": "broken",
        "stage": "finished",
        "start": stamp,
        "stop": stamp,
        "statusDetails": {"message": message},
        "labels": [{"name": "framework", "value": "seagull"}],
    }
    (directory / f"{result['uuid']}-result.json").write_text(json.dumps(result), encoding="utf-8")


def write_cases(run, results, secrets, cases, problem, log_text):
    """One Allure result per bulk workbook row."""
    for case in cases:
        steps = case["steps"] or [{"name": "Run case", "status": case["status"], "message": case["message"]}]
        allure = AllureResult(results, run, secrets, step_names=[step["name"] for step in steps], case=case)
        for key, value in case["parameters"].items():
            allure.add_parameter(key, value)
        for index, step in enumerate(steps):
            allure.start_step(index)
            allure.finish_step(index, step["status"], step["message"])
        names = [step["name"] for step in steps]
        for item in case["attachments"]:
            data = item["file"].read_bytes()
            # An attachment names its step and shows inside that step; without one it is a test-level attachment.
            index = names.index(item["step"]) if item.get("step") in names else None
            if item["type"].startswith("text/") or item["type"] == "application/json":
                allure.attach(index, item["name"], data.decode("utf-8", "replace"), item["type"], item["suffix"])
            else:
                allure.attach_bytes(index, item["name"], data, item["type"], item["suffix"])
        if problem is not None and log_text:
            allure.attach_test("script output (tail)", log_text)
        allure.finish(case["status"], case["message"])


def publish_workbook(run, results, workbook, links):
    """Copy a workbook to the report attachments and, when the report is stored in S3, add a link to it.

    The link goes to the Allure Environment block, not to a test case. Attachments live next to the
    results directory ($TMP_DIR/attachments), the place the upload monitor syncs to
    Report/<env>/<date>/<time>/attachments/.
    """
    name = f"{slug(Path(run.folder).name)}_{workbook.name}"
    target = results.parent / "attachments" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(workbook, target)
    url = _report_link(name)
    if url is not None and links is not None:
        stem = slug(f"Report_{Path(run.folder).name}_{workbook.stem}")
        links[stem] = url


def _report_link(name):
    """URL of an attachment in the report view, or None when the run is not stored (local run)."""
    base = os.environ.get("ATP_REPORT_VIEW_UI_URL", "")
    env_name = os.environ.get("ENVIRONMENT_NAME", "")
    date = os.environ.get("CURRENT_DATE", "")
    stamp = os.environ.get("CURRENT_TIME", "")
    if not all((base, env_name, date, stamp)):
        return None
    return f"{base.rstrip('/')}/Report/{env_name}/{date}/{stamp}/attachments/{name}"


def slug(text):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", text)
