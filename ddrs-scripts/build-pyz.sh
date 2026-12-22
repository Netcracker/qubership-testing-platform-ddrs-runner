#!/usr/bin/env bash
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

# Build ddrs.pyz for local use (see ddrs-scripts/build_pyz.py for the contents).
#   ddrs-scripts/build-pyz.sh                       -> dist/ddrs.pyz
#   ddrs-scripts/build-pyz.sh --target <test-repo>  -> also copies to <test-repo>/tools/ddrs/ddrs.pyz
# openpyxl and et_xmlfile are vendored from the python3 that runs this script, so install them first.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# python3 does not exist on a default Windows Python installation; python does not exist on a bare Linux.
if command -v python >/dev/null 2>&1; then
  exec python "${here}/build_pyz.py" "$@"
else
  exec python3 "${here}/build_pyz.py" "$@"
fi
