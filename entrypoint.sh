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


# DDRS test job entrypoint - same workflow as the other ATP runners.
# Shared modules live in /scripts (copied from the playwright runner's scripts/ folder).
# The python runtime module is installed as /scripts/runtime-setup.sh by the Dockerfile.

echo "🚀 Starting test job entrypoint script..."
echo "📁 Working directory: $(pwd)"
echo "🕐 Timestamp: $(date)"

# Set default upload method
export UPLOAD_METHOD="${UPLOAD_METHOD:-sync}"
echo "📤 Upload method: $UPLOAD_METHOD"

# shellcheck disable=SC1091
source /scripts/error-handler.sh
# shellcheck disable=SC1091
source /scripts/init.sh
# shellcheck disable=SC1091
source /scripts/git-clone.sh
# shellcheck disable=SC1091
source /scripts/runtime-setup.sh
# shellcheck disable=SC1091
source /opt/ddrs-runner/ddrs-test-runner.sh
# shellcheck disable=SC1091
source /scripts/upload-monitor.sh
# shellcheck disable=SC1091
source /scripts/email-notification/generate-email-notification-json.sh
# shellcheck disable=SC1091
source /scripts/native-report.sh
# shellcheck disable=SC1091
source /scripts/render-environment-configuration.sh
# shellcheck disable=SC1091
source /scripts/push-metrics.sh
# shellcheck disable=SC1091
source /scripts/push-metrics-start.sh
# shellcheck disable=SC1091
source /scripts/parse-extra-vars.sh

echo "🔧 Starting test execution workflow..."

# Runner-specific report directory consumed by finalize_once() in error-handler.sh.
# shellcheck disable=SC2034
NATIVE_REPORT_DIR="allure-report"

# The test repository is the only input. Its scenarios and environment template are read from the clone.
# A cloned repository has no app/ or tests/ folders, so structure validation is skipped.
export ATP_TESTS_IGNORE_STRUCTURE="${ATP_TESTS_IGNORE_STRUCTURE:-true}"

# Register after all scripts are sourced so every function finalize_once calls is available.
trap 'finalize_once' EXIT

init_environment              || fail "Environment initialization failed"
parse_extra_vars              || fail "EXTRA_VARS parsing failed"
clone_repository              || fail "Repository clone failed"
render_environment_configuration || fail "Render Environment Configuration Failed"
setup_runtime_environment     || fail "Runtime setup failed"
start_upload_monitoring        || fail "Upload monitoring failed"
push_metrics_start || true
run_tests                     || fail "Test runner failed"

echo "✅ Test job finished successfully!"
