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

"""Render Seagull templates with generic runner rules.

Test-specific rules (value ranges, subscriber format, call sequences) belong in the test
repository, in the scope's params.py or in its own tests.
"""

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

TOKEN = re.compile(r"@@([A-Z][A-Z0-9_]*)@@")
PARAMETER_NAME = re.compile(r"[A-Z][A-Z0-9_]*")
EMPTY_DESTINATION_HOST = re.compile(r'^[ \t]*<avp name="Destination-Host" value=""></avp>[ \t]*\n', re.MULTILINE)
CHECKPOINT_PREFIX = "DDRS_"


@dataclass
class Rendered:
    files: dict  # Seagull file name -> bytes
    checkpoints: Counter  # DDRS_* marker -> expected count in scenario.xml
    tokens: set  # tokens used by config and scenario templates


def check_values(values):
    checked = {}
    for key, value in values.items():
        if not PARAMETER_NAME.fullmatch(key):
            raise ValueError(f"Parameter name must be UPPER_CASE: {key}")
        if type(value) not in (str, int):
            raise ValueError(f"{key} must be a string or integer")
        text = str(value)
        if any(ord(char) < 32 for char in text) or "@@" in text or "$(" in text:
            raise ValueError(f"{key} contains control characters or template syntax")
        checked[key] = text
    return checked


def tokens(text):
    return set(TOKEN.findall(text))


def render_template(name, text, values):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    missing = sorted(tokens(text) - set(values))
    if missing:
        raise ValueError(f"Unresolved template parameter in {name}: {', '.join(missing)}")
    rendered = TOKEN.sub(lambda match: escape(values[match.group(1)], {'"': "&quot;", "'": "&apos;"}), text)
    if not values.get("DESTINATION_HOST"):
        # Legacy rule kept from the LTE cassette: an empty Destination-Host AVP is omitted.
        rendered = EMPTY_DESTINATION_HOST.sub("", rendered)
    return _finish(name, rendered)


def render_xml(name, data):
    return _finish(name, data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n"))


def _finish(name, text):
    if not text.endswith("\n"):
        text += "\n"
    if "'" in text.splitlines()[0]:
        # Seagull's lexer rejects single quotes in the XML declaration.
        raise ValueError(f"{name} XML declaration must use double quotes")
    ET.fromstring(text)
    return text.encode("utf-8")


def checkpoints(root):
    counts = Counter()
    for log in root.iter("log"):
        words = (log.get("format") or "").split()
        if words and words[0].startswith(CHECKPOINT_PREFIX):
            counts[words[0]] += 1
    return counts


def render_scope(config_path, scenario_path, dictionary_path, values):
    values = check_values(values)
    # utf-8-sig, like the family template readers: a user-supplied template saved with a BOM must
    # not fail as "XML or text declaration not at start of entity".
    config_text = Path(config_path).read_text(encoding="utf-8-sig")
    scenario_text = Path(scenario_path).read_text(encoding="utf-8-sig")
    files = {
        "config.xml": render_template("config.xml.tpl", config_text, values),
        "scenario.xml": render_template("scenario.xml.tpl", scenario_text, values),
        "dictionary.xml": render_xml("dictionary.xml", Path(dictionary_path).read_bytes()),
    }
    scenario_root = ET.fromstring(files["scenario.xml"])
    return Rendered(
        files=files, checkpoints=checkpoints(scenario_root), tokens=tokens(config_text) | tokens(scenario_text)
    )


def read_values_file(path):
    """NAME=value lines; blank lines and lines starting with # are skipped."""
    values = {}
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        key, separator, value = text.partition("=")
        if not separator:
            raise ValueError(f"{Path(path).name} line {number} must be NAME=value")
        values[key.strip()] = value.strip()
    return values


def patch_config(text, host, port, has_csv):
    """Point a generated client config at the runner's OCS and at files of the temporary directory.

    Only the peer address, the statistics file and the external data file change. Origin and
    Destination AVPs in the scenario stay as they were generated. host is rejected when it cannot be
    written into the XML attribute; port must be an integer.
    """
    if not host or re.search(r'[\s;"<>&]', host):
        raise ValueError("ddrs.DIAMETER host cannot be written as a Seagull dest")
    try:
        port = int(str(port))
    except ValueError:
        raise ValueError(f"ddrs.DIAMETER port {port!r} cannot be written as a Seagull dest") from None
    dest = f"mode=client;dest={host}:{port}"
    # A function replacement takes the attribute value literally, so no backslash or \g sequence in
    # host or port is read as a replacement template.
    text, count = re.subn(r'open-args="mode=client;dest=[^"]*"', lambda match: f'open-args="{dest}"', text)
    if count != 1:
        raise ValueError("Client config must define exactly one open-args with mode=client;dest")
    text = re.sub(r'(name="log-stat-file" value=")[^"]*"', r'\g<1>client-stat.csv"', text)
    text, external = re.subn(r'(name="external-data-file" value=")[^"]*"', r'\g<1>external-data.csv"', text)
    if external and not has_csv:
        raise ValueError("Client config reads external-data.csv, but the folder has no scenario/external-data.csv")
    return text


def render_step(
    config_path, dictionary_path, scenario_path, endpoint, template_path=None, values_path=None, csv_path=None
):
    """One step of the generated layout, ready to be written as config.xml, scenario.xml and dictionary.xml.

    With template_path, the scenario is rendered from it with the NAME=value pairs of values_path.
    endpoint holds OCS_HOST and OCS_PORT from the runner environment.
    """
    config_text = Path(config_path).read_bytes().decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    if template_path:
        values = check_values(read_values_file(values_path) if values_path else {})
        scenario = render_template(
            Path(template_path).name,
            Path(template_path).read_bytes().decode("utf-8").replace("\r\n", "\n").replace("\r", "\n"),
            values,
        )
    else:
        scenario = render_xml(Path(scenario_path).name, Path(scenario_path).read_bytes())
    files = {
        "config.xml": _finish(
            "config.xml", patch_config(config_text, endpoint["OCS_HOST"], endpoint["OCS_PORT"], csv_path is not None)
        ),
        "scenario.xml": scenario,
        "dictionary.xml": render_xml("dictionary.xml", Path(dictionary_path).read_bytes()),
    }
    if csv_path:
        files["external-data.csv"] = Path(csv_path).read_bytes()
    return Rendered(files=files, checkpoints=checkpoints(ET.fromstring(scenario)), tokens=set())
