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

"""TEST_PARAMS selection and scenario discovery inside the cloned test repository.

A scope is a folder that holds scenario.xml.tpl. A test is any <name>.xml.tpl in a folder.
Names are repo-relative folder paths, for example lte-smoke or scenarios/smoke/lte-forward.

For each scenario, files are looked up in this order, first match wins (whole file, no merging):
    1. DDRS_CONFIG, DDRS_DICTIONARY, DDRS_PARAMS, DDRS_PARAMETERS (repo-relative override)
    2. the scenario's own folder
    3. shared-ddrs/ beside it, then shared-ddrs/ in each higher folder up to the repo root

config.xml.tpl and dictionary.xml are required. params.py and parameters.json are optional.
A missing required file makes only that scenario broken. Malformed selections and unsafe
paths (traversal, absolute paths, backslashes, symbolic links) fail the whole run.

Bulk scope (workbooks): the workbook is one test. Its profile is ddrs-profile.json from the shared-ddrs
chain. Its families are every <shared-ddrs>/bulk folder of the same chain (Bulk.families, nearest first);
the family catalog itself is read by ddrs_families.load_catalog, not here.
"""

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ALL = "all"
CONFIG_TEMPLATE = "config.xml.tpl"
DICTIONARY = "dictionary.xml"
PARAMS_FILE = "params.py"
PARAMETERS_FILE = "parameters.json"
SCENARIO_TEMPLATE = "scenario.xml.tpl"
SCENARIO_SUFFIX = ".xml.tpl"
SHARED_DIR = "shared-ddrs"
# Generated layout: config/, dictionary/, scenario/ (steps NN-*.client.xml) inside one scope folder.
NEW_CONFIG = "config/conf.client.xml"
NEW_DICTIONARY = "dictionary/diameter-dictionary.xml"
NEW_SCENARIO_DIR = "scenario"
NEW_CSV = "external-data.csv"
NEW_STEP = re.compile(r"\d+-.+\.client\.xml")
# Reserved too: the generated layout folders must never be discovered as scenario folders.
RESERVED_DIRS = {"environment-configuration", SHARED_DIR, "config", "dictionary", NEW_SCENARIO_DIR}
# Bulk scope: a folder with *.xlsx and no scenario.xml.tpl. One workbook is one test (Allure suite).
WORKBOOK_SUFFIX = ".xlsx"
WORKBOOK_LOCK_PREFIX = "~$"  # Excel's lock files are not workbooks
PROFILE_FILE = "ddrs-profile.json"


class RunError(ValueError):
    """One scenario cannot run because a file is missing. Other scenarios still run."""


@dataclass(frozen=True)
class Run:
    folder: str  # repo-relative folder, for example scenarios/smoke/lte-forward
    scenario: Path
    config: Path | None
    dictionary: Path | None
    params: Path | None
    parameters: Path | None
    search: tuple = ()  # scenario folder first, then existing shared-ddrs folders, nearest first
    error: str | None = None  # set when this scenario cannot run
    # Generated layout only: one (client xml, template or None, values or None) per step, in order.
    steps: tuple = ()
    csv: Path | None = None  # external-data.csv beside the steps, if the folder has one
    bulk: "Bulk | None" = None  # set for xlsx workbooks; no Seagull template is rendered by the contract

    @property
    def label(self):
        if self.steps:
            return self.folder
        return f"{self.folder}/{self.scenario.name}"


@dataclass(frozen=True)
class Bulk:
    workbook: Path  # schema v2 workbook from the test repository
    profile: Path  # ddrs-profile.json found through the shared-ddrs chain
    families: tuple = ()  # <shared-ddrs>/bulk folders that exist, nearest first (ddrs_families.load_catalog)


def parse_selection(raw):
    """Return a list of (type, name) pairs. Names are comma-split; 'all' stands alone."""
    text = (raw or "").strip()
    if len(text) >= 2 and text[0] == text[-1] == "'":
        text = text[1:-1].strip()
    if text in ("", "{}"):
        raise ValueError('TEST_PARAMS is empty; expected {"execution_list":[{"type":"scope","name":"lte-smoke"}]}')
    try:
        data = json.loads(text)
    except ValueError as error:
        raise ValueError(f"TEST_PARAMS is not valid JSON: {error}") from error
    items = data.get("execution_list") if isinstance(data, dict) else None
    if not isinstance(items, list) or not items:
        raise ValueError("TEST_PARAMS must contain a non-empty execution_list")
    selections = []
    for item in items:
        if not isinstance(item, dict) or item.get("type") not in ("scope", "test"):
            raise ValueError("Each execution_list item needs type 'scope' or 'test'")
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Each execution_list item needs a non-empty name")
        if name.strip() == ALL:
            selections.append((item["type"], ALL))
            continue
        parts = [part.strip() for part in name.split(",")]
        if ALL in parts or any(not part for part in parts):
            raise ValueError("'all' must be the only name in its item, and names must not be empty")
        selections.extend((item["type"], part) for part in parts)
    return selections


def resolve_runs(root, selections, environ):
    """Validate syntax and paths before any Seagull process starts.

    Missing files do not raise: the affected Run carries an `error` and the others still run.
    Duplicates are dropped.
    """
    root = Path(root).resolve()
    config_override = (environ.get("DDRS_CONFIG") or "").strip()
    if config_override and not config_override.endswith(".tpl"):
        raise ValueError("DDRS_CONFIG must point to a .tpl template")
    overrides = {
        "config": config_override,
        "dictionary": (environ.get("DDRS_DICTIONARY") or "").strip(),
        "params": (environ.get("DDRS_PARAMS") or "").strip(),
        "parameters": (environ.get("DDRS_PARAMETERS") or "").strip(),
        "profile": (environ.get("DDRS_PROFILE") or "").strip(),
    }
    runs, seen = [], set()
    for kind, name in selections:
        for folder, scenario_relative in _plan(root, kind, name):
            try:
                run = _run(root, folder, scenario_relative, overrides, kind)
            except RunError as error:
                run = Run(folder, root / scenario_relative, None, None, None, None, (), str(error))
            if run.label not in seen:
                seen.add(run.label)
                runs.append(run)
    if not runs:
        raise ValueError("Selection matched no scenario templates")
    return runs


def _plan(root, kind, name):
    """Return (folder, scenario path) pairs for one selection. Syntax errors raise here."""
    if name == ALL:
        return _discover(root, kind)
    if kind == "scope" and name.endswith(WORKBOOK_SUFFIX):
        # A scope may name one workbook directly ("<folder>/<workbook>.xlsx"): it runs as one test.
        folder, _, _ = name.rpartition("/")
        if not folder:
            raise ValueError(f"Workbook must be inside a folder: {name}")
        _check_folder(folder)
        return [(folder, name)]
    if kind == "scope":
        _check_folder(name)
        if not _is_file(root / name / SCENARIO_TEMPLATE):
            workbooks = _workbook_names(root / name)
            if workbooks:
                return [(name, f"{name}/{workbook}") for workbook in workbooks]
        return [(name, f"{name}/{SCENARIO_TEMPLATE}")]
    folder, separator, file = name.rpartition("/")
    if file.endswith(WORKBOOK_SUFFIX) and separator and folder:
        _check_folder(folder)
        return [(folder, name)]
    if not separator or not folder or not file.endswith(SCENARIO_SUFFIX) or file == CONFIG_TEMPLATE:
        raise ValueError(f"Test name must be '<folder>/<scenario>.xml.tpl' or '<folder>/<workbook>.xlsx': {name}")
    _check_folder(folder)
    return [(folder, name)]


def _check_folder(folder):
    if any(part in RESERVED_DIRS or part.startswith(".") for part in folder.split("/")):
        raise ValueError(f"Reserved or hidden folder cannot hold scenarios: {folder}")


def _discover(root, kind):
    """Walk the whole tree. Skips hidden folders, reserved folders and symbolic links."""
    found = []

    def walk(directory, relative):
        for child in sorted(directory.iterdir(), key=lambda path: path.name):
            if child.is_symlink() or not child.is_dir():
                continue
            if child.name.startswith(".") or child.name in RESERVED_DIRS:
                continue
            folder = f"{relative}/{child.name}" if relative else child.name
            generated = not _is_file(child / SCENARIO_TEMPLATE) and bool(_new_steps(child))
            if generated:
                # A generated-layout folder is one scope; its steps are not separate tests.
                if kind == "scope":
                    found.append((folder, f"{folder}/{SCENARIO_TEMPLATE}"))
                continue
            if kind == "scope":
                if _is_file(child / SCENARIO_TEMPLATE):
                    found.append((folder, f"{folder}/{SCENARIO_TEMPLATE}"))
                else:
                    found.extend((folder, f"{folder}/{name}") for name in _workbook_names(child))
            else:
                for path in sorted(child.iterdir(), key=lambda item: item.name):
                    if (
                        (_is_file(path) and path.name.endswith(SCENARIO_SUFFIX) and path.name != CONFIG_TEMPLATE)
                        or _is_file(path)
                        and _is_workbook(path.name)
                    ):
                        found.append((folder, f"{folder}/{path.name}"))
            walk(child, folder)

    walk(root, "")
    return found


def _new_steps(directory):
    """Steps of a generated-layout folder in step-number order: (client xml, template, values).

    A step may come with NN-*.client.xml.tpl and NN-*.client.xml.values; then the template is rendered.
    Returns [] when the folder is not in the generated layout.
    """
    scenario_dir = directory / NEW_SCENARIO_DIR
    if scenario_dir.is_symlink() or not scenario_dir.is_dir():
        return []
    steps = []
    # Sort on the leading number when the file names carry one, so unpadded numbers keep the
    # declared order (2- runs before 10-); plain names sort by name as before.
    for path in sorted(scenario_dir.iterdir(), key=_step_order):
        if not _is_file(path) or not NEW_STEP.fullmatch(path.name):
            continue
        template = scenario_dir / (path.name + ".tpl")
        values = scenario_dir / (path.name + ".values")
        has_template = _is_file(template)
        steps.append((path, template if has_template else None, values if has_template and _is_file(values) else None))
    return steps


def _step_order(item):
    """Files sort on their leading number, so 2- runs before 10- even unpadded; plain names follow."""
    match = re.match(r"(\d+)-", item.name)
    return (int(match.group(1)) if match else sys.maxsize, item.name)


def _checked(root, path):
    """Re-validate a discovered path through the same rules as every other repository path."""
    return None if path is None else _safe_path(root, path.relative_to(root).as_posix())


def _new_format_run(root, folder):
    directory = _safe_path(root, folder)
    steps = _new_steps(directory)
    config = _safe_path(root, f"{folder}/{NEW_CONFIG}")
    dictionary = _safe_path(root, f"{folder}/{NEW_DICTIONARY}")
    if not _is_file(config):
        raise RunError(f"Config not found: {folder}/{NEW_CONFIG}")
    if not _is_file(dictionary):
        raise RunError(f"Dictionary not found: {folder}/{NEW_DICTIONARY}")
    csv = _safe_path(root, f"{folder}/{NEW_SCENARIO_DIR}/{NEW_CSV}")
    return Run(
        folder=folder,
        scenario=directory,
        config=config,
        dictionary=dictionary,
        params=None,
        parameters=None,
        steps=tuple(
            (_checked(root, client), _checked(root, template), _checked(root, values))
            for client, template, values in steps
        ),
        csv=csv if _is_file(csv) else None,
    )


def _workbook_names(directory):
    """Workbook file names directly inside directory (no recursion, no lock files, no symbolic links)."""
    if not directory.is_dir() or directory.is_symlink():
        return []
    return [
        path.name
        for path in sorted(directory.iterdir(), key=lambda item: item.name)
        if _is_workbook(path.name) and _is_file(path)
    ]


def _is_workbook(name):
    return name.endswith(WORKBOOK_SUFFIX) and not name.startswith(WORKBOOK_LOCK_PREFIX)


def _bulk_run(root, folder, relative, overrides):
    """One workbook: the bulk pipeline reads it, the profile comes from the shared-ddrs chain."""
    workbook = _safe_path(root, relative)
    if not _is_file(workbook):
        raise RunError(f"Workbook not found: {relative}")
    profile = _pick(root, folder, PROFILE_FILE, overrides["profile"], "Bulk profile", required=True)
    # Families are the shared-ddrs/bulk folders of the chain, nearest first. Their absence is reported by load_catalog.
    families = tuple(
        path for path in (_safe_path(root, f"{name}/bulk") for name in _search_names(folder)[1:]) if path.is_dir()
    )
    return Run(
        folder=folder,
        scenario=workbook,
        config=None,
        dictionary=None,
        params=None,
        parameters=None,
        bulk=Bulk(workbook=workbook, profile=profile, families=families),
    )


def _run(root, folder, scenario_relative, overrides, kind):
    if scenario_relative.endswith(WORKBOOK_SUFFIX):
        return _bulk_run(root, folder, scenario_relative, overrides)
    scenario = _safe_path(root, scenario_relative)
    if not _is_file(scenario):
        if kind == "scope" and _new_steps(_safe_path(root, folder)):
            return _new_format_run(root, folder)
        raise RunError(f"Scenario template not found: {scenario_relative}")
    search = tuple(path for path in (_safe_path(root, name) for name in _search_names(folder)) if path.is_dir())
    return Run(
        folder=folder,
        scenario=scenario,
        config=_pick(root, folder, CONFIG_TEMPLATE, overrides["config"], "Config template", required=True),
        dictionary=_pick(root, folder, DICTIONARY, overrides["dictionary"], "Dictionary", required=True),
        params=_pick(root, folder, PARAMS_FILE, overrides["params"], "Params hook", required=False),
        parameters=_pick(root, folder, PARAMETERS_FILE, overrides["parameters"], "Parameters", required=False),
        search=search,
    )


def _search_names(folder):
    """Repo-relative folders searched for shared files: the scenario folder, then shared-ddrs nearest first."""
    parts = folder.split("/")
    names = [folder]
    for depth in range(len(parts) - 1, -1, -1):
        prefix = "/".join(parts[:depth])
        names.append(f"{prefix}/{SHARED_DIR}" if prefix else SHARED_DIR)
    return names


def _pick(root, folder, name, override, label, required):
    if override:
        path = _safe_path(root, override)
        if not _is_file(path):
            raise RunError(f"{label} not found: {override}")
        return path
    checked = []
    for directory in _search_names(folder):
        relative = f"{directory}/{name}"
        path = _safe_path(root, relative)
        if _is_file(path):
            return path
        checked.append(relative)
    if required:
        raise RunError(f"{label} not found; checked: {', '.join(checked)}")
    return None


def _is_file(path):
    return path.is_file()


def _safe_path(root, relative):
    """Reject absolute paths, '..', backslashes, drive letters and symbolic links."""
    if not relative or relative.startswith("/") or "\\" in relative or re.match(r"^[A-Za-z]:", relative):
        raise ValueError(f"Invalid repository path: {relative!r}")
    parts = relative.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"Invalid repository path: {relative!r}")
    current = root
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"Symbolic links are not allowed: {relative!r}")
    if not current.resolve().is_relative_to(root):
        raise ValueError(f"Path escapes the test repository: {relative!r}")
    return current
