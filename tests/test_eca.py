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

"""ECA read-back, pinned to a captured queryEventsSuper_2 response of the Example environment.

The fixture (tests/fixtures/eca/eca-response.xml) carries four costed events with ECA-zone local
eventDtm (+03:00) and 99 event attributes, of which index 67 is the Session-Id and index 40 the
allowance name. Every assertion here was read out of that capture.
"""

import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ddrs-tools"))

import ddrs_eca  # noqa: E402

RESPONSE = (ROOT / "tests" / "fixtures" / "eca" / "eca-response.xml").read_text(encoding="utf-8")
EVENTS = ddrs_eca.split_events(RESPONSE)
SESSION_IDS = [
    "node0001.ocs.example.com;4615771653;10000000;2936755192",
    "node0001.ocs.example.com;8610638058;10000000;4112858317",
    "node0001.ocs.example.com;0299183575;10000000;4004038408",
    "node0001.ocs.example.com;2562604932;10000000;7581660696",
]


class SplitEventsTest(unittest.TestCase):
    def test_the_captured_response_has_four_event_blocks(self):
        self.assertEqual(len(EVENTS), 4)

    def test_self_closing_array_yields_no_events(self):
        body = "<ns1:result><ns1:costedEventDataArray/></ns1:result>"
        self.assertEqual(ddrs_eca.split_events(body), [])

    def test_missing_array_yields_no_events(self):
        self.assertEqual(ddrs_eca.split_events("<ns1:result></ns1:result>"), [])

    def test_open_array_without_blocks_is_a_malformed_response(self):
        body = "<ns1:result><ns1:costedEventDataArray><ns1:accountData/></ns1:costedEventDataArray></ns1:result>"
        with self.assertRaisesRegex(ValueError, "without event blocks"):
            ddrs_eca.split_events(body)

    def test_open_array_without_closing_tag_is_a_malformed_response(self):
        body = "<ns1:result><ns1:costedEventDataArray><ns1:a></ns1:result>"
        with self.assertRaisesRegex(ValueError, "without a closing tag"):
            ddrs_eca.split_events(body)

    def test_attribute_less_event_blocks_are_split(self):
        body = "<ns1:costedEventDataArray><ns9:a></ns9:a><ns10:a></ns10:a></ns1:costedEventDataArray>"
        self.assertEqual(len(ddrs_eca.split_events(body)), 2)


class ParseEventTest(unittest.TestCase):
    def test_every_captured_event_carries_ninety_nine_attributes(self):
        for index, block in enumerate(EVENTS):
            session_id = SESSION_IDS[index]
            with self.subTest(session_id=session_id):
                self.assertEqual(len(ddrs_eca.parse_event(block)["attributes"]), 99)

    def test_event_dtm_is_eca_zone_local_with_the_offset(self):
        for index, stamp in enumerate(("2026-12-22T18:09:43.000+03:00", "2026-12-22T18:17:59.000+03:00")):
            with self.subTest(stamp=stamp):
                self.assertEqual(ddrs_eca.parse_event(EVENTS[index])["eventDtm"], stamp)

    def test_the_captured_events_are_free_calls(self):
        for index, block in enumerate(EVENTS):
            session_id = SESSION_IDS[index]
            with self.subTest(session_id=session_id):
                self.assertEqual(ddrs_eca.parse_event(block)["eventCostMny"], "0")


class EventAttributesTest(unittest.TestCase):
    def test_index_67_holds_the_session_id_of_each_event(self):
        for index, block in enumerate(EVENTS):
            session_id = SESSION_IDS[index]
            with self.subTest(session_id=session_id):
                self.assertEqual(ddrs_eca.event_session_id(ddrs_eca.parse_event(block)), session_id)

    def test_the_exact_session_id_wins_over_the_index(self):
        event = ddrs_eca.parse_event(EVENTS[0])
        self.assertEqual(ddrs_eca.event_session_id(event, SESSION_IDS[0]), SESSION_IDS[0])

    def test_index_40_holds_the_allowance_and_an_empty_one_is_no_bucket(self):
        for index, block in enumerate(EVENTS):
            session_id = SESSION_IDS[index]
            with self.subTest(session_id=session_id):
                self.assertEqual(ddrs_eca.event_bucket(ddrs_eca.parse_event(block)), "")


class FindEventForSessionTest(unittest.TestCase):
    def setUp(self):
        self.parsed = [ddrs_eca.parse_event(block) for block in EVENTS]

    def test_the_session_id_selects_its_event(self):
        for index, session_id in enumerate(SESSION_IDS):
            with self.subTest(session_id=session_id):
                self.assertIs(ddrs_eca.find_event_for_session(self.parsed, session_id), self.parsed[index])

    def test_no_session_id_selects_nothing(self):
        self.assertIsNone(ddrs_eca.find_event_for_session(self.parsed, ""))
        self.assertIsNone(ddrs_eca.find_event_for_session(self.parsed, "node0001.ocs.example.com;0;0;0"))

    def test_several_matches_prefer_the_event_dtm_shifted_into_the_eca_zone(self):
        # Two events share one Session-Id; the runner's stamp is UTC 15:17:59 and the wanted event
        # carries eventDtm 18:17:59 +03:00. The zone shift picks the second event; without it the
        # code fell back to the first match.
        same_session = EVENTS[1].replace(SESSION_IDS[1], SESSION_IDS[0])
        picked = ddrs_eca.find_event_for_session(
            [ddrs_eca.parse_event(EVENTS[0]), ddrs_eca.parse_event(same_session)],
            SESSION_IDS[0],
            "2026-12-22 15:17:59",
            offset_hours=3,
        )
        self.assertEqual(picked["eventDtm"], "2026-12-22T18:17:59.000+03:00")


class LocalDayTest(unittest.TestCase):
    def test_the_day_of_a_utc_stamp_moves_by_the_eca_offset(self):
        self.assertEqual(ddrs_eca.local_day("2026-12-22 21:30:00", 3), "2026-12-23")
        self.assertEqual(ddrs_eca.local_day("2026-12-22 21:30:00", -3), "2026-12-22")

    def test_the_window_of_one_day_ends_one_minute_before_the_next_midnight(self):
        now = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
        start, end = ddrs_eca.day_window("2026-12-22", now, 3)
        self.assertEqual(start, "2026-12-22T00:00:00.000+03:00")
        self.assertEqual(end, "2026-12-22T23:59:00.000+03:00")


if __name__ == "__main__":
    unittest.main()
