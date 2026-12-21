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

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ddrs-tools"))

import ddrs_contract as contract  # noqa: E402


def write(path, text="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def make_repo(root):
    for folder in ("lte-smoke", "4g-regression"):
        (root / folder).mkdir()
        for name in ("config.xml.tpl", "dictionary.xml", "scenario.xml.tpl"):
            (root / folder / name).write_text("x")
    (root / "4g-regression" / "full-scope.xml.tpl").write_text("x")
    (root / "environment-configuration").mkdir()
    (root / "docs").mkdir()  # Not a scenario folder: no scenario template.


class SelectionTests(unittest.TestCase):
    def test_empty_and_invalid_selections_are_rejected(self):
        for raw in (
            "",
            "{}",
            "{bad",
            '{"execution_list":[]}',
            '{"execution_list":[{"type":"x","name":"a"}]}',
            '{"execution_list":[{"type":"scope","name":""}]}',
            '{"execution_list":[{"type":"scope","name":"all,lte-smoke"}]}',
            '{"execution_list":[{"type":"scope","name":"a,,b"}]}',
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                contract.parse_selection(raw)

    def test_comma_names_are_split_and_quotes_tolerated(self):
        self.assertEqual(
            contract.parse_selection('\'{"execution_list":[{"type":"scope","name":"lte-smoke, 4g-regression"}]}\''),
            [("scope", "lte-smoke"), ("scope", "4g-regression")],
        )

    def test_all_is_kept_as_a_single_selection(self):
        self.assertEqual(
            contract.parse_selection('{"execution_list":[{"type":"test","name":"all"}]}'), [("test", "all")]
        )


class ResolutionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        make_repo(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def resolve(self, selections, environ=None):
        return contract.resolve_runs(self.root, selections, environ or {})

    def labels(self, selections, environ=None):
        return [run.label for run in self.resolve(selections, environ)]

    def test_scope_runs_the_folder_scenario(self):
        self.assertEqual(
            self.labels([("scope", "lte-smoke"), ("scope", "4g-regression")]),
            ["lte-smoke/scenario.xml.tpl", "4g-regression/scenario.xml.tpl"],
        )

    def test_test_runs_the_named_file(self):
        self.assertEqual(
            self.labels([("test", "4g-regression/full-scope.xml.tpl")]), ["4g-regression/full-scope.xml.tpl"]
        )

    def test_all_scope_and_all_test(self):
        self.assertEqual(
            self.labels([("scope", "all")]), ["4g-regression/scenario.xml.tpl", "lte-smoke/scenario.xml.tpl"]
        )
        self.assertEqual(
            self.labels([("test", "all")]),
            ["4g-regression/full-scope.xml.tpl", "4g-regression/scenario.xml.tpl", "lte-smoke/scenario.xml.tpl"],
        )

    def test_duplicates_are_dropped(self):
        self.assertEqual(self.labels([("scope", "lte-smoke"), ("scope", "lte-smoke")]), ["lte-smoke/scenario.xml.tpl"])

    def test_config_and_dictionary_overrides_apply_to_every_run(self):
        write(self.root / "shared" / "config.xml.tpl")
        write(self.root / "shared" / "dict.xml")
        run = self.resolve(
            [("scope", "lte-smoke")], {"DDRS_CONFIG": "shared/config.xml.tpl", "DDRS_DICTIONARY": "shared/dict.xml"}
        )[0]
        self.assertEqual(run.config, self.root / "shared" / "config.xml.tpl")
        self.assertEqual(run.dictionary, self.root / "shared" / "dict.xml")

    def test_missing_files_break_only_their_own_run(self):
        runs = self.resolve(
            [("test", "lte-smoke/missing.xml.tpl"), ("scope", "nope"), ("scope", "lte-smoke")],
            {"DDRS_CONFIG": "shared/absent.tpl"},
        )
        self.assertEqual(len(runs), 3)
        self.assertIn("Scenario template not found", runs[0].error)
        self.assertIn("Scenario template not found: nope/scenario.xml.tpl", runs[1].error)
        self.assertEqual(runs[2].error, "Config template not found: shared/absent.tpl")
        self.assertIsNone(runs[2].config)

    def test_folder_without_config_is_broken_and_others_still_run(self):
        write(self.root / "lte-copy" / "scenario.xml.tpl")
        runs = self.resolve([("scope", "lte-copy"), ("scope", "lte-smoke")])
        self.assertEqual(runs[0].label, "lte-copy/scenario.xml.tpl")
        self.assertEqual(
            runs[0].error, "Config template not found; checked: lte-copy/config.xml.tpl, shared-ddrs/config.xml.tpl"
        )
        self.assertIsNone(runs[1].error)
        self.assertIsNotNone(runs[1].config)

    def test_shared_ddrs_supplies_each_missing_file(self):
        write(self.root / "lte-copy" / "scenario.xml.tpl")
        for name in ("config.xml.tpl", "dictionary.xml", "params.py", "parameters.json"):
            write(self.root / "shared-ddrs" / name)
        run = self.resolve([("scope", "lte-copy")])[0]
        self.assertIsNone(run.error)
        shared = self.root / "shared-ddrs"
        self.assertEqual(run.config, shared / "config.xml.tpl")
        self.assertEqual(run.dictionary, shared / "dictionary.xml")
        self.assertEqual(run.params, shared / "params.py")
        self.assertEqual(run.parameters, shared / "parameters.json")

    def test_nearest_shared_ddrs_wins(self):
        scenario = "scenarios/smoke/lte-forward"
        write(self.root / scenario / "scenario.xml.tpl")
        write(self.root / "scenarios" / "smoke" / "shared-ddrs" / "config.xml.tpl")
        write(self.root / "scenarios" / "shared-ddrs" / "config.xml.tpl")
        write(self.root / "scenarios" / "shared-ddrs" / "dictionary.xml")
        write(self.root / "shared-ddrs" / "dictionary.xml")
        run = self.resolve([("scope", scenario)])[0]
        self.assertEqual(run.config, self.root / "scenarios" / "smoke" / "shared-ddrs" / "config.xml.tpl")
        self.assertEqual(run.dictionary, self.root / "scenarios" / "shared-ddrs" / "dictionary.xml")
        self.assertEqual(
            run.search,
            (
                self.root / scenario,
                self.root / "scenarios" / "smoke" / "shared-ddrs",
                self.root / "scenarios" / "shared-ddrs",
                self.root / "shared-ddrs",
            ),
        )

    def test_scenario_folder_file_beats_shared_ddrs(self):
        write(self.root / "shared-ddrs" / "config.xml.tpl")
        run = self.resolve([("scope", "lte-smoke")])[0]
        self.assertEqual(run.config, self.root / "lte-smoke" / "config.xml.tpl")

    def test_env_override_beats_folder_and_shared_files(self):
        write(self.root / "shared-ddrs" / "params.py")
        write(self.root / "tools" / "hook.py")
        write(self.root / "tools" / "params.json")
        run = self.resolve(
            [("scope", "lte-smoke")], {"DDRS_PARAMS": "tools/hook.py", "DDRS_PARAMETERS": "tools/params.json"}
        )[0]
        self.assertEqual(run.params, self.root / "tools" / "hook.py")
        self.assertEqual(run.parameters, self.root / "tools" / "params.json")

    def test_missing_env_override_breaks_only_that_run(self):
        run = self.resolve([("scope", "lte-smoke")], {"DDRS_PARAMS": "tools/none.py"})[0]
        self.assertEqual(run.error, "Params hook not found: tools/none.py")

    def test_all_ignores_shared_ddrs(self):
        write(self.root / "shared-ddrs" / "scenario.xml.tpl")
        write(self.root / "shared-ddrs" / "config.xml.tpl")
        self.assertEqual(
            self.labels([("scope", "all")]), ["4g-regression/scenario.xml.tpl", "lte-smoke/scenario.xml.tpl"]
        )

    def test_nested_scope_path_is_valid_and_found_by_all(self):
        nested = self.root / "scenarios" / "smoke" / "lte-forward"
        for name in ("config.xml.tpl", "dictionary.xml", "scenario.xml.tpl"):
            write(nested / name)
        self.assertEqual(
            self.labels([("scope", "scenarios/smoke/lte-forward")]), ["scenarios/smoke/lte-forward/scenario.xml.tpl"]
        )
        self.assertIn("scenarios/smoke/lte-forward/scenario.xml.tpl", self.labels([("scope", "all")]))

    def test_test_name_must_name_a_scenario_file_in_a_folder(self):
        for name in ("lte-smoke", "lte-smoke/config.xml.tpl", "lte-smoke/x.py", "shared-ddrs/x.xml.tpl"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.labels([("test", name)])

    def test_path_traversal_and_absolute_paths_are_rejected(self):
        for selection in [
            ("scope", ".."),
            ("scope", "../lte-smoke"),
            ("scope", "/etc"),
            ("scope", "lte-smoke\\x"),
            ("test", "../lte-smoke/scenario.xml.tpl"),
        ]:
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                self.labels([selection])

    def test_symbolic_links_are_rejected(self):
        target = self.root / "lte-smoke"
        link = self.root / "linked"
        try:
            os.symlink(target, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available on this platform")
        with self.assertRaisesRegex(ValueError, "Symbolic links"):
            self.labels([("scope", "linked")])

    def test_empty_repository_has_no_runs(self):
        with tempfile.TemporaryDirectory() as empty, self.assertRaisesRegex(ValueError, "matched no scenario"):
            contract.resolve_runs(Path(empty), [("scope", "all")], {})


if __name__ == "__main__":
    unittest.main()
