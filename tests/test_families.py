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

"""Bulk families: the catalog of shared-ddrs/bulk, the template checks and the CCR sequence."""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ddrs-tools"))

import ddrs_families as families  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures" / "bulk"
EXAMPLE_BULK = ROOT / "example-tests" / "tests-ddrs" / "shared-ddrs" / "bulk"
# The normalized USAGE TYPE cells of the seven fixture variants (the former families.USAGE_TYPES table).
USAGE_KEYS = {
    "voice",
    "voicecall",
    "domesticvoice",
    "roamingvoice",
    "voiceroaming",
    "internationalvoice",
    "voiceinternational",
    "intvoice",
    "domesticvoicemt",
    "voicemt",
    "mtvoice",
    "incomingvoice",
    "data",
    "domesticdata",
    "roamingdata",
    "dataroaming",
    "sms",
    "domesticsms",
    "smsmo",
}
VARIANTS = {
    "voice-domestic",
    "voice-roaming",
    "voice-international",
    "voice-mt",
    "data-domestic",
    "data-roaming",
    "sms",
}


def copy_bulk(target):
    """A private copy of the fixture families, so a test can break one file."""
    shutil.copytree(FIXTURES, target)
    return target


def write_family(bulk, folder, document):
    path = bulk / folder
    path.mkdir(parents=True, exist_ok=True)
    (path / "family.json").write_text(json.dumps(document), encoding="utf-8")
    return path


def one_variant(kind, usage, name="x", values=None, mt=False):
    return {"kind": kind, "mt": mt, "variants": {name: {"usage_types": usage, "values": values or {}}}}


class CatalogTest(unittest.TestCase):
    def test_fixture_catalog_has_seven_variants_and_the_known_usage_types(self):
        catalog = families.load_catalog([FIXTURES])
        self.assertEqual(set(catalog.variants), VARIANTS)
        self.assertEqual(set(catalog.usage), USAGE_KEYS)
        self.assertEqual(catalog.variant_for("Domestic Data").name, "data-domestic")
        self.assertEqual(catalog.variant_for("roaming-data").name, "data-roaming")
        self.assertIsNone(catalog.variant_for("Fax"))

    def test_usage_type_matching_ignores_case_spaces_dashes_and_underscores(self):
        catalog = families.load_catalog([FIXTURES])
        self.assertEqual(catalog.variant_for("  INCOMING_voice ").name, "voice-mt")

    def test_nearer_folder_with_the_same_name_replaces_the_far_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            near = Path(tmp) / "near"
            far = Path(tmp) / "far"
            write_family(near, "sms", one_variant("sms", ["SMS"], name="sms"))
            write_family(far, "sms", one_variant("sms", ["SMS", "Domestic SMS"], name="sms-far"))
            write_family(far, "extra", one_variant("sms", ["Extra"], name="extra"))
            catalog = families.load_catalog([near, far])
            self.assertIsNone(catalog.variant_for("Domestic SMS"))
            self.assertEqual(catalog.variant_for("SMS").folder, near / "sms")
            self.assertEqual(catalog.variant_for("Extra").folder, far / "extra")

    def test_duplicate_usage_type_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            bulk = Path(tmp) / "bulk"
            write_family(bulk, "a", one_variant("sms", ["Same"], name="a"))
            write_family(bulk, "b", one_variant("sms", ["same"], name="b"))
            with self.assertRaises(families.CatalogError) as caught:
                families.load_catalog([bulk])
            self.assertIn('USAGE TYPE "same"', str(caught.exception))

    def test_duplicate_variant_name_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            bulk = Path(tmp) / "bulk"
            write_family(bulk, "a", one_variant("sms", ["One"], name="dup"))
            write_family(bulk, "b", one_variant("sms", ["Two"], name="dup"))
            with self.assertRaises(families.CatalogError) as caught:
                families.load_catalog([bulk])
            self.assertIn("variant dup is defined in", str(caught.exception))

    def test_unknown_field_empty_variants_and_mt_for_non_voice_are_errors(self):
        cases = {
            "unknown field": {"kind": "sms", "variants": {"x": {"usage_types": ["A"]}}, "surprise": 1},
            "empty variants": {"kind": "sms", "variants": {}},
            "mt for data": {"kind": "data", "mt": True, "variants": {"x": {"usage_types": ["A"]}}},
        }
        for label, document in cases.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                bulk = Path(tmp) / "bulk"
                write_family(bulk, "a", document)
                with self.assertRaises(families.CatalogError):
                    families.load_catalog([bulk])

    def test_invalid_json_is_reported_with_the_folder_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            bulk = Path(tmp) / "bulk"
            (bulk / "a").mkdir(parents=True)
            (bulk / "a" / "family.json").write_text("{not json", encoding="utf-8")
            with self.assertRaises(families.CatalogError) as caught:
                families.load_catalog([bulk])
            self.assertIn("a/family.json is not valid JSON", str(caught.exception))

    def test_no_family_at_all_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(families.CatalogError) as caught:
                families.load_catalog([Path(tmp) / "absent"])
            self.assertIn("no bulk families found", str(caught.exception))


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.bulk = copy_bulk(Path(self.temp.name) / "bulk")

    def tearDown(self):
        self.temp.cleanup()

    def check(self, name="voice-domestic"):
        return families.check(families.load_catalog([self.bulk]), name)

    def test_fixture_families_pass_the_check(self):
        catalog = families.load_catalog([FIXTURES])
        for name in VARIANTS:
            with self.subTest(name=name):
                families.check(catalog, name)

    def test_dictionary_comes_from_the_family_folder_else_the_bulk_chain(self):
        self.assertEqual(self.check("sms").dictionary, (self.bulk / "sms" / "dictionary.xml").read_bytes())
        self.assertEqual(self.check("data-domestic").dictionary, (self.bulk / "dictionary.xml").read_bytes())

    def test_missing_dictionary_names_every_place_it_looked(self):
        (self.bulk / "dictionary.xml").unlink()
        with self.assertRaises(ValueError) as caught:
            self.check("voice-roaming")
        self.assertIn("dictionary.xml not found; checked:", str(caught.exception))

    def test_unknown_token_is_an_error(self):
        path = self.bulk / "voice-domestic" / "scenario.xml.tpl"
        path.write_text(path.read_text(encoding="utf-8") + "\n@@NOT_A_TOKEN@@", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unknown token.*NOT_A_TOKEN"):
            self.check()

    def test_voice_without_cc_time_is_an_error(self):
        path = self.bulk / "voice-domestic" / "scenario.xml.tpl"
        path.write_text(path.read_text(encoding="utf-8").replace("@@CC_TIME@@", "60"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "CC_TIME"):
            self.check()

    def test_template_saved_with_a_bom_is_read(self):
        path = self.bulk / "voice-domestic" / "scenario.xml.tpl"
        path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
        self.check()

    def test_values_that_repeat_a_runner_token_are_an_error(self):
        document = json.loads((self.bulk / "voice-domestic" / "family.json").read_text(encoding="utf-8"))
        document["variants"]["voice-domestic"]["values"]["SESSION_ID"] = "x"
        (self.bulk / "voice-domestic" / "family.json").write_text(json.dumps(document), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "repeat runner token.*SESSION_ID"):
            self.check()

    def test_rating_group_may_come_from_values(self):
        self.assertIn("RATING_GROUP", self.check("data-domestic").tokens)


class CcrSequenceTest(unittest.TestCase):
    def test_fixture_sequences(self):
        catalog = families.load_catalog([FIXTURES])
        self.assertEqual(families.check(catalog, "voice-domestic").sequence, ("1", "2", "3"))
        self.assertEqual(families.check(catalog, "data-roaming").sequence, ("1", "2", "3"))
        self.assertEqual(families.check(catalog, "sms").sequence, ("4",))

    def test_two_update_requests_are_read_in_order(self):
        text = (
            "<scenario><traffic>"
            '<send><command name="CCR"><avp name="CC-Request-Type" value="1"></avp></command></send>'
            '<send><command name="CCR"><avp name="CC-Request-Type" value="2"></avp></command></send>'
            '<send><command name="CCA"><avp name="CC-Request-Type" value="9"></avp></command></send>'
            '<send><command name="CCR"><avp name="CC-Request-Type" value="2"></avp></command></send>'
            '<send><command name="CCR"><avp name="CC-Request-Type" value="3"></avp></command></send>'
            "</traffic></scenario>"
        )
        self.assertEqual(families.ccr_sequence_of(text), ("1", "2", "2", "3"))

    def test_tokens_do_not_break_the_sequence(self):
        text = (
            '<scenario><traffic><send><command name="CCR">'
            '<avp name="CC-Request-Type" value="@@X@@"></avp></command></send></traffic></scenario>'
        )
        # Every token becomes 0 before parsing, so a token-valued CC-Request-Type reads as "0" (and fails the check).
        self.assertEqual(families.ccr_sequence_of(text), ("0",))


class FixtureTest(unittest.TestCase):
    def test_fixtures_match_the_test_repository_byte_for_byte(self):
        if not EXAMPLE_BULK.is_dir():
            self.skipTest("example-tests/tests-ddrs/shared-ddrs/bulk is not in this checkout")
        left = sorted(p.relative_to(FIXTURES).as_posix() for p in FIXTURES.rglob("*") if p.is_file())
        right = sorted(p.relative_to(EXAMPLE_BULK).as_posix() for p in EXAMPLE_BULK.rglob("*") if p.is_file())
        self.assertEqual(left, right)
        for name in left:
            with self.subTest(file=name):
                self.assertEqual((FIXTURES / name).read_bytes(), (EXAMPLE_BULK / name).read_bytes())


if __name__ == "__main__":
    unittest.main()
