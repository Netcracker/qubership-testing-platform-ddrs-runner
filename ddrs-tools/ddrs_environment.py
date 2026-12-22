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

"""The single environment document accepted by the DDRS runner.

scripts/render-environment-configuration.sh renders the test repository template
environment-configuration/environment-configuration-template.json into
$TMP_DIR/environment-configuration.json. This module reads that file and nothing else.
"""

import json
import re
from pathlib import Path

ENVIRONMENT_FILE = "environment-configuration.json"
UNRESOLVED = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
SECRET_KEY = re.compile(r"password|token|secret", re.IGNORECASE)


def render(text, environ):
    """Replace ${NAME} with the value of NAME, by the rule of scripts/render-environment-configuration.sh.

    Unlike the shell script, which keeps the placeholder and fails later, this raises at once and names
    every variable that is not set. A value set to the empty string counts as set.
    """
    missing = []

    def substitute(match):
        name = match.group(1)
        if name in environ:
            return str(environ[name])
        missing.append(name)
        return match.group(0)

    rendered = UNRESOLVED.sub(substitute, text)
    if missing:
        raise ValueError("Environment variables are not set: " + ", ".join(sorted(set(missing))))
    return rendered


def load(path):
    path = Path(path)
    if not path.is_file():
        raise ValueError(
            "Rendered environment configuration is missing; add "
            "environment-configuration/environment-configuration-template.json "
            "to the test repository"
        )
    text = path.read_text(encoding="utf-8-sig")
    unresolved = sorted(set(UNRESOLVED.findall(text)))
    if unresolved:
        raise ValueError("Environment variables are not set: " + ", ".join(unresolved))
    try:
        document = json.loads(text)
    except ValueError as error:
        raise ValueError(
            "Rendered environment configuration is not valid JSON; check values containing quotes or backslashes"
        ) from error
    if not isinstance(document, dict) or not isinstance(document.get("systems"), list):
        raise ValueError("Environment configuration must contain a systems array")
    return document


def secrets(document):
    """Every password, token or secret value, so reports can redact them."""
    found = set()

    def walk(node, key=""):
        if isinstance(node, dict):
            for name, value in node.items():
                walk(value, name)
        elif isinstance(node, list):
            for value in node:
                walk(value, key)
        elif isinstance(node, (str, int)) and key and SECRET_KEY.search(key) and str(node):
            found.add(str(node))

    walk(document)
    return sorted(found)


def connection(document, system_name, connection_type):
    systems = [item[system_name] for item in document["systems"] if isinstance(item, dict) and system_name in item]
    if len(systems) == 0:
        raise ValueError(
            f"No environment system found in environment-configuration file, please add system with name: {system_name}"
        )
    if len(systems) > 1:
        raise ValueError(
            f"Found several environment systems for {system_name}. "
            "Please specify only one system in environment-configuration file."
        )
    if not isinstance(systems[0], dict):
        raise ValueError(
            f"The environment system {system_name} must be a JSON object; "
            "please correct it in environment-configuration file."
        )
    connections = systems[0].get("connections")
    if not isinstance(connections, list):
        raise ValueError(
            f"Missing connections in environment-configuration file, please add connections for {system_name}"
        )
    matches = [item[connection_type] for item in connections if isinstance(item, dict) and connection_type in item]
    if len(matches) != 1 or not isinstance(matches[0], dict):
        raise ValueError(f"Expected exactly one {system_name}.{connection_type} connection")
    return matches[0]


def required(settings, field):
    value = settings.get(field)
    if value is None or not str(value).strip() or "${" in str(value):
        raise ValueError(f"Missing or unresolved connection parameter: {field}")
    return str(value).strip()
