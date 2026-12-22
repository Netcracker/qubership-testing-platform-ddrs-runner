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
import shutil
import sys
import tempfile
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ddrs-tools"))

try:
    import openpyxl  # noqa: F401

    HAVE_OPENPYXL = True
except ImportError:  # system python without the bulk requirements
    HAVE_OPENPYXL = False

if not HAVE_OPENPYXL:
    raise unittest.SkipTest("openpyxl is not installed for this interpreter (bulk tests need it)")

import ddrs_bulk  # noqa: E402
import ddrs_contract  # noqa: E402
import ddrs_decode  # noqa: E402
import ddrs_families  # noqa: E402
import ddrs_xlsx  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "bulk"
ROOT = Path(__file__).resolve().parents[1]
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
PROFILE_V2 = {"version": 2, "session_id_format": "a;{random:4}", "eca": {"timezone": "+03:00"}}
CATALOG = ddrs_families.load_catalog([FIXTURES])


def row(**changes):
    values = dict(VOICE_ROW)
    values.update(changes)
    return ddrs_xlsx.Row(number=2, values=values, extras={})


def errors_for(the_row):
    """validate_row with the family of the row's USAGE TYPE, as the pipeline calls it."""
    variant = CATALOG.variant_for(the_row.values["USAGE TYPE"])
    prepared = ddrs_families.check(CATALOG, variant.name) if variant else None
    return ddrs_bulk.validate_row(the_row, variant, prepared)


class MoneyTest(unittest.TestCase):
    def test_money_text_scales_minor_units(self):
        self.assertEqual(ddrs_bulk.money_text("2000000"), "2")
        self.assertEqual(ddrs_bulk.money_text("1500000"), "1.5")
        self.assertEqual(ddrs_bulk.money_text("0"), "0")
        self.assertEqual(ddrs_bulk.money_text("1"), "0.000001")

    def test_money_matches_compares_scaled_integers(self):
        self.assertTrue(ddrs_bulk.money_matches("1", "1000000"))
        self.assertTrue(ddrs_bulk.money_matches("0.000001", "1"))
        self.assertFalse(ddrs_bulk.money_matches("1", "999999"))

    def test_money_matches_rejects_empty_charge(self):
        self.assertFalse(ddrs_bulk.money_matches("1", ""))
        self.assertFalse(ddrs_bulk.money_matches("abc", "1000000"))


class ValidateRowTest(unittest.TestCase):
    def test_valid_voice_row_has_no_errors(self):
        self.assertEqual(errors_for(row()), [])

    def test_unknown_usage_type_and_empty_cost(self):
        errors = errors_for(row(**{"USAGE TYPE": "Fax", "EVENT COST ER": ""}))
        self.assertTrue(any('unknown USAGE TYPE "Fax"' in e for e in errors))
        self.assertTrue(any("EVENT COST ER" in e for e in errors))

    def test_zero_duration_is_rejected_for_voice(self):
        self.assertTrue(any("DURATION" in e for e in errors_for(row(DURATION="0"))))

    def test_missing_account_is_rejected(self):
        self.assertTrue(any("ACCOUNT NUMBER" in e for e in errors_for(row(**{"ACCOUNT NUMBER": ""}))))

    def test_data_row_with_empty_b_passes_because_the_data_template_does_not_use_b(self):
        data_row = row(**{"USAGE TYPE": "Data", "B": "", "IMSI": "", "RG": "", "DURATION": "3000001"})
        self.assertEqual(errors_for(data_row), [])

    def test_voice_row_with_empty_b_is_rejected(self):
        self.assertIn("B is empty", errors_for(row(B="")))

    def test_letters_in_b_and_calling_number_are_accepted(self):
        self.assertEqual(errors_for(row(B="ABC-Service", **{"CALLING NUMBER": "SUBSCRIBER_A"})), [])

    def test_empty_imsi_passes_when_the_variant_does_not_use_imsi(self):
        self.assertEqual(errors_for(row(**{"USAGE TYPE": "Roaming Voice", "IMSI": ""})), [])

    def test_empty_imsi_is_rejected_when_the_template_uses_it(self):
        self.assertIn("IMSI is required for voice-domestic", errors_for(row(IMSI="")))

    def test_empty_rg_passes_when_the_variant_has_a_default_rating_group(self):
        self.assertEqual(errors_for(row(**{"USAGE TYPE": "Domestic Data", "RG": "", "DURATION": "5"})), [])

    def test_sms_row_needs_no_duration(self):
        self.assertEqual(errors_for(row(**{"USAGE TYPE": "SMS", "DURATION": "", "IMSI": ""})), [])


class JudgeSeagullTest(unittest.TestCase):
    def outcome(self, text, path=True):
        return ddrs_bulk.SeagullOutcome(
            exit_code=0, log_text=text, console_text="", log_path=Path("x.log") if path else None
        )

    def test_no_log_is_broken(self):
        verdict, _ = ddrs_bulk.judge_seagull(self.outcome("", path=False), ("1", "2", "3"))
        self.assertEqual(verdict, "broken")

    def test_console_problem_is_broken(self):
        verdict, _ = ddrs_bulk.judge_seagull(self.outcome("Fatal: Keyboard"), ("4",))
        self.assertEqual(verdict, "broken")

    def test_console_fatal_keyboard_without_a_log_is_broken(self):
        verdict, message = ddrs_bulk.judge_seagull(
            ddrs_bulk.SeagullOutcome(exit_code=1, log_text="", console_text="Fatal: Keyboard\n", log_path=None),
            ("1", "2", "3"),
        )
        self.assertEqual(verdict, "broken")
        self.assertIn("Seagull needs a real console", message)

    def test_rejected_result_code_is_failed(self):
        text = "|M| [Result-Code\n|M|   ] = [4012]\n"
        verdict, message = ddrs_bulk.judge_seagull(self.outcome(text), ("4",))
        self.assertEqual(verdict, "failed")
        self.assertIn("4012", message)

    def test_sequence_from_the_template_is_the_expected_one(self):
        text = (
            "Send [[CCR\n|M| [CC-Request-Type\n|M| ] = [1]\n|M| [Result-Code\n|M|   ] = [2001]\n"
            "Scenario Traffic passed\n"
        )
        verdict, message = ddrs_bulk.judge_seagull(self.outcome(text), ("1", "2", "3"))
        self.assertEqual(verdict, "failed")
        self.assertIn("expected [1,2,3]", message)
        verdict, _ = ddrs_bulk.judge_seagull(self.outcome(text), ("1",))
        self.assertEqual(verdict, "passed")


class WorkbookRoundTripTest(unittest.TestCase):
    def test_read_and_write_keep_input_and_fill_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "in.xlsx"
            book = openpyxl.Workbook()
            sheet = book.active
            sheet.append(list(ddrs_xlsx.HEADERS) + ["NOTE"])
            sheet.append([VOICE_ROW.get(name, "") for name in ddrs_xlsx.HEADERS] + ["keep me"])
            book.save(source)

            workbook = ddrs_xlsx.read(source)
            self.assertEqual(len(workbook.rows), 1)
            self.assertEqual(workbook.rows[0].values["B"], "112")
            self.assertEqual(workbook.extra_headers, ["NOTE"])

            target = Path(tmp) / "out.xlsx"
            ddrs_xlsx.write_result(source, target, {2: ddrs_xlsx.Outcome(status="Usage Created", tc_status="PASSED")})
            result = openpyxl.load_workbook(target).active
            headers = [cell.value for cell in result[1]]
            values = [cell.value for cell in result[2]]
            self.assertEqual(values[headers.index("STATUS")], "Usage Created")
            self.assertEqual(values[headers.index("TC STATUS")], "PASSED")
            self.assertEqual(values[headers.index("NOTE")], "keep me")
            self.assertEqual(values[headers.index("B")], "112")

    def test_optional_and_output_columns_may_be_absent(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "minimal.xlsx"
            book = openpyxl.Workbook()
            sheet = book.active
            columns = list(ddrs_xlsx.REQUIRED_HEADERS)
            sheet.append(columns)
            sheet.append([VOICE_ROW[name] for name in columns])
            book.save(source)

            workbook = ddrs_xlsx.read(source)
            self.assertEqual(workbook.rows[0].values["A"], "")
            self.assertEqual(workbook.rows[0].values["EVENT TYPE"], "")
            self.assertNotIn("STATUS", workbook.headers)

            target = Path(tmp) / "out.xlsx"
            ddrs_xlsx.write_result(source, target, {2: ddrs_xlsx.Outcome(status="Failed", tc_status="FAILED")})
            result = openpyxl.load_workbook(target).active
            headers = [cell.value for cell in result[1]]
            self.assertEqual(headers[: len(columns)], columns)
            self.assertEqual(headers[len(columns) :], list(ddrs_xlsx.OUTPUT_HEADERS))
            self.assertEqual(result.cell(row=2, column=headers.index("STATUS") + 1).value, "Failed")

    def test_missing_required_column_is_a_schema_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "no-b.xlsx"
            book = openpyxl.Workbook()
            book.active.append([name for name in ddrs_xlsx.REQUIRED_HEADERS if name != "B"])
            book.save(source)
            with self.assertRaises(ddrs_xlsx.SchemaError) as caught:
                ddrs_xlsx.read(source)
            self.assertIn("missing column(s): B", caught.exception.messages)


class ProfileTest(unittest.TestCase):
    def write(self, data):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as handle:
            json.dump(data, handle)
        return Path(handle.name)

    def base(self, **changes):
        data = dict(PROFILE_V2)
        data.update(changes)
        return data

    def test_valid_profile_loads_with_timing_defaults(self):
        profile = ddrs_bulk.load_profile(self.write(self.base()))
        self.assertEqual(profile.eca_offset_hours, 3)
        self.assertEqual(profile.timing["pause_seconds"], 1)

    def test_unknown_field_is_rejected(self):
        with self.assertRaises(ValueError):
            ddrs_bulk.load_profile(self.write(self.base(surprise=1)))

    def test_bad_timezone_is_rejected(self):
        with self.assertRaises(ValueError):
            ddrs_bulk.load_profile(self.write(self.base(eca={"timezone": "+03:30"})))

    def test_version_1_is_rejected_with_the_migration_hint(self):
        with self.assertRaisesRegex(ValueError, 'version 1 is no longer supported.*"eca"'):
            ddrs_bulk.load_profile(
                self.write({"version": 1, "timezone": "+03:00", "session_id_format": "a;{random:4}"})
            )

    def test_eca_timezone_is_required(self):
        with self.assertRaises(ValueError):
            ddrs_bulk.load_profile(self.write(self.base(eca={})))

    def test_scenarios_and_top_level_timezone_are_rejected(self):
        with self.assertRaises(ValueError):
            ddrs_bulk.load_profile(self.write(self.base(scenarios={"voice-domestic": {}})))
        with self.assertRaises(ValueError):
            ddrs_bulk.load_profile(self.write(self.base(timezone="+03:00")))


class EventClockTest(unittest.TestCase):
    def clock(self, start, *moments):
        times = iter(moments)
        return ddrs_bulk.EventClock(start, now=lambda: next(times))

    def test_offset_is_converted_to_utc(self):
        moment = datetime(2026, 11, 20, 8, 0, tzinfo=UTC)
        clock = self.clock("2026-11-17T16:00:00+03:00", moment)
        self.assertEqual(clock.next(), "2026-11-17 13:00:00")

    def test_z_suffix_is_utc(self):
        moment = datetime(2026, 11, 20, 8, 0, tzinfo=UTC)
        self.assertEqual(self.clock("2026-11-17T13:00:00Z", moment).next(), "2026-11-17 13:00:00")

    def test_later_rows_advance_by_the_real_time_elapsed(self):
        first = datetime(2026, 11, 20, 8, 0, tzinfo=UTC)
        clock = self.clock("2026-11-17T16:00:00+03:00", first, datetime(2026, 11, 20, 8, 0, 10, tzinfo=UTC))
        self.assertEqual(clock.next(), "2026-11-17 13:00:00")
        self.assertEqual(clock.next(), "2026-11-17 13:00:10")

    def test_start_without_offset_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "must include an offset"):
            ddrs_bulk.EventClock("2026-11-17T16:00:00", now=lambda: datetime.now(UTC))

    def test_start_that_is_not_a_time_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "is not a time"):
            ddrs_bulk.EventClock("yesterday", now=lambda: datetime.now(UTC))


class ContractBulkScopeTest(unittest.TestCase):
    def test_folder_with_workbook_is_bulk_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            # resolved, like the production callers pass root in, so _safe_path containment holds
            root = Path(tmp).resolve()
            (root / "usage").mkdir()
            (root / "usage" / "fre.xlsx").write_bytes(b"x")
            (root / "usage" / "~$fre.xlsx").write_bytes(b"x")
            found = ddrs_contract._discover(root, "scope")
            self.assertEqual(found, [("usage", "usage/fre.xlsx")])

    def test_scope_can_name_one_workbook(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "usage").mkdir()
            (root / "usage" / "fre.xlsx").write_bytes(b"x")
            (root / "usage" / "other.xlsx").write_bytes(b"x")
            self.assertEqual(ddrs_contract._plan(root, "scope", "usage/fre.xlsx"), [("usage", "usage/fre.xlsx")])

    def test_template_folder_is_not_bulk(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "gen").mkdir()
            (root / "gen" / "scenario.xml.tpl").write_text("x")
            (root / "gen" / "fre.xlsx").write_bytes(b"x")
            self.assertEqual(ddrs_contract._discover(root, "scope"), [("gen", "gen/scenario.xml.tpl")])

    def test_families_are_the_shared_bulk_folders_of_the_chain_nearest_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            # resolved, like resolve_runs passes root in, so _safe_path containment holds
            root = Path(tmp).resolve()
            for relative in ("Seagull/diameter-env/shared-ddrs/bulk", "Seagull/shared-ddrs/bulk", "shared-ddrs/bulk"):
                (root / relative).mkdir(parents=True)
            (root / "Seagull" / "diameter-env" / "bulk-usage").mkdir(parents=True)
            (root / "Seagull" / "diameter-env" / "bulk-usage" / "fre.xlsx").write_bytes(b"x")
            (root / "Seagull" / "shared-ddrs" / "ddrs-profile.json").write_text("{}")
            run = ddrs_contract._bulk_run(
                root, "Seagull/diameter-env/bulk-usage", "Seagull/diameter-env/bulk-usage/fre.xlsx", {"profile": ""}
            )
            self.assertEqual(
                run.bulk.families,
                (
                    root / "Seagull/diameter-env/shared-ddrs/bulk",
                    root / "Seagull/shared-ddrs/bulk",
                    root / "shared-ddrs/bulk",
                ),
            )


class ExecuteTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.profile = self.root / "ddrs-profile.json"
        self.profile.write_text(json.dumps(PROFILE_V2), encoding="utf-8")
        self.results = self.root / "results"
        self.results.mkdir()
        self.peer = {"OCS_HOST": "127.0.0.1", "OCS_PORT": "3868"}
        self.now = lambda: datetime(2026, 11, 19, 12, 0, tzinfo=UTC)

    def tearDown(self):
        self.temp.cleanup()

    def workbook(self, rows):
        source = self.root / "fre.xlsx"
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.append(list(ddrs_xlsx.HEADERS))
        for values in rows:
            sheet.append([values.get(name, "") for name in ddrs_xlsx.HEADERS])
        book.save(source)
        return source

    def run_execute(self, source, families, seagull, eca=None):
        run = ddrs_contract.Run(
            folder="usage",
            scenario=source,
            config=None,
            dictionary=None,
            params=None,
            parameters=None,
            bulk=ddrs_contract.Bulk(workbook=source, profile=self.profile, families=families),
        )
        eca = eca or MagicMock()
        with (
            patch.object(ddrs_bulk.ddrs_allure, "write_cases") as write_cases,
            patch.object(ddrs_bulk.ddrs_allure, "publish_workbook"),
        ):
            statuses = ddrs_bulk.execute(
                run,
                self.peer,
                {},
                self.results,
                [],
                deadline=10**12,
                seagull_timeout=5,
                links={},
                now=self.now,
                sleep=lambda _s: None,
                eca=eca,
                seagull=seagull,
            )
        return statuses, write_cases.call_args[0][3], eca

    def test_missing_seagull_log_marks_row_broken_and_never_calls_eca(self):
        source = self.workbook([VOICE_ROW])
        seagull = MagicMock(
            return_value=ddrs_bulk.SeagullOutcome(exit_code=1, log_text="", console_text="", log_path=None)
        )
        statuses, _cases, eca = self.run_execute(source, (FIXTURES,), seagull)
        self.assertEqual(statuses, ["broken"])
        eca.query_day.assert_not_called()

    def test_broken_family_breaks_its_rows_and_the_other_rows_still_run(self):
        bulk = Path(tempfile.mkdtemp(dir=self.root)) / "bulk"
        shutil.copytree(FIXTURES, bulk)
        voice_template = bulk / "voice-domestic" / "scenario.xml.tpl"
        voice_template.write_text(voice_template.read_text(encoding="utf-8") + "\n@@NOT_A_TOKEN@@", encoding="utf-8")
        sms_row = dict(VOICE_ROW, **{"USAGE TYPE": "SMS", "DURATION": "", "IMSI": ""})
        source = self.workbook([VOICE_ROW, sms_row])
        seagull = MagicMock(
            return_value=ddrs_bulk.SeagullOutcome(exit_code=1, log_text="", console_text="", log_path=None)
        )
        statuses, cases, _eca = self.run_execute(source, (bulk,), seagull)
        self.assertEqual(statuses, ["broken", "broken"])
        self.assertEqual(seagull.call_count, 1)
        first = next(case for case in cases if case["id"] == "row-2")
        self.assertIn("family voice-domestic:", first["message"])
        self.assertIn("NOT_A_TOKEN", first["message"])
        second = next(case for case in cases if case["id"] == "row-3")
        self.assertIn("no log produced", second["message"])

    def test_console_log_is_attached_when_no_usage_log_exists(self):
        source = self.workbook([VOICE_ROW])
        seagull = MagicMock(
            return_value=ddrs_bulk.SeagullOutcome(
                exit_code=1, log_text="", console_text="Unable to open file logs/usage\n", log_path=None
            )
        )
        statuses, cases, _eca = self.run_execute(source, (FIXTURES,), seagull)
        self.assertEqual(statuses, ["broken"])
        self.assertEqual([item["name"] for item in cases[0]["attachments"]], ["scenario.xml", "console.log"])
        self.assertIn("Seagull could not open its log file", cases[0]["message"])

    def test_exhausted_peer_retries_mark_the_row_broken_not_failed(self):
        source = self.workbook([VOICE_ROW])
        conflict = ddrs_bulk.SeagullOutcome(
            exit_code=0, log_text="|M| [Result-Code\n|M|   ] = [5012]\n", console_text="", log_path=Path("x.log")
        )
        seagull = MagicMock(return_value=conflict)
        statuses, cases, _eca = self.run_execute(source, (FIXTURES,), seagull)
        self.assertEqual(statuses, ["broken"])
        self.assertEqual(seagull.call_count, 1 + len(ddrs_bulk.PEER_RETRY_DELAYS))
        self.assertEqual(cases[0]["status"], "broken")
        self.assertIn("still holds the previous peer", cases[0]["message"])
        self.assertIn(f"(after {1 + len(ddrs_bulk.PEER_RETRY_DELAYS)} attempts)", cases[0]["message"])

    def test_invalid_family_breaks_the_whole_workbook_once(self):
        bulk = Path(tempfile.mkdtemp(dir=self.root)) / "bulk"
        (bulk / "a").mkdir(parents=True)
        (bulk / "a" / "family.json").write_text("{not json", encoding="utf-8")
        source = self.workbook([VOICE_ROW])
        seagull = MagicMock()
        statuses, cases, _eca = self.run_execute(source, (bulk,), seagull)
        self.assertEqual(statuses, ["broken"])
        seagull.assert_not_called()
        self.assertEqual(cases[0]["name"], "Workbook")
        self.assertTrue(cases[0]["message"].startswith("Bulk families are invalid"))


class PeerConflictTest(unittest.TestCase):
    def outcome(self, text):
        return ddrs_bulk.SeagullOutcome(exit_code=0, log_text=text, console_text="", log_path=Path("x.log"))

    def test_conflict_before_any_ccr_is_retryable(self):
        self.assertTrue(ddrs_bulk.peer_conflict(self.outcome("|M| [Result-Code\n|M|   ] = [5012]\n")))

    def test_conflict_after_a_ccr_is_not_retried(self):
        text = "Send [[CCR\n|M| [CC-Request-Type\n|M| ] = [1]\n|M| [Result-Code\n|M|   ] = [5012]\n"
        self.assertFalse(ddrs_bulk.peer_conflict(self.outcome(text)))

    def test_other_rejections_are_not_retried(self):
        self.assertFalse(ddrs_bulk.peer_conflict(self.outcome("|M| [Result-Code\n|M|   ] = [4012]\n")))

    def test_retry_delays_are_bounded(self):
        self.assertEqual(ddrs_bulk.PEER_RETRY_DELAYS, (10, 20, 40))


class RealLogPinsTest(unittest.TestCase):
    """Verdict functions and decode_log, pinned to a captured bulk log (timelog format).

    The fixture is a real bulk session of the Example environment: CER/CEA, CCR-I/CCA-I, CCR-U/CCA-U
    and CCR-T/CCA-T with Result-Code 2001 everywhere. The engine's captured session id comes from
    the notimelog log (tests/test_engine.py).
    """

    LOG = (ROOT / "tests" / "fixtures" / "logs" / "seagull-bulk-timelog.log").read_text(encoding="utf-8")
    DICTIONARY = (ROOT / "tests" / "fixtures" / "bulk" / "dictionary.xml").read_bytes()

    def test_ccr_sequence_of_the_captured_log_is_initial_update_termination(self):
        self.assertEqual(ddrs_bulk.ccr_sequence(self.LOG), ["1", "2", "3"])

    def test_result_codes_of_the_captured_log_are_all_2001(self):
        self.assertEqual(ddrs_bulk.result_codes(self.LOG), [2001] * 7)

    def test_decode_log_titles_of_the_captured_log(self):
        dictionary = ddrs_decode.load_dictionary(self.DICTIONARY)
        titles = [title for title, _xml in ddrs_decode.decode_log(self.LOG, dictionary)]
        self.assertEqual(
            titles,
            [
                "001 sent CER",
                "001 received CEA",
                "002 sent CCR-I",
                "002 received CCA-I",
                "003 sent CCR-U",
                "003 received CCA-U",
                "004 sent CCR-T",
                "004 received CCA-T",
            ],
        )

    def test_the_decoded_ccr_i_carries_the_request_type_and_the_session_id(self):
        dictionary = ddrs_decode.load_dictionary(self.DICTIONARY)
        decoded = dict(ddrs_decode.decode_log(self.LOG, dictionary))
        root = ElementTree.fromstring(decoded["002 sent CCR-I"])
        names = [child.tag for child in root]
        self.assertIn("CC-Request-Type", names)
        self.assertIn("Session-Id", names)
        values = {child.tag: child.text for child in root}
        self.assertEqual(values["CC-Request-Type"], "1")

    def test_a_notimelog_log_decodes_to_nothing_and_verdict_functions_still_work(self):
        # The engine-style log (message lines starting with |M|) is not decoded; the verdict
        # functions read the text position-independently, so they still work.
        notimelog = (ROOT / "tests" / "fixtures" / "logs" / "seagull-bulk-notimelog.log").read_text(encoding="utf-8")
        dictionary = ddrs_decode.load_dictionary(self.DICTIONARY)
        self.assertEqual(ddrs_decode.decode_log(notimelog, dictionary), [])
        self.assertEqual(ddrs_bulk.ccr_sequence(notimelog), ["1", "2", "3"])
        self.assertEqual(ddrs_bulk.result_codes(notimelog), [2001] * 7)


class CostCheckFloorTest(unittest.TestCase):
    """With the run budget already used up, ECA is still asked at least MIN_ECA_QUERIES times."""

    def make_pipeline(self, eca):
        pipeline = ddrs_bulk.Pipeline.__new__(ddrs_bulk.Pipeline)
        pipeline.profile = SimpleNamespace(
            eca_offset_hours=3, timing={"poll_budget_seconds": 300, "poll_interval_seconds": 10}
        )
        pipeline.eca = eca
        pipeline.now = lambda: datetime(2026, 11, 19, 12, 0, tzinfo=UTC)
        pipeline.sleep = MagicMock()
        pipeline.deadline = time.monotonic() - 1  # budget already used up
        return pipeline

    def test_budget_used_up_still_queries_eca_before_marking_not_checked(self):
        eca = MagicMock()
        eca.query_day.return_value = SimpleNamespace(ok=True, events=[], body=None, fault=None)
        pipeline = self.make_pipeline(eca)
        state = MagicMock(session_id="sess-1", timestamp="2026-11-19 12:00:00")

        pipeline._validate_group("acc", "2026-11-19", [state])

        self.assertEqual(eca.query_day.call_count, ddrs_bulk.MIN_ECA_QUERIES)
        state.broken.assert_called_once()
        self.assertIn("ATP_RUN_TIMEOUT_SECONDS", state.broken.call_args[0][1])

    def test_rating_wait_is_not_cut_to_zero_when_budget_is_used_up(self):
        eca = MagicMock()
        eca.query_day.return_value = SimpleNamespace(ok=True, events=[], body=None, fault=None)
        pipeline = self.make_pipeline(eca)
        pipeline.profile.timing["rating_wait_seconds"] = 120
        state = MagicMock(pending=True, timestamp="2026-11-19 12:00:00", session_id="sess-1")
        state.row.values = {"ACCOUNT NUMBER": "acc"}
        pipeline.states = [state]

        with patch.object(ddrs_bulk, "log"), patch.object(ddrs_bulk.ddrs_eca, "local_day", return_value="2026-11-19"):
            pipeline._validate_costs()

        pipeline.sleep.assert_any_call(ddrs_bulk.MIN_RATING_WAIT_SECONDS)
        self.assertEqual(eca.query_day.call_count, ddrs_bulk.MIN_ECA_QUERIES)


class CaseAttachmentTest(unittest.TestCase):
    def case_for(self, status):
        with tempfile.TemporaryDirectory() as tmp:
            pipeline = ddrs_bulk.Pipeline.__new__(ddrs_bulk.Pipeline)
            pipeline.work = Path(tmp)
            state = ddrs_bulk.RowState(row=row())
            state.attach("seagull.log", "CCR-I session")
            state.status = status
            return pipeline._case(state)

    def test_no_eca_response_attachment(self):
        def names(case):
            return [a["name"] for a in case["attachments"]]

        for status in ("passed", "failed", "broken"):
            with self.subTest(status=status):
                self.assertNotIn("ECA response", names(self.case_for(status)))
                self.assertIn("seagull.log", names(self.case_for(status)))


if __name__ == "__main__":
    unittest.main()
