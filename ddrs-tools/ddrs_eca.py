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

"""ECA costed-event read-back (SOAP queryEventsSuper_2). Port of bulk-usage/lib/eca-client.js.

Behaviour kept from the JavaScript client:
  - the server is Axis and REQUIRES a SOAPAction header; an empty value ("") is accepted;
  - maxRows is capped at 1024 (the server rejects more);
  - fromDtm may not be later than the server clock, so the window start is clamped to "now";
  - times are sent in the ECA zone as ISO-8601 with an explicit offset, e.g. +03:00.

The regular expressions and attribute indexes are pinned by tests/test_eca.py against a captured
response of the Example environment. The eventDtm values of the response are ECA-zone local (the
capture carries +03:00), while the runner's stamps are UTC; find_event_for_session shifts the
stamp into the ECA zone before comparing.
"""

import base64
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

ECA_PATH = "/eca-webservices/services/ECAEventPort"
MAX_ROWS = 1024
SESSION_ATTRIBUTE_INDEX = 67  # conventional slot of the Session-Id when the exact match fails
BUCKET_ATTRIBUTE_INDEX = 40  # allowance name; "NULL" or empty means no bucket
NS = {
    "soapenv": "http://schemas.xmlsoap.org/soap/envelope/",
    "w": "urn:Convergys-Interface-ECA-Event-WSDL",
    "e": "urn:Convergys-Interface-ECA-Event",
    "a": "urn:Convergys-Interface-ECA-Account",
}


class EcaError(RuntimeError):
    """The ECA server could not be reached or answered with an unusable response."""


@dataclass
class EcaResult:
    ok: bool
    events: list[dict] = field(default_factory=list)
    fault: str = ""
    body: str = ""
    window: tuple = ("", "")


def eca_iso(moment, offset_hours):
    """ISO-8601 in the ECA zone, e.g. 2026-11-05T00:00:00.000+03:00 (moment is aware UTC)."""
    local = moment + timedelta(hours=offset_hours)
    sign = "+" if offset_hours >= 0 else "-"
    return f"{local:%Y-%m-%dT%H:%M:%S}.000{sign}{abs(offset_hours):02d}:00"


def day_window(day, now, offset_hours):
    """Window covering one day ("YYYY-MM-DD") in the ECA zone.

    The start is clamped to now (the server refuses a future start); the end is one minute
    before the next local midnight.
    """
    midnight = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=UTC) - timedelta(hours=offset_hours)
    end = midnight + timedelta(hours=24) - timedelta(minutes=1)
    start = min(midnight, now)
    return eca_iso(start, offset_hours), eca_iso(end, offset_hours)


def envelope(account, from_dtm, to_dtm, max_rows):
    if not (account.isdigit() and 0 < max_rows <= MAX_ROWS):
        raise ValueError("ECA account must be digits and maxRows must be 1..1024")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<soapenv:Envelope xmlns:soapenv="{NS["soapenv"]}" xmlns:urn="{NS["w"]}" xmlns:urn1="{NS["e"]}" xmlns:urn4="{NS["a"]}">
  <soapenv:Header/>
  <soapenv:Body>
    <urn:queryEventsSuper_2>
      <urn1:accountPK><urn4:accountNum>{account}</urn4:accountNum></urn1:accountPK>
      <urn1:fromDtm>{from_dtm}</urn1:fromDtm>
      <urn1:toDtm>{to_dtm}</urn1:toDtm>
      <urn1:maxRows>{max_rows}</urn1:maxRows>
      <urn1:unbilledEventsOnlyBoo>false</urn1:unbilledEventsOnlyBoo>
    </urn:queryEventsSuper_2>
  </soapenv:Body>
</soapenv:Envelope>"""


def decode_entities(text):
    for source, target in (("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&apos;", "'"), ("&amp;", "&")):
        text = text.replace(source, target)
    return text


def tag(block, name):
    """Text of the first <prefix:name>...</prefix:name> in block, or ''."""
    match = re.search(rf"<[A-Za-z0-9]*:?{name}>([\s\S]*?)</[A-Za-z0-9]*:?{name}>", block)
    return decode_entities(match.group(1)).strip() if match else ""


def fault_string(body):
    match = re.search(r"<faultstring>([\s\S]*?)</faultstring>", body)
    return decode_entities(match.group(1)).strip() if match else ""


def split_events(body):
    """One raw block per costed event, attribute-less (self-closing included) `<ns:a>` blocks included.

    A self-closing or missing array yields [] (no events that day). An open array without event
    blocks, or without a closing tag, is a malformed response and raises ValueError.
    """
    open_tag = re.search(r"<([A-Za-z0-9]+):costedEventDataArray(\s*/)?>", body)
    if not open_tag or open_tag.group(2):
        return []
    start = open_tag.end()
    close = body.find(f"</{open_tag.group(1)}:costedEventDataArray>", start)
    if close == -1:
        raise ValueError("ECA response has a costedEventDataArray without a closing tag")
    inner = body[start:close]
    starts = [m.start() for m in re.finditer(r"<([A-Za-z0-9]+):a(?:\s[^>]*)?/?>", inner)]
    if not starts:
        raise ValueError("ECA response has a costedEventDataArray without event blocks")
    blocks = []
    for index, begin in enumerate(starts):
        end = starts[index + 1] if index + 1 < len(starts) else len(inner)
        blocks.append(inner[begin:end])
    return blocks


def parse_event(block):
    attributes = [
        decode_entities(m.group(1)).strip()
        for m in re.finditer(r"<[A-Za-z0-9]+:eventAttributes>([\s\S]*?)</[A-Za-z0-9]+:eventAttributes>", block)
    ]
    return {
        "accountNum": tag(block, "accountNum"),
        "eventSeq": tag(block, "eventSeq"),
        "eventDtm": tag(block, "eventDtm"),
        "eventCostMny": tag(block, "eventCostMny"),  # AR: charged after discounts
        "preDiscountedCostMny": tag(block, "preDiscountedCostMny"),  # ER side: before discounts
        "attributes": attributes,
    }


def event_session_id(event, expected=None):
    if expected and expected in event["attributes"]:
        return expected
    attributes = event["attributes"]
    return attributes[SESSION_ATTRIBUTE_INDEX] if len(attributes) > SESSION_ATTRIBUTE_INDEX else ""


def event_bucket(event):
    attributes = event["attributes"]
    name = attributes[BUCKET_ATTRIBUTE_INDEX] if len(attributes) > BUCKET_ATTRIBUTE_INDEX else ""
    return "" if name in ("", "NULL") else name


def find_event_for_session(events, session_id, event_dtm=None, offset_hours=0):
    """The event carrying the Session-Id; when several match, prefer the one with the same timestamp.

    event_dtm is the runner's UTC "YYYY-MM-DD HH:MM:SS" stamp and offset_hours the ECA zone: the
    eventDtm values of the response are ECA-zone local (the captured Example response carries
    +03:00), so the stamp is shifted into that zone before the comparison.
    """
    if not session_id:
        return None
    matches = [e for e in events if event_session_id(e, session_id) == session_id]
    if len(matches) > 1 and event_dtm:
        moment = datetime.strptime(event_dtm, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
        wanted = (moment + timedelta(hours=offset_hours)).strftime("%Y-%m-%dT%H:%M:%S")
        for event in matches:
            if event["eventDtm"].startswith(wanted):
                return event
    return matches[0] if matches else None


class EcaClient:
    def __init__(self, host, port, username, password, offset_hours, timeout=180):
        if not host or not str(port).isdigit():
            raise ValueError("ECA host and numeric port are required")
        self.url = f"http://{host}:{port}{ECA_PATH}"
        self.username = username
        self.password = password
        self.offset_hours = offset_hours
        self.timeout = timeout

    def _post(self, xml):
        token = base64.b64encode(f"{self.username}:{self.password}".encode()).decode("ascii")
        request = urllib.request.Request(
            self.url,
            data=xml.encode("utf-8"),
            method="POST",
            headers={"Content-Type": "text/xml; charset=utf-8", "SOAPAction": '""', "Authorization": f"Basic {token}"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.status, response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode("utf-8", "replace")
        except (urllib.error.URLError, OSError) as error:
            raise EcaError(f"ECA request failed: {error}") from error

    def query_day(self, account, day, now=None, max_rows=MAX_ROWS):
        """Costed events of one account for one day ("YYYY-MM-DD" in the ECA zone)."""
        now = now or datetime.now(UTC)
        from_dtm, to_dtm = day_window(day, now, self.offset_hours)
        try:
            status, body = self._post(envelope(account, from_dtm, to_dtm, min(max_rows, MAX_ROWS)))
        except EcaError as error:
            return EcaResult(ok=False, fault=str(error), window=(from_dtm, to_dtm))
        if status != 200 or "<faultstring>" in body:
            fault = fault_string(body) or f"HTTP {status}"
            return EcaResult(ok=False, fault=fault, body=body, window=(from_dtm, to_dtm))
        events = [parse_event(block) for block in split_events(body)]
        return EcaResult(ok=True, events=events, body=body, window=(from_dtm, to_dtm))


def local_day(timestamp, offset_hours):
    """Day ("YYYY-MM-DD") in the ECA zone of a UTC "YYYY-MM-DD HH:MM:SS" timestamp."""
    moment = datetime.strptime(timestamp, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
    return (moment + timedelta(hours=offset_hours)).strftime("%Y-%m-%d")
