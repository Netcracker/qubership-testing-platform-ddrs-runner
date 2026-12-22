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

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ddrs-tools"))

import ddrs_allure  # noqa: E402
import ddrs_engine as engine  # noqa: E402
import ddrs_environment  # noqa: E402
import ddrs_hook  # noqa: E402
import ddrs_render  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "s3cret-pass"
ENV_DOC = {
    "systems": [
        {
            "cassandra_line": {
                "connections": [
                    {
                        "DB": {
                            "type": "cassandra",
                            "host": "db.invalid",
                            "port": "9042",
                            "database": "test",
                            "username": "u",
                            "password": PASSWORD,
                            "tenantId": "1",
                        }
                    }
                ]
            }
        },
        {
            "ddrs": {
                "connections": [
                    {
                        "DIAMETER": {
                            "host": "127.0.0.1",
                            "port": "3868",
                            "transport": "tcp",
                            "destinationHost": "ocs.test.invalid",
                            "destinationRealm": "test.invalid",
                        }
                    }
                ]
            }
        },
    ]
}
CONFIG = (
    '<?xml version="1.0" encoding="ISO-8859-1"?>\n'
    '<configuration name="x"><define entity="traffic-param" name="ocs" '
    'value="@@OCS_HOST@@:@@OCS_PORT@@"></define></configuration>\n'
)
DICTIONARY = '<?xml version="1.0" encoding="ISO-8859-1"?>\n<dictionary></dictionary>\n'


def scenario_xml(markers, extra=""):
    logs = "".join(f'<log format="{marker}"></log>' for marker in markers)
    return (
        '<?xml version="1.0" encoding="ISO-8859-1"?>\n'
        f'<scenario sub="@@SUBSCRIBER_ID@@" origin="@@ORIGIN_HOST@@"{extra}><init>{logs}</init></scenario>\n'
    )


class AllureEnvironmentTest(unittest.TestCase):
    def test_write_metadata_puts_connection_vars_first_and_versions_last(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(
                os.environ,
                {
                    "DDRS_ECA_HOST": "192.0.2.2",
                    "DDRS_ECA_PORT": "8010",
                    "DDRS_ECA_USER": "ECAUSER",
                    "DDRS_ECA_PASS": "secret-must-not-appear",
                    "DDRS_DESTINATION_HOST": "192.0.2.3",
                    "DDRS_DESTINATION_REALM": "example",
                    "DDRS_OCS_HOST": "192.0.2.3",
                    "DDRS_OCS_PORT": "3868",
                    "ENVIRONMENT_NAME": "qa",
                },
                clear=False,
            ):
                ddrs_allure.write_metadata(
                    tmp,
                    {
                        "DDRS_Runner_Version": "0.3.0-draft",
                        "DDRS_Pyz_Version": "0.3.0-draft",
                        "Report_input_fre-numbers-voice": "http://example/Report/attachments/book.xlsx",
                    },
                )
            lines = (Path(tmp) / "environment.properties").read_text(encoding="utf-8").strip().splitlines()
            keys = [line.split("=", 1)[0] for line in lines]
            self.assertEqual(keys[0], "Report_input_fre-numbers-voice")
            self.assertEqual(keys[1:8], list(ddrs_allure.CONNECTION_ENV_KEYS))
            self.assertEqual(keys[-2:], ["DDRS_Runner_Version", "DDRS_Pyz_Version"])
            self.assertIn("DDRS_OCS_HOST=192.0.2.3", lines)
            self.assertIn("DDRS_ECA_USER=ECAUSER", lines)
            self.assertNotIn("DDRS_ECA_PASS", keys)
            self.assertNotIn("secret-must-not-appear", "\n".join(lines))


class AllureAttachmentModeTest(unittest.TestCase):
    """DEBUG_DDRS_MODE: every attachment kept (true); a passed case has none (false, default)."""

    def write_case(self, status, env):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, clear=False):
            os.environ.pop("DEBUG_DDRS_MODE", None)
            os.environ.update(env)
            run = SimpleNamespace(scenario=Path("scenario.xml.tpl"), label="x", folder="folder")
            allure = ddrs_allure.AllureResult(Path(tmp) / "results", run)
            allure.attach(0, "seagull.log", "log text")
            allure.attach_test("scenario.xml", "<xml/>", "application/xml", "xml")
            allure.finish(status)
            files = sorted((Path(tmp) / "results").iterdir())
            result = json.loads(next(f for f in files if f.name.endswith("-result.json")).read_text())
            left = [f.name for f in files if not f.name.endswith("-result.json")]
            return result, left

    def test_default_drops_attachments_of_passed_case_and_their_files(self):
        result, left = self.write_case("passed", {})
        self.assertEqual(result["attachments"], [])
        self.assertEqual(result["steps"][0]["attachments"], [])
        self.assertEqual(left, [])

    def test_failed_and_broken_cases_keep_attachments_by_default(self):
        for status in ("failed", "broken"):
            result, left = self.write_case(status, {})
            self.assertEqual([a["name"] for a in result["attachments"]], ["scenario.xml"])
            self.assertEqual([a["name"] for a in result["steps"][0]["attachments"]], ["seagull.log"])
            self.assertEqual(len(left), 2)

    def test_debug_mode_keeps_everything_for_passed_case(self):
        result, left = self.write_case("passed", {"DEBUG_DDRS_MODE": "true"})
        self.assertEqual(len(result["steps"][0]["attachments"]), 1)
        self.assertEqual(len(result["attachments"]), 1)
        self.assertEqual(len(left), 2)

    def test_only_literal_true_enables_debug_mode(self):
        for value in ("false", "1", "yes", ""):
            with patch.dict(os.environ, {"DEBUG_DDRS_MODE": value}):
                self.assertFalse(ddrs_allure.debug_mode(), value)
        with patch.dict(os.environ, {"DEBUG_DDRS_MODE": " True "}):
            self.assertTrue(ddrs_allure.debug_mode())


class AllureRedactionTest(unittest.TestCase):
    """Fields taken from the test repository are redacted on the way into the result."""

    SECRET = "topsecret42"

    def write_result(self, secret, case=None, step_names=None):
        with tempfile.TemporaryDirectory() as tmp:
            run = SimpleNamespace(scenario=Path("row.xml.tpl"), label=f"row {secret}", folder=secret)
            allure = ddrs_allure.AllureResult(Path(tmp) / "results", run, (secret,), step_names=step_names, case=case)
            allure.add_parameter("PASSWORD", secret)
            allure.finish("failed", f"login failed for {secret}")
            return next((Path(tmp) / "results").glob("*-result.json")).read_text(encoding="utf-8")

    def test_workbook_derived_fields_are_redacted_on_the_way_in(self):
        case = {"id": "row-1", "name": f"call {self.SECRET}"}
        text = self.write_result(self.SECRET, case=case, step_names=[f"Step 1: run {self.SECRET}"])
        self.assertNotIn(self.SECRET, text)
        self.assertIn("[REDACTED]", text)

    def test_non_ascii_secret_does_not_survive_serialization(self):
        # The escaped form is the shape the final pass over the JSON used to miss.
        secret = "пароль123"
        case = {"id": "row-1", "name": f"вызов {secret}"}
        text = self.write_result(secret, case=case)
        self.assertNotIn(secret, text)
        self.assertNotIn("\\u043f", text)
        self.assertIn("[REDACTED]", text)

    def test_write_metadata_redacts_environment_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            ddrs_allure.write_metadata(
                tmp,
                {"Storage_Password": self.SECRET, "Report_host": f"cube.{self.SECRET}.org"},
                secrets=(self.SECRET,),
            )
            lines = (Path(tmp) / "environment.properties").read_text(encoding="utf-8")
        self.assertIn("Storage_Password=[REDACTED]", lines)
        # the token rule keeps a secret glued to a path or domain readable, by design
        self.assertIn(f"Report_host=cube.{self.SECRET}.org", lines)


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.work = Path(self.temp.name)
        self.repo = self.work / "clone"
        self.repo.mkdir()
        self.results = self.work / "allure-results"
        (self.work / ddrs_environment.ENVIRONMENT_FILE).write_text(json.dumps(ENV_DOC))
        keep = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT") if key in os.environ}
        self.env = patch.dict(
            os.environ,
            {
                **keep,
                "TMP_DIR": str(self.work),
                "PROJECT_DIR": str(self.repo),
                "ALLURE_RESULTS_DIR": str(self.results),
                "ENVIRONMENT_NAME": "offline",
                "ORIGIN_IP": "127.0.0.1",
                "ATP_RUN_TIMEOUT_SECONDS": "300",
                "TEST_PARAMS": json.dumps({"execution_list": [{"type": "scope", "name": "lte-smoke"}]}),
            },
            clear=True,
        )
        self.env.start()
        self.which = patch("shutil.which", return_value="seagull")
        self.which.start()

    def tearDown(self):
        self.which.stop()
        self.env.stop()
        self.temp.cleanup()

    def scope(self, name, markers=("DDRS_CEA_OK", "DDRS_LTE_SESSION_COMPLETE"), extra="", parameters=None):
        folder = self.repo / name
        folder.mkdir(exist_ok=True)
        (folder / "config.xml.tpl").write_text(CONFIG)
        (folder / "dictionary.xml").write_text(DICTIONARY)
        (folder / "scenario.xml.tpl").write_text(scenario_xml(markers, extra))
        (folder / "parameters.json").write_text(json.dumps(parameters or {"SUBSCRIBER_ID": "111111111"}))
        return folder

    def fake_seagull(self, outcomes):
        """One (exit code, seagull.log text or None) per Seagull process, in order."""
        pending = list(outcomes)

        def start(command, **kwargs):
            code, log = pending.pop(0)
            if log is not None:
                (Path(kwargs["cwd"]) / "seagull.log").write_text(log)
            process = MagicMock()
            process.wait.return_value = code
            process.poll.return_value = code
            return process

        return patch.object(engine.subprocess, "Popen", side_effect=start)

    def results_by_status(self):
        files = list(self.results.glob("*-result.json"))
        return sorted(json.loads(path.read_text())["status"] for path in files), files

    def test_missing_tmp_dir_is_a_broken_setup(self):
        os.environ.pop("TMP_DIR")
        code = engine.run()
        statuses, files = self.results_by_status()
        self.assertEqual(code, 2)
        self.assertEqual(statuses, ["broken"])
        result = json.loads(files[0].read_text())
        self.assertIn("TMP_DIR is not set", result["statusDetails"]["message"])

    def test_two_scopes_share_one_report_and_one_process_each(self):
        self.scope("lte-smoke")
        self.scope("4g-regression")
        os.environ["TEST_PARAMS"] = json.dumps(
            {"execution_list": [{"type": "scope", "name": "lte-smoke,4g-regression"}]}
        )
        ok = "DDRS_CEA_OK\nDDRS_LTE_SESSION_COMPLETE\n"
        with self.fake_seagull([(0, ok), (0, ok)]) as popen:
            self.assertEqual(engine.run(), 0)
        self.assertEqual(popen.call_count, 2)
        statuses, _ = self.results_by_status()
        self.assertEqual(statuses, ["passed", "passed"])
        self.assertTrue((self.results / "environment.properties").is_file())
        self.assertTrue((self.results / "executor.json").is_file())
        env_keys = [
            line.split("=", 1)[0] for line in (self.results / "environment.properties").read_text().splitlines() if line
        ]
        self.assertEqual(env_keys[0], "DDRS_ECA_HOST")
        self.assertEqual(env_keys[-1], "DDRS_Runner_Version")
        self.assertNotIn("DDRS_ECA_PASS", env_keys)
        _, files = self.results_by_status()
        for path in files:
            names = [item["name"] for item in json.loads(path.read_text())["parameters"]]
            self.assertNotIn("environment", names)

    def test_failed_run_does_not_stop_the_next_scenario(self):
        self.scope("lte-smoke")
        self.scope("4g-regression")
        os.environ["TEST_PARAMS"] = json.dumps(
            {"execution_list": [{"type": "scope", "name": "lte-smoke,4g-regression"}]}
        )
        with self.fake_seagull([(1, None), (0, "DDRS_CEA_OK\nDDRS_LTE_SESSION_COMPLETE\n")]):
            self.assertEqual(engine.run(), 1)
        statuses, _ = self.results_by_status()
        self.assertEqual(statuses, ["failed", "passed"])

    def test_checkpoint_mismatch_is_a_failed_verdict(self):
        self.scope("lte-smoke")
        with self.fake_seagull([(0, "DDRS_CEA_OK\n")]):
            self.assertEqual(engine.run(), 1)
        _, files = self.results_by_status()
        result = json.loads(files[0].read_text())
        self.assertIn("Checkpoint mismatch", result["steps"][1]["statusDetails"]["message"])

    def test_missing_environment_is_one_broken_result_and_no_process(self):
        (self.work / ddrs_environment.ENVIRONMENT_FILE).unlink()
        self.scope("lte-smoke")
        with self.fake_seagull([]) as popen:
            self.assertEqual(engine.run(), 2)
        popen.assert_not_called()
        statuses, _ = self.results_by_status()
        self.assertEqual(statuses, ["broken"])

    def test_empty_test_params_is_a_broken_setup(self):
        os.environ["TEST_PARAMS"] = ""
        self.scope("lte-smoke")
        self.assertEqual(engine.run(), 2)
        statuses, _ = self.results_by_status()
        self.assertEqual(statuses, ["broken"])

    def test_unresolved_token_marks_only_that_run_broken(self):
        self.scope("lte-smoke", extra=' bad="@@NOT_DEFINED@@"')
        with self.fake_seagull([]) as popen:
            self.assertEqual(engine.run(), 2)
        popen.assert_not_called()
        _, files = self.results_by_status()
        message = json.loads(files[0].read_text())["steps"][0]["statusDetails"]["message"]
        self.assertIn("NOT_DEFINED", message)

    def test_hook_parameters_and_evidence_reach_the_template_and_report(self):
        folder = self.scope("hooked", parameters={})
        (folder / "params.py").write_text(
            "def build(ctx):\n"
            "    ctx.attach('Selection', '{\"n\": 1}', 'application/json', 'json')\n"
            "    return {'SUBSCRIBER_ID': '222333444'}\n"
        )
        os.environ["TEST_PARAMS"] = json.dumps({"execution_list": [{"type": "scope", "name": "hooked"}]})
        seen = {}

        def capture(rendered, allure, timeout):
            seen["scenario"] = rendered.files["scenario.xml"].decode()

        # The passed run keeps its attachments only in debug mode.
        with (
            patch.object(engine, "execute_seagull", side_effect=capture),
            patch.dict(os.environ, {"DEBUG_DDRS_MODE": "true"}),
        ):
            self.assertEqual(engine.run(), 0)
        self.assertIn('sub="222333444"', seen["scenario"])
        self.assertIn('origin="ddrs-ci-', seen["scenario"])
        _, files = self.results_by_status()
        names = [item["name"] for item in json.loads(files[0].read_text())["steps"][0]["attachments"]]
        self.assertIn("Selection", names)

    def test_hook_error_is_broken_and_never_shows_the_password(self):
        folder = self.scope("hooked")
        (folder / "params.py").write_text(
            "def build(ctx):\n"
            "    raise ValueError('login failed for ' + ctx.connection('cassandra_line', 'DB')['password'])\n"
        )
        os.environ["TEST_PARAMS"] = json.dumps({"execution_list": [{"type": "scope", "name": "hooked"}]})
        # The hook is a real child process here; Seagull must never start.
        with patch.object(engine, "execute_seagull") as seagull:
            self.assertEqual(engine.run(), 2)
        seagull.assert_not_called()
        for path in self.results.iterdir():
            self.assertNotIn(PASSWORD, path.read_text(encoding="utf-8", errors="replace"))
        _, files = self.results_by_status()
        self.assertIn("[REDACTED]", json.loads(files[0].read_text())["steps"][0]["statusDetails"]["message"])

    def test_broken_scenario_does_not_stop_the_good_one(self):
        copy = self.repo / "lte-copy"
        copy.mkdir()
        (copy / "scenario.xml.tpl").write_text(scenario_xml(("DDRS_CEA_OK", "DDRS_LTE_SESSION_COMPLETE")))
        self.scope("lte-smoke")
        os.environ["TEST_PARAMS"] = json.dumps(
            {"execution_list": [{"type": "test", "name": "lte-copy/scenario.xml.tpl,lte-smoke/scenario.xml.tpl"}]}
        )
        ok = "DDRS_CEA_OK\nDDRS_LTE_SESSION_COMPLETE\n"
        with self.fake_seagull([(0, ok)]) as popen:
            self.assertEqual(engine.run(), 2)
        self.assertEqual(popen.call_count, 1)
        statuses, files = self.results_by_status()
        self.assertEqual(statuses, ["broken", "passed"])
        broken = next(
            json.loads(path.read_text()) for path in files if json.loads(path.read_text())["status"] == "broken"
        )
        self.assertIn("Config template not found", broken["steps"][0]["statusDetails"]["message"])

    def test_shared_ddrs_parameters_and_template_files_are_used_when_scenario_has_none(self):
        folder = self.repo / "nested" / "lte-copy"
        folder.mkdir(parents=True)
        (folder / "scenario.xml.tpl").write_text(scenario_xml(()))
        shared = self.repo / "shared-ddrs"
        shared.mkdir()
        (shared / "config.xml.tpl").write_text(CONFIG)
        (shared / "dictionary.xml").write_text(DICTIONARY)
        (shared / "parameters.json").write_text(json.dumps({"SUBSCRIBER_ID": "999999999"}))
        os.environ["TEST_PARAMS"] = json.dumps(
            {"execution_list": [{"type": "test", "name": "nested/lte-copy/scenario.xml.tpl"}]}
        )
        seen = {}

        def capture(rendered, allure, timeout):
            seen["scenario"] = rendered.files["scenario.xml"].decode()

        with patch.object(engine, "execute_seagull", side_effect=capture):
            self.assertEqual(engine.run(), 0)
        self.assertIn('sub="999999999"', seen["scenario"])

    def test_shared_ddrs_hook_can_read_a_sibling_file(self):
        folder = self.repo / "hooked"
        folder.mkdir()
        (folder / "scenario.xml.tpl").write_text(scenario_xml(()))
        shared = self.repo / "shared-ddrs"
        shared.mkdir()
        (shared / "config.xml.tpl").write_text(CONFIG)
        (shared / "dictionary.xml").write_text(DICTIONARY)
        (shared / "params.py").write_text(
            "def build(ctx):\n    return {'SUBSCRIBER_ID': ctx.read('value.txt').strip()}\n"
        )
        (shared / "value.txt").write_text("555666777\n")
        os.environ["TEST_PARAMS"] = json.dumps({"execution_list": [{"type": "scope", "name": "hooked"}]})
        seen = {}

        def capture(rendered, allure, timeout):
            seen["scenario"] = rendered.files["scenario.xml"].decode()

        with patch.object(engine, "execute_seagull", side_effect=capture):
            self.assertEqual(engine.run(), 0)
        self.assertIn('sub="555666777"', seen["scenario"])


class SessionIdFromLogTest(unittest.TestCase):
    """session_id_from_log, pinned to the captured engine-style log (notimelog, |U| rows)."""

    LOG = (ROOT / "tests" / "fixtures" / "logs" / "seagull-bulk-notimelog.log").read_text(encoding="utf-8")

    def test_the_wrapped_session_id_is_rejoined_across_two_rows(self):
        # Seagull wraps the id over "|U|[CCR-I ...100000]" and "|U|[00;4112858317 ...]"; the block
        # ends at the next non-|U| row (the |M|Send [[CCR row that follows the wrap here).
        self.assertEqual(
            engine.session_id_from_log(self.LOG), "node0001.ocs.example.com;8610638058;10000000;4112858317"
        )


class HookReadObjectTest(unittest.TestCase):
    def test_invalid_json_is_reported_with_the_file_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "parameters.json"
            path.write_text("{not json", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "parameters.json is not valid JSON"):
                ddrs_hook._read_object(path)


class EnvironmentConnectionTest(unittest.TestCase):
    def connection(self, systems):
        return ddrs_environment.connection({"systems": systems}, "ddrs", "DIAMETER")

    def test_single_entry_that_is_not_an_object_is_reported_as_one(self):
        with self.assertRaisesRegex(ValueError, "must be a JSON object"):
            self.connection([{"ddrs": "tcp://host"}])

    def test_several_systems_are_reported_as_several(self):
        with self.assertRaisesRegex(ValueError, "Found several environment systems"):
            self.connection([{"ddrs": "a"}, {"ddrs": "b"}])


class RenderTests(unittest.TestCase):
    def test_values_with_template_or_shell_syntax_are_rejected(self):
        for bad in ("$(counter)", "a@@B@@", "line\nbreak"):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                ddrs_render.check_values({"APN": bad})

    def test_declaration_must_use_double_quotes(self):
        with self.assertRaisesRegex(ValueError, "double quotes"):
            ddrs_render.render_template("x.xml.tpl", "<?xml version='1.0'?>\n<a/>\n", {})

    def test_xml_special_characters_are_escaped(self):
        out = ddrs_render.render_template(
            "x.xml.tpl", '<?xml version="1.0"?>\n<a v="@@V@@"/>\n', {"V": 'a&"<b>'}
        ).decode()
        self.assertIn("a&amp;&quot;&lt;b&gt;", out)


class HookContextTests(unittest.TestCase):
    def test_read_rejects_traversal(self):
        with tempfile.TemporaryDirectory() as folder:
            context = ddrs_hook.Context(folder, ENV_DOC)
            with self.assertRaises(ValueError):
                context.read("../outside.txt")


if __name__ == "__main__":
    unittest.main()
