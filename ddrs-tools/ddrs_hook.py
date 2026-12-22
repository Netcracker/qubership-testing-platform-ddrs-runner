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

"""Child process that runs one scenario's optional params.py.

    ddrs_hook.py --folder DIR --params FILE --environment FILE --output FILE
                 [--parameters FILE] [--search-dir DIR ...]

params.py defines build(ctx) and returns a dict of UPPER_CASE template parameters.
Evidence for the report is added with ctx.attach(). The engine starts this process with a
minimal environment, so the hook does not inherit the runner's storage or Git credentials.
"""

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

import ddrs_environment

PARAMETER_NAME = re.compile(r"[A-Z][A-Z0-9_]*")


class Context:
    def __init__(self, folder, environment, parameters_path=None, search_dirs=None):
        self.folder = Path(folder)
        self.environment = environment
        self.attachments = []
        self.search_dirs = [Path(path) for path in (search_dirs or [folder])]
        self.parameters = _read_object(Path(parameters_path)) if parameters_path else {}

    def read(self, name):
        """Read a file from the scenario folder, then from the shared-ddrs folders.

        Traversal and symbolic links are rejected: the resolved file must stay inside the folder searched.
        """
        for directory in self.search_dirs:
            base = directory.resolve()
            path = (base / name).resolve()
            if path.is_relative_to(base) and path.is_file():
                return path.read_text(encoding="utf-8")
        raise ValueError(f"Hook file not found in scenario or shared-ddrs folders: {name}")

    def connection(self, system, connection_type):
        return ddrs_environment.connection(self.environment, system, connection_type)

    def attach(self, name, text, content_type="text/plain", suffix="txt"):
        self.attachments.append({"name": name, "text": text, "type": content_type, "suffix": suffix})


def _read_object(path):
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as error:
        raise ValueError(f"{path.name} is not valid JSON: {error}") from error
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} must contain a JSON object")
    return data


def _load_hook(path):
    spec = importlib.util.spec_from_file_location("ddrs_scope_hook", path)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))
    spec.loader.exec_module(module)
    return module


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", required=True, type=Path)
    parser.add_argument("--params", required=True, type=Path)
    parser.add_argument("--parameters", type=Path)
    parser.add_argument("--search-dir", dest="search_dirs", action="append", type=Path)
    parser.add_argument("--environment", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        context = Context(
            args.folder,
            ddrs_environment.load(args.environment),
            parameters_path=args.parameters,
            search_dirs=args.search_dirs,
        )
        hook = _load_hook(args.params)
        if not callable(getattr(hook, "build", None)):
            raise ValueError("params.py must define build(ctx)")
        parameters = hook.build(context)
        if not isinstance(parameters, dict):
            raise ValueError("build(ctx) must return a dict")
        for key, value in parameters.items():
            if not isinstance(key, str) or not PARAMETER_NAME.fullmatch(key) or type(value) not in (str, int):
                raise ValueError(f"build(ctx) returned an invalid parameter: {key!r}")
        args.output.write_text(
            json.dumps({"parameters": parameters, "attachments": context.attachments}), encoding="utf-8"
        )
    # The engine reports the last line as the broken message.
    except Exception as error:  # pylint: disable=broad-exception-caught
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
