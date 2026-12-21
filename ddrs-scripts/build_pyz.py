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

"""Build ddrs.pyz: the bulk pipeline of the runner as one zip file for developer machines.

    python ddrs-scripts/build_pyz.py [--out dist/ddrs.pyz] [--target <test-repo>]

Packs:
  - ddrs-tools/*.py (the runtime modules) with ddrs_cli.py as __main__;
  - openpyxl and et_xmlfile, copied from the Python that runs this script (vendored).

The bulk families (shared-ddrs/bulk) and their dictionaries are not packed: they belong to the test
repository and are read from it at run time (ddrs_families.load_catalog).

Writes ddrs_build.json: the version from ddrs-tools/ddrs_version.py, a sha256 over every packed file, and
the vendored versions. --target copies the result to <test-repo>/tools/ddrs/ddrs.pyz.
The interpreter line is /usr/bin/env python3; on Windows "python ddrs.pyz" works the same way.
"""

import argparse
import hashlib
import json
import re
import shutil
import sys
import tempfile
import zipapp
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "ddrs-tools"
VENDORED = ("openpyxl", "et_xmlfile")
MAIN_MODULE = "ddrs_cli.py"
VERSION_LINE = re.compile(r'^VERSION = "([^"]+)"', re.MULTILINE)


def runtime_modules():
    return sorted(TOOLS.glob("*.py"))


def version():
    match = VERSION_LINE.search((TOOLS / "ddrs_version.py").read_text(encoding="utf-8"))
    if not match:
        raise SystemExit('ddrs-tools/ddrs_version.py has no VERSION = "..." line')
    return match.group(1)


def pinned_versions():
    """name -> version from requirements.txt (lower-cased names, == pins only)."""
    pins = {}
    for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"\s*([A-Za-z0-9_.-]+)==([^\s;#]+)\s*", line)
        if match:
            pins[match.group(1).lower().replace("_", "-")] = match.group(2)
    return pins


def copy_package(name, destination):
    """Copy an installed package into the archive. Refuses a version that differs from requirements.txt."""
    installed = metadata.version(name)
    pinned = pinned_versions().get(name.lower().replace("_", "-"))
    if pinned is not None and pinned != installed:
        raise SystemExit(
            f"{name} {installed} is installed, requirements.txt pins {pinned}: "
            f"pip install {name.replace('_', '-')}=={pinned} and build again"
        )
    module = __import__(name)
    source = Path(module.__file__).parent
    shutil.copytree(source, destination / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return installed


def stage(directory):
    """Lay out the archive contents in directory. Returns the build record."""
    for path in runtime_modules():
        shutil.copy2(path, directory / path.name)
    shutil.move(str(directory / MAIN_MODULE), str(directory / "__main__.py"))
    vendored = {name: copy_package(name, directory) for name in VENDORED}
    digest = hashlib.sha256()
    for path in sorted(directory.rglob("*")):
        if path.is_file() and path.suffix != ".pyc":
            digest.update(path.relative_to(directory).as_posix().encode("utf-8"))
            digest.update(path.read_bytes())
    build = {"version": version(), "sources_sha256": digest.hexdigest(), "vendored": vendored}
    (directory / "ddrs_build.json").write_text(json.dumps(build, indent=2, sort_keys=True), encoding="utf-8")
    return build


def build(output, target=None):
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ddrs-pyz-") as work:
        directory = Path(work) / "app"
        directory.mkdir()
        build_record = stage(directory)
        if output.exists():
            output.unlink()
        zipapp.create_archive(directory, target=output, interpreter="/usr/bin/env python3", compressed=True)
    print(f"built {output} (version {build_record['version']}, vendored {build_record['vendored']})")
    if target is not None:
        destination = Path(target).resolve() / "tools" / "ddrs" / "ddrs.pyz"
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(output, destination)
        print(f"copied to {destination}")
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n", maxsplit=1)[0])
    parser.add_argument("--out", default=str(ROOT / "dist" / "ddrs.pyz"), help="archive to write")
    parser.add_argument("--target", help="test repository root: also copy to tools/ddrs/ddrs.pyz")
    args = parser.parse_args(argv)
    build(args.out, args.target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
