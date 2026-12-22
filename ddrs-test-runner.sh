#!/bin/bash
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


# DDRS override of run_tests() from /scripts/test-runner.sh.
# Sourced by entrypoint.sh after the shared modules, so the rest of the shared workflow
# (upload monitoring, e-mail notification, metrics, finalize_once) is reused unchanged.
run_tests() {
  echo "▶️ Starting DDRS scenario execution..."

  mkdir -p "$TMP_DIR/allure-results" || fail "Cannot create $TMP_DIR/allure-results"
  export ALLURE_RESULTS_DIR="$TMP_DIR/allure-results"

  # The shared renderer also exports the whole environment document; the engine reads only the file.
  unset ATP_ENVGENE_CONFIGURATION

  echo "🔐 Clearing sensitive environment variables before tests..."
  clear_sensitive_vars || fail "clear_sensitive_vars failed"

  python /opt/ddrs-runner/ddrs-tools/ddrs_engine.py
  local rc=$?

  echo "📊 Scenario runner exited with code: $rc"
  return "$rc"
}
