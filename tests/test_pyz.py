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

"""ddrs.pyz local tool: Seagull adapter, environment rendering, version stamp, CLI commands and build."""

import contextlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ddrs-tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ddrs-scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ddrs_cli  # noqa: E402
import ddrs_environment  # noqa: E402
import ddrs_seagull  # noqa: E402
import ddrs_version  # noqa: E402

try:
    import seagull_launch  # noqa: E402

    HAVE_SEAGULL_LAUNCH = True
except ImportError:
    HAVE_SEAGULL_LAUNCH = False

try:
    import openpyxl  # noqa: F401

    HAVE_OPENPYXL = True
except ImportError:
    HAVE_OPENPYXL = False

VOICE_ROW = {
    "ID": "1",
    "TC ID": "EXAMPLE_Special_VMO_001",
    "CALLING NUMBER": "966581109291",
    "IMSI": "420040414234967",
    "ACCOUNT NUMBER": "2001563503",
    "USAGE TYPE": "Voice",
    "B": "112",
    "DURATION": "60",
    "RG": "",
    "EVENT COST ER": "1",
    "STATUS": "",
    "ERROR DESC": "",
    "SESSION ID": "",
    "BUCKET": "",
    "EVENT COST AR": "",
    "EVENT COST AR (ND)": "",
    "TC STATUS": "",
}
PROFILE = {"version": 2, "eca": {"timezone": "+03:00"}, "session_id_format": "ocs01;{random:6}"}
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "bulk"
ENVIRONMENT = {
    "systems": [
        {
            "ddrs": {
                "connections": [
                    {"ECA": {"host": "192.0.2.2", "port": "8010", "username": "u", "password": "p-secret-1"}},
                    {
                        "DIAMETER": {
                            "host": "192.0.2.3",
                            "port": "3868",
                            "transport": "tcp",
                            "destinationHost": "",
                            "destinationRealm": "example",
                        }
                    },
                ]
            }
        }
    ]
}


class WindowsPathTest(unittest.TestCase):
    def test_cygwin_and_git_bash_spellings_become_windows_paths(self):
        self.assertEqual(ddrs_seagull.windows_path("/cygdrive/c/Seagull/seagull.exe"), "C:\\Seagull\\seagull.exe")
        self.assertEqual(ddrs_seagull.windows_path("/c/Seagull/seagull.exe"), "C:\\Seagull\\seagull.exe")
        self.assertEqual(ddrs_seagull.windows_path("/d"), "D:\\")

    def test_other_values_are_unchanged(self):
        self.assertEqual(ddrs_seagull.windows_path("/tmp/seagull"), "/tmp/seagull")
        self.assertEqual(ddrs_seagull.windows_path("C:\\Seagull\\seagull.exe"), "C:\\Seagull\\seagull.exe")
        self.assertEqual(ddrs_seagull.windows_path("seagull"), "seagull")


class ResolveBinaryTest(unittest.TestCase):
    def test_existing_path_is_returned_absolute(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "seagull"
            binary.write_text("x")
            # resolve_binary returns os.path.abspath, which on Windows keeps 8.3 short paths; the
            # contract is "absolute", not "resolved".
            self.assertEqual(ddrs_seagull.resolve_binary(str(binary)), os.path.abspath(binary))

    def test_missing_path_is_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(ddrs_seagull.resolve_binary(str(Path(tmp) / "absent" / "seagull")))

    def test_bare_name_goes_through_path_lookup(self):
        with patch.object(ddrs_seagull.shutil, "which", return_value="/opt/seagull/bin/seagull") as which:
            self.assertEqual(ddrs_seagull.resolve_binary("seagull"), os.path.abspath("/opt/seagull/bin/seagull"))
        which.assert_called_once_with("seagull")

    def test_default_name_is_seagull(self):
        with patch.object(ddrs_seagull.shutil, "which", return_value=None) as which:
            self.assertIsNone(ddrs_seagull.resolve_binary(None))
        which.assert_called_once_with("seagull")


class LaunchTest(unittest.TestCase):
    """Real child processes: the adapter is the only code that differs between Linux and Windows."""

    def test_output_goes_to_the_console_log_and_the_exit_code_is_returned(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "console.log"
            code = ddrs_seagull.launch([sys.executable, "-c", "print('ddrs-console-ok')"], Path(tmp), log, 60)
            self.assertEqual(code, 0)
            self.assertIn("ddrs-console-ok", log.read_text(encoding="utf-8"))

    def test_a_session_over_the_timeout_is_killed_and_raises(self):
        # Windows may keep the console log locked for a moment after the kill: cleanup must tolerate it.
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            started = time.monotonic()
            with self.assertRaises(subprocess.TimeoutExpired):
                ddrs_seagull.launch(
                    [sys.executable, "-c", "import time; time.sleep(60)"], Path(tmp), Path(tmp) / "console.log", 1
                )
            self.assertLess(time.monotonic() - started, 30)

    def test_scratch_root_is_the_system_temp_outside_windows(self):
        if os.name == "nt":
            self.skipTest("Windows places scratch folders under the Seagull root")
        self.assertEqual(ddrs_seagull.scratch_root("/opt/seagull/seagull"), Path(tempfile.gettempdir()))

    def test_failed_popen_closes_the_console_log(self):
        # The unlink happens while the OSError traceback keeps launch()'s frame alive, which is the
        # situation the except in launch() exists for: on Windows an open handle cannot be removed.
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"SEAGULL_CONSOLE": "inherit"}):
            console = Path(tmp) / "console.log"
            try:
                ddrs_seagull.launch(["/absent/seagull"], Path(tmp) / "absent-cwd", console, 1)
            except OSError:
                os.unlink(console)
            else:
                self.fail("Popen with an absent cwd must raise OSError")

    @unittest.skipIf(not HAVE_SEAGULL_LAUNCH, "seagull_launch needs a pty, which is POSIX-only")
    def test_interrupt_arriving_before_popen_is_forwarded(self):
        handlers = {}
        child = MagicMock()
        child.poll.return_value = None  # a process that has just started is running

        def popen(command, **kwargs):
            # The signal arrives here, between the handler installation and Popen returning.
            handlers["SIGTERM"](signal.SIGTERM, None)
            return child

        with (
            patch.object(
                seagull_launch.signal, "signal", side_effect=lambda sig, handler: handlers.setdefault(sig.name, handler)
            ),
            patch.object(seagull_launch.subprocess, "Popen", side_effect=popen),
        ):
            seagull_launch.launch(["/opt/seagull/bin/seagull"])
        child.send_signal.assert_called_once_with(signal.SIGTERM)


class EnvironmentRenderTest(unittest.TestCase):
    def test_placeholders_are_replaced_by_the_shell_variables(self):
        rendered = ddrs_environment.render(
            '{"host": "${DDRS_OCS_HOST}", "port": "${DDRS_OCS_PORT}"}',
            {"DDRS_OCS_HOST": "192.0.2.3", "DDRS_OCS_PORT": "3868"},
        )
        self.assertEqual(json.loads(rendered), {"host": "192.0.2.3", "port": "3868"})

    def test_every_unset_variable_is_named_at_once(self):
        with self.assertRaises(ValueError) as caught:
            ddrs_environment.render("${B} ${A} ${B}", {})
        self.assertEqual(str(caught.exception), "Environment variables are not set: A, B")

    def test_an_empty_value_counts_as_set(self):
        self.assertEqual(ddrs_environment.render("${EMPTY}", {"EMPTY": ""}), "")


class VersionTest(unittest.TestCase):
    def build_archive(self, path, version):
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("__main__.py", "")
            if version is not None:
                archive.writestr(ddrs_version.BUILD_FILE, json.dumps({"version": version}))

    def test_pyz_version_reads_the_build_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "ddrs.pyz"
            self.build_archive(archive, "0.2.0")
            self.assertEqual(ddrs_version.pyz_version(archive), "0.2.0")
            plain = Path(tmp) / "plain.pyz"
            self.build_archive(plain, None)
            self.assertIsNone(ddrs_version.pyz_version(plain))
            self.assertIsNone(ddrs_version.pyz_version(Path(tmp) / "missing.pyz"))

    def test_environment_rows_warn_when_the_repository_copy_is_another_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            pyz = Path(tmp) / ddrs_version.PYZ_PATH
            pyz.parent.mkdir(parents=True)
            self.build_archive(pyz, "0.1.0")
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                rows = ddrs_version.environment_rows(tmp)
            self.assertEqual(rows["DDRS_Runner_Version"], ddrs_version.VERSION)
            self.assertEqual(rows["DDRS_Pyz_Version"], "0.1.0")
            self.assertIn("rebuild ddrs.pyz", stderr.getvalue())

    def test_environment_rows_without_a_pyz_have_only_the_runner_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(ddrs_version.environment_rows(tmp), {"DDRS_Runner_Version": ddrs_version.VERSION})


@unittest.skipUnless(HAVE_OPENPYXL, "openpyxl is not installed for this interpreter")
class CliTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.repo = Path(self.temp.name)
        bulk = self.repo / "Seagull" / "diameter-env" / "bulk-usage"
        bulk.mkdir(parents=True)
        shared = self.repo / "Seagull" / "shared-ddrs"
        shared.mkdir(parents=True)
        (shared / "ddrs-profile.json").write_text(json.dumps(PROFILE), encoding="utf-8")
        shutil.copytree(FIXTURES, shared / "bulk")  # the families of the test repository
        (self.repo / "environment-configuration").mkdir()
        (self.repo / "environment-configuration" / "environment-configuration-template.json").write_text(
            json.dumps(ENVIRONMENT), encoding="utf-8"
        )
        self.bulk = bulk
        self.workbook = bulk / "usages.xlsx"
        self.write_workbook(self.workbook, [VOICE_ROW])
        self.environ = patch.dict(os.environ, {}, clear=False)
        self.environ.start()
        for name in ("ATP_RUN_TIMEOUT_SECONDS", "SEAGULL_BINARY"):
            os.environ.pop(name, None)

    def tearDown(self):
        self.environ.stop()
        self.temp.cleanup()

    def write_workbook(self, path, rows):
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.append(list(ddrs_cli.ddrs_xlsx.HEADERS))
        for values in rows:
            sheet.append([values.get(name, "") for name in ddrs_cli.ddrs_xlsx.HEADERS])
        book.save(path)

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ddrs_cli.main(list(argv))
        return code, out.getvalue() + err.getvalue()

    def test_validate_accepts_a_valid_workbook(self):
        code, text = self.run_cli("validate", str(self.workbook), "--project", str(self.repo))
        self.assertEqual(code, 0, text)
        self.assertIn("1 row(s) checked", text)
        self.assertIn("OK", text)

    def test_validate_lists_every_bad_row(self):
        self.write_workbook(
            self.workbook, [VOICE_ROW, dict(VOICE_ROW, DURATION="0"), dict(VOICE_ROW, **{"EVENT COST ER": ""})]
        )
        code, text = self.run_cli("validate", str(self.workbook), "--project", str(self.repo))
        self.assertEqual(code, 2)
        self.assertIn("ERROR row 3: DURATION", text)
        self.assertIn("ERROR row 4: EVENT COST ER is empty", text)
        self.assertIn("2 problem(s)", text)

    def test_validate_reports_a_broken_family_template_and_its_rows(self):
        template = self.repo / "Seagull" / "shared-ddrs" / "bulk" / "voice-domestic" / "scenario.xml.tpl"
        template.write_text(template.read_text(encoding="utf-8") + "\n@@NOT_A_TOKEN@@", encoding="utf-8")
        code, text = self.run_cli("validate", str(self.workbook), "--project", str(self.repo))
        self.assertEqual(code, 2)
        self.assertIn("ERROR family voice-domestic: unknown token(s)", text)
        self.assertIn("ERROR row 2: family voice-domestic:", text)

    def test_validate_reports_missing_columns(self):
        book = openpyxl.Workbook()
        book.active.append(["ID", "TC ID"])
        book.save(self.workbook)
        code, text = self.run_cli("validate", str(self.workbook), "--project", str(self.repo))
        self.assertEqual(code, 2)
        self.assertIn("missing column(s)", text)

    def test_xlsx_template_is_a_valid_empty_schema_v1_workbook(self):
        target = self.repo / "blank.xlsx"
        code, _ = self.run_cli("xlsx-template", str(target))
        self.assertEqual(code, 0)
        workbook = ddrs_cli.ddrs_xlsx.read(target)
        self.assertEqual(workbook.rows, [])
        self.assertEqual(sorted(workbook.headers), sorted(ddrs_cli.ddrs_xlsx.HEADERS))

    def test_dry_run_renders_and_writes_no_result_next_to_the_input(self):
        code, text = self.run_cli(
            "run",
            str(self.workbook),
            "--env",
            str(self.repo / "environment-configuration" / "environment-configuration-template.json"),
            "--project",
            str(self.repo),
            "--dry-run",
        )
        self.assertEqual(code, 0, text)
        self.assertIn("dry run", text)
        self.assertFalse((self.bulk / "usages.result.xlsx").exists())
        results = list((self.bulk / "ddrs-results").glob("*/allure-results/*-result.json"))
        self.assertEqual(len(results), 1)
        self.assertEqual(json.loads(results[0].read_text(encoding="utf-8"))["status"], "passed")

    def test_real_run_without_seagull_stops_before_anything_is_sent(self):
        with patch.object(ddrs_seagull.shutil, "which", return_value=None):
            code, text = self.run_cli(
                "run",
                str(self.workbook),
                "--project",
                str(self.repo),
                "--env",
                "environment-configuration/environment-configuration-template.json",
            )
        self.assertEqual(code, 2)
        self.assertIn("Seagull executable not found", text)

    def test_a_broken_seagull_gives_a_broken_row_and_the_result_next_to_the_input(self):
        fake = self.repo / "fake-seagull.exe"
        fake.write_text("not an executable", encoding="utf-8")
        code, text = self.run_cli("run", str(self.workbook), "--project", str(self.repo), "--seagull", str(fake))
        self.assertEqual(code, 2, text)
        result = self.bulk / "usages.result.xlsx"
        self.assertTrue(result.is_file(), text)
        values = ddrs_cli.ddrs_xlsx.read(result).rows[0].values
        self.assertEqual(values["STATUS"], "Broken")
        self.assertEqual(values["TC STATUS"], "BROKEN")

    def test_budget_defaults_to_1800_seconds_for_a_local_run(self):
        self.assertEqual(ddrs_cli.local_budget(os.environ), 1800)
        self.assertEqual(os.environ["ATP_RUN_TIMEOUT_SECONDS"], "1800")

    def test_an_explicit_budget_is_kept(self):
        os.environ["ATP_RUN_TIMEOUT_SECONDS"] = "600"
        self.assertEqual(ddrs_cli.local_budget(os.environ), 600)

    def test_paths_outside_the_test_repository_are_refused(self):
        with self.assertRaises(ddrs_cli.SetupError):
            ddrs_cli.repo_relative(str(Path(tempfile.gettempdir()) / "elsewhere.xlsx"), self.repo, self.temp.name)

    def test_relative_paths_are_resolved_from_the_current_folder(self):
        selection = ddrs_cli.repo_relative("usages.xlsx", self.repo, str(self.bulk))
        self.assertEqual(selection, "Seagull/diameter-env/bulk-usage/usages.xlsx")

    def test_a_template_scenario_is_refused_by_the_local_tool(self):
        folder = self.repo / "lte-smoke"
        folder.mkdir()
        (folder / "scenario.xml.tpl").write_text("<x/>", encoding="utf-8")
        (folder / "config.xml.tpl").write_text("<x/>", encoding="utf-8")
        (folder / "dictionary.xml").write_text("<x/>", encoding="utf-8")
        code, text = self.run_cli(
            "run",
            str(folder / "scenario.xml.tpl"),
            "--dry-run",
            "--project",
            str(self.repo),
            "--env",
            "environment-configuration/environment-configuration-template.json",
        )
        self.assertEqual(code, 2)
        self.assertIn("runs bulk workbooks only", text)


class BuildTest(unittest.TestCase):
    @unittest.skipUnless(HAVE_OPENPYXL, "openpyxl is not installed for this interpreter")
    def test_built_archive_runs_and_carries_its_build_record(self):
        import build_pyz

        pins = build_pyz.pinned_versions()
        mismatched = [
            name for name in build_pyz.VENDORED if pins.get(name.replace("_", "-")) != build_pyz.metadata.version(name)
        ]
        if mismatched:
            self.skipTest(f"installed {mismatched} differ from requirements.txt; build with the pinned versions")
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "ddrs.pyz"
            build_pyz.build(output)
            with zipfile.ZipFile(output) as archive:
                names = archive.namelist()
                build = json.loads(archive.read("ddrs_build.json"))
            self.assertIn("__main__.py", names)
            self.assertFalse([name for name in names if name.startswith("templates/")])  # families are not packed
            self.assertIn("openpyxl/__init__.py", names)
            self.assertEqual(build["version"], ddrs_version.VERSION)
            self.assertEqual(build["vendored"]["openpyxl"], "3.1.5")
            done = subprocess.run(
                [sys.executable, str(output), "--version"], capture_output=True, text=True, timeout=120, check=False
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn(ddrs_version.VERSION, done.stdout)

    def test_requirements_pins_are_read(self):
        import build_pyz

        pins = build_pyz.pinned_versions()
        self.assertEqual(pins["openpyxl"], "3.1.5")
        self.assertEqual(pins["et-xmlfile"], "2.0.0")


if __name__ == "__main__":
    unittest.main()
