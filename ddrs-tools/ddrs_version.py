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

"""Version of the DDRS runner code, and the version recorded in a ddrs.pyz build.

VERSION is bumped with the runner. scripts/build_pyz.py reads it from this file and writes it into
ddrs_build.json inside the archive. The Allure Environment block gets both values, and a warning is
printed when the test repository's tools/ddrs/ddrs.pyz was built from another version.
"""

import json
import sys
import zipfile
from pathlib import Path

VERSION = "0.3.0-draft"
BUILD_FILE = "ddrs_build.json"
PYZ_PATH = Path("tools", "ddrs", "ddrs.pyz")  # relative to the test repository


def pyz_version(path):
    """Version recorded in a ddrs.pyz build, or None when the file is not one."""
    try:
        with zipfile.ZipFile(path) as archive:
            build = json.loads(archive.read(BUILD_FILE).decode("utf-8"))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return None
    version = build.get("version") if isinstance(build, dict) else None
    return version if isinstance(version, str) else None


def environment_rows(project):
    """Allure Environment rows for the runner version and, when present, the test repository's ddrs.pyz."""
    rows = {"DDRS_Runner_Version": VERSION}
    pyz = Path(project) / PYZ_PATH
    if pyz.is_file():
        version = pyz_version(pyz) or "unknown"
        rows["DDRS_Pyz_Version"] = version
        if version != VERSION:
            print(f"WARNING: {pyz} is version {version}, the runner is {VERSION}; rebuild ddrs.pyz",
                  file=sys.stderr)
    return rows
