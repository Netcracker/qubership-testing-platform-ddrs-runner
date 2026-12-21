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

"""Golden tests: the Python bulk renderer must reproduce the JS generator byte for byte.

The families come from tests/fixtures/bulk (a copy of shared-ddrs/bulk of the test repository, see
tests/test_families.py). Golden files come from tests/golden/make_golden.js (generator with no -3 h
shift, Session-Id masked as SESSION_ID). Each golden row keeps its inputs in row.json.
"""

import json
import re
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ddrs-tools"))

import ddrs_families as families  # noqa: E402

GOLDEN = Path(__file__).resolve().parent / "golden"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "bulk"
SESSION_ID = "ocs01.example.com;1234567890;36733440;0987654321"
SESSION_MASK = re.compile(r"ocs01\.example\.com;\d+;36733440;\d+")
FILES = ("scenario.xml", "conf.client.xml")


def golden_rows():
    return sorted(GOLDEN.glob("*/*/row.json"))


def load_row(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    return families.Row(
        timestamp=data["timestamp"],
        msisdn=data["msisdn"],
        imsi=data["imsi"],
        called=data["called"],
        host=data["host"],
        port=data["port"],
        consumption=data["consumption"],
        rating_group=data["rating_group"],
    )


class GoldenRenderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = families.load_catalog([FIXTURES])
        cls.prepared = {name: families.check(cls.catalog, name) for name in cls.catalog.variants}

    def test_golden_rows_exist_for_every_family(self):
        seen = {path.parent.parent.name for path in golden_rows()}
        self.assertEqual(seen, set(self.catalog.variants))

    def test_every_golden_row_renders_byte_for_byte(self):
        rows = golden_rows()
        self.assertGreater(len(rows), 0)
        for row_json in rows:
            scenario = row_json.parent.parent.name
            case = f"{scenario}/{row_json.parent.name}"
            with self.subTest(case=case):
                rendered = families.render(self.prepared[scenario], load_row(row_json), SESSION_ID)
                for name in FILES:
                    expected = (row_json.parent / name).read_text(encoding="utf-8")
                    actual = SESSION_MASK.sub("SESSION_ID", rendered[name].decode("utf-8"))
                    self.assertEqual(actual, expected, f"{case}/{name}")

    def test_session_id_is_only_masked_difference(self):
        row_json = GOLDEN / "voice-domestic" / "row-a" / "row.json"
        text = families.render(self.prepared["voice-domestic"], load_row(row_json), SESSION_ID)["scenario.xml"].decode(
            "utf-8"
        )
        self.assertIn(f'format="{SESSION_ID}"', text)

    def test_ntp_has_no_local_offset(self):
        self.assertEqual(families.ntp_seconds("2026-11-18 10:00:00"), 4003984800)
        self.assertEqual(families.ntp_seconds("2026-11-18 07:00:00"), 4003974000)

    def test_voice_timeline_and_usage(self):
        t0 = families.ntp_seconds("2026-11-19 23:59:30")
        self.assertEqual(families.event_timestamps("voice", t0, 125), (t0, t0 + 62, t0 + 125))
        self.assertEqual(families.call_timeout_ms("voice", 125), 125000)

    def test_data_octets_split(self):
        self.assertEqual(families.octets(1048576)["OCTETS_U_TOTAL"], 524288)
        self.assertEqual(families.octets(3000001)["OCTETS_T_OUTPUT"], 1500001)

    def test_unknown_timestamp_is_rejected(self):
        with self.assertRaises(ValueError):
            families.ntp_seconds("2026-11-18T10:00:00+03:00")


class DictionaryTest(unittest.TestCase):
    def test_dictionaries_are_well_formed_xml(self):
        # The Seagull dictionaries start with a licence comment before the XML declaration,
        # which Seagull accepts and strict XML parsers do not. Strip comments, then parse.
        for relative in ("dictionary.xml", "sms/dictionary.xml"):
            with self.subTest(name=relative):
                data = (FIXTURES / relative).read_bytes()
                ET.fromstring(re.sub(rb"<!--.*?-->", b"", data, flags=re.DOTALL).lstrip())


if __name__ == "__main__":
    unittest.main()
