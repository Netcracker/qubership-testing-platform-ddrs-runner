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

"""Generated layout: config/, dictionary/, scenario/ with ordered NN-*.client.xml steps.

Discovery, rendering of a step and the engine run, with Seagull mocked.
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ddrs-tools"))

import ddrs_contract as contract  # noqa: E402
import ddrs_engine as engine  # noqa: E402
import ddrs_environment  # noqa: E402
import ddrs_render  # noqa: E402

CONFIG = (
    '<?xml version="1.0" encoding="ISO-8859-1" ?>\n<configuration name="c">\n'
    '  <define entity="channel" name="channel-1" protocol="diameter-v1" transport="trans-1"\n'
    '    open-args="mode=client;dest=127.0.0.1:3868"></define>\n'
    '  <define entity="traffic-param" name="number-calls" value="5"></define>\n'
    '  <define entity="traffic-param" name="log-stat-file" value="../logs/client-stat.csv"></define>\n'
    '  <define entity="traffic-param" name="external-data-file" value="../scenario/external-data.csv">'
    "</define>\n</configuration>\n"
)
DICTIONARY = '<?xml version="1.0" encoding="ISO-8859-1" ?>\n<dictionary></dictionary>\n'
STEP = (
    '<?xml version="1.0" encoding="ISO-8859-1" ?>\n<scenario><traffic>'
    '<send channel="channel-1"><command name="CCR">'
    '<avp name="Origin-Host" value="ddrs.test.invalid"></avp></command></send>'
    "</traffic></scenario>\n"
)
TEMPLATE = (
    '<?xml version="1.0" encoding="ISO-8859-1" ?>\n<scenario><traffic>'
    '<send channel="channel-1"><command name="CCR">'
    '<avp name="Subscription-Id-Data" value="@@SUBSCRIBER_ID@@"></avp></command></send>'
    "</traffic></scenario>\n"
)
ENDPOINT = {"OCS_HOST": "192.0.2.7", "OCS_PORT": "3868", "DESTINATION_REALM": "r", "DESTINATION_HOST": ""}
ENV_DOC = {
    "systems": [
        {
            "ddrs": {
                "connections": [
                    {"DIAMETER": {"host": "192.0.2.7", "port": "3868", "transport": "tcp", "destinationRealm": "r"}}
                ]
            }
        }
    ]
}
STEPS = ("01-voice-steps-001-002", "02-voice-steps-003-004")


def write(path, text="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def make_case(root, name, steps=STEPS, csv=True, template=False):
    folder = root / name
    write(folder / "config" / "conf.client.xml", CONFIG)
    write(folder / "config" / "conf.dry-run.client.xml", "x")
    write(folder / "config" / "conf.stub-server.xml", "x")
    write(folder / "dictionary" / "diameter-dictionary.xml", DICTIONARY)
    for step in steps:
        if template:
            write(folder / "scenario" / f"{step}.client.xml.tpl", TEMPLATE)
            write(folder / "scenario" / f"{step}.client.xml.values", "# values\nSUBSCRIBER_ID=966581105391\n")
        write(folder / "scenario" / f"{step}.client.xml", STEP)
        write(folder / "scenario" / f"{step}.stub-server.xml", "x")
    if csv:
        write(folder / "scenario" / "external-data.csv", '"E6SID00000001";"966572200001";\n')
    return folder


def make_legacy(root, name):
    write(root / name / "config.xml.tpl", "x")
    write(root / name / "dictionary.xml", "x")
    write(root / name / "scenario.xml.tpl", "x")


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()

    def tearDown(self):
        self.temp.cleanup()

    def resolve(self, selections):
        return contract.resolve_runs(self.root, selections, {})

    def test_generated_folder_is_one_scope_with_ordered_steps(self):
        make_case(self.root, "scenarios/case")
        run = self.resolve([("scope", "scenarios/case")])[0]
        self.assertIsNone(run.error)
        self.assertEqual(run.label, "scenarios/case")
        self.assertEqual(
            [step[0].name for step in run.steps],
            ["01-voice-steps-001-002.client.xml", "02-voice-steps-003-004.client.xml"],
        )
        self.assertEqual(run.config.name, "conf.client.xml")
        self.assertEqual(run.dictionary.name, "diameter-dictionary.xml")
        self.assertEqual(run.csv.name, "external-data.csv")
        self.assertEqual(run.steps[0][1:], (None, None))

    def test_unpadded_step_numbers_keep_the_declared_order(self):
        make_case(self.root, "scenarios/case", steps=("2-voice-steps-b", "10-voice-steps-a"))
        run = self.resolve([("scope", "scenarios/case")])[0]
        self.assertEqual(
            [step[0].name for step in run.steps],
            ["2-voice-steps-b.client.xml", "10-voice-steps-a.client.xml"],
        )

    def test_template_and_values_are_paired_per_step(self):
        make_case(self.root, "gen", template=True)
        step = self.resolve([("scope", "gen")])[0].steps[0]
        self.assertEqual(step[1].name, "01-voice-steps-001-002.client.xml.tpl")
        self.assertEqual(step[2].name, "01-voice-steps-001-002.client.xml.values")

    def test_no_csv_means_none(self):
        make_case(self.root, "gen", csv=False)
        self.assertIsNone(self.resolve([("scope", "gen")])[0].csv)

    def test_all_finds_the_generated_scope_once_and_never_its_steps(self):
        make_case(self.root, "gen")
        make_legacy(self.root, "lte")
        self.assertEqual(sorted(run.label for run in self.resolve([("scope", "all")])), ["gen", "lte/scenario.xml.tpl"])
        self.assertEqual([run.label for run in self.resolve([("test", "all")])], ["lte/scenario.xml.tpl"])

    def test_layout_folders_are_not_selectable_as_scopes(self):
        make_case(self.root, "gen")
        with self.assertRaisesRegex(ValueError, "Reserved"):
            self.resolve([("scope", "gen/scenario")])

    def test_missing_config_breaks_only_that_case(self):
        make_case(self.root, "gen")
        (self.root / "gen" / "config" / "conf.client.xml").unlink()
        make_legacy(self.root, "lte")
        runs = self.resolve([("scope", "gen"), ("scope", "lte")])
        self.assertEqual(runs[0].error, "Config not found: gen/config/conf.client.xml")
        self.assertIsNone(runs[1].error)


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)
        write(self.dir / "config.xml", CONFIG)
        write(self.dir / "dictionary.xml", DICTIONARY)
        write(self.dir / "step.xml", STEP)
        write(self.dir / "step.tpl", TEMPLATE)
        write(self.dir / "step.values", "# comment\nSUBSCRIBER_ID=966581105391\n")
        write(self.dir / "empty.values", "")

    def tearDown(self):
        self.temp.cleanup()

    def render(self, **kwargs):
        return ddrs_render.render_step(
            config_path=self.dir / "config.xml",
            dictionary_path=self.dir / "dictionary.xml",
            scenario_path=self.dir / "step.xml",
            endpoint=ENDPOINT,
            **kwargs,
        )

    def test_config_points_at_ocs_and_temporary_files(self):
        out = ddrs_render.patch_config(CONFIG, "192.0.2.7", "3868", True)
        self.assertIn('open-args="mode=client;dest=192.0.2.7:3868"', out)
        self.assertIn('name="external-data-file" value="external-data.csv"', out)
        self.assertIn('name="log-stat-file" value="client-stat.csv"', out)
        self.assertIn('name="number-calls" value="5"', out)

    def test_external_data_needs_the_csv_file(self):
        with self.assertRaisesRegex(ValueError, "external-data.csv"):
            ddrs_render.patch_config(CONFIG, "192.0.2.7", "3868", False)

    def test_host_that_would_break_the_dest_is_rejected(self):
        for host in ("", "a b", "x;y", 'a"b', "a&b"):
            with self.subTest(host=host), self.assertRaises(ValueError):
                ddrs_render.patch_config(CONFIG, host, "3868", True)

    def test_port_that_is_not_an_integer_is_rejected(self):
        for port in ("", "3868.0", "https"):
            with self.subTest(port=port), self.assertRaises(ValueError):
                ddrs_render.patch_config(CONFIG, "192.0.2.7", port, True)

    def test_host_with_re_syntax_is_taken_literally(self):
        # A function replacement takes host and port literally; a bad escape must not raise re.error.
        out = ddrs_render.patch_config(CONFIG, r"a\b", "3868", True)
        self.assertIn('open-args="mode=client;dest=a\\b:3868"', out)

    def test_plain_step_is_written_as_three_or_four_files(self):
        out = self.render(csv_path=self.dir / "empty.values")
        self.assertEqual(set(out.files), {"config.xml", "scenario.xml", "dictionary.xml", "external-data.csv"})
        self.assertIn(b"dest=192.0.2.7:3868", out.files["config.xml"])
        self.assertEqual(out.checkpoints, {})

    def test_template_step_uses_its_values_file(self):
        out = self.render(
            template_path=self.dir / "step.tpl",
            values_path=self.dir / "step.values",
            csv_path=self.dir / "empty.values",
        )
        self.assertIn(b'value="966581105391"', out.files["scenario.xml"])
        self.assertNotIn(b"@@", out.files["scenario.xml"])
        self.assertIn("external-data.csv", out.files)

    def test_template_without_its_value_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "SUBSCRIBER_ID"):
            self.render(template_path=self.dir / "step.tpl", values_path=self.dir / "empty.values")


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.work = Path(self.temp.name)
        self.repo = self.work / "clone"
        self.repo.mkdir()
        self.results = self.work / "allure-results"
        (self.work / ddrs_environment.ENVIRONMENT_FILE).write_text(json.dumps(ENV_DOC))
        self.env = patch.dict(
            os.environ,
            {
                "PATH": os.environ.get("PATH", ""),
                "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
                "TMP_DIR": str(self.work),
                "PROJECT_DIR": str(self.repo),
                "ALLURE_RESULTS_DIR": str(self.results),
                "ENVIRONMENT_NAME": "offline",
                "ATP_RUN_TIMEOUT_SECONDS": "300",
                "TEST_PARAMS": json.dumps({"execution_list": [{"type": "scope", "name": "gen"}]}),
            },
            clear=True,
        )
        self.env.start()
        self.which = patch("shutil.which", return_value="seagull")
        self.which.start()
        self.seen = []

    def tearDown(self):
        self.which.stop()
        self.env.stop()
        self.temp.cleanup()

    def fake_seagull(self, codes):
        pending = list(codes)

        def start(command, **kwargs):
            folder = Path(kwargs["cwd"])
            self.seen.append(
                {
                    path.name: path.read_text(encoding="utf-8", errors="replace")
                    for path in folder.iterdir()
                    if path.is_file()
                }
            )
            process = MagicMock()
            process.wait.return_value = pending.pop(0)
            process.poll.return_value = 0
            return process

        return patch.object(engine.subprocess, "Popen", side_effect=start)

    def result(self):
        files = list(self.results.glob("*-result.json"))
        self.assertEqual(len(files), 1)
        return json.loads(files[0].read_text(encoding="utf-8"))

    def test_steps_run_in_order_inside_one_allure_result(self):
        make_case(self.repo, "gen")
        with self.fake_seagull([0, 0]) as popen:
            self.assertEqual(engine.run(), 0)
        self.assertEqual(popen.call_count, 2)
        self.assertIn("dest=192.0.2.7:3868", self.seen[0]["config.xml"])
        self.assertIn("external-data.csv", self.seen[0])
        self.assertIn("ddrs.test.invalid", self.seen[1]["scenario.xml"])
        result = self.result()
        self.assertEqual(result["status"], "passed")
        self.assertEqual(
            [step["name"] for step in result["steps"]],
            [
                "Step 1: Prepare endpoint and files",
                "Step 2: 01-voice-steps-001-002.client.xml",
                "Step 3: 02-voice-steps-003-004.client.xml",
            ],
        )
        self.assertTrue(all(step["status"] == "passed" for step in result["steps"]))

    def test_first_failing_step_stops_the_rest_of_the_scenario(self):
        make_case(self.repo, "gen")
        with self.fake_seagull([1]) as popen:
            self.assertEqual(engine.run(), 1)
        popen.assert_called_once()
        result = self.result()
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["steps"][1]["status"], "failed")
        self.assertEqual(result["steps"][2]["status"], "skipped")
        self.assertIn("01-voice-steps-001-002", result["statusDetails"]["message"])

    def test_render_error_starts_no_process(self):
        folder = make_case(self.repo, "gen", template=True)
        (folder / "scenario" / "01-voice-steps-001-002.client.xml.values").write_text("")
        with self.fake_seagull([]) as popen:
            self.assertEqual(engine.run(), 2)
        popen.assert_not_called()
        result = self.result()
        self.assertEqual(result["status"], "broken")
        self.assertIn("SUBSCRIBER_ID", result["steps"][0]["statusDetails"]["message"])

    def test_template_steps_are_rendered_from_values(self):
        make_case(self.repo, "gen", template=True)
        with self.fake_seagull([0, 0]):
            self.assertEqual(engine.run(), 0)
        self.assertIn('value="966581105391"', self.seen[0]["scenario.xml"])


if __name__ == "__main__":
    unittest.main()
