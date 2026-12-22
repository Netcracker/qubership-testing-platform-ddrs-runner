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

"""Bulk usage pipeline: one workbook (schema v2) -> Seagull usages -> ECA cost check -> results.

Port of bulk-usage/bulk-runner.js (phases, Seagull checks, cost verdict) into the runner.

Stages:
  1. read and validate the workbook (every row, every error at once); invalid rows are broken.
     The families (shared-ddrs/bulk of the test repository) are loaded, and every variant the
     workbook uses is checked once. A row of a variant whose templates fail is broken; the others run;
  2. phase 1: for each valid row, render the family template with a new Session-Id, run one Seagull
     session (the CCR sequence of the template: CCR-I, CCR-U, CCR-T for voice and data, one CCR-E for
     SMS), pause between usages;
  3. phase 2: wait for the OCS to rate the usages, then poll ECA per (account, day in the ECA zone)
     until every Session-Id has its event or the poll budget ends; compare AR with ER;
  4. write <name>.result.xlsx and one Allure case per row; the workbook is one Allure suite.

Verdicts:
  broken  invalid row, empty or non-numeric ER, Seagull or infrastructure error, ECA error or SOAP fault,
          time budget used up, family or template invalid;
  failed  Result-Code is not 2001 (including 5030), wrong CCR sequence, the event is not in ECA, AR != ER.
  passed  usage created, event found, AR == ER.

Draft (unstable): the profile layout and the timing defaults may change without a contract version.
"""

import dataclasses
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

import ddrs_allure
import ddrs_decode
import ddrs_eca
import ddrs_engine
import ddrs_environment
import ddrs_families
import ddrs_seagull
import ddrs_xlsx

PROFILE_FILE = "ddrs-profile.json"
PROFILE_KEYS = {"version", "session_id_format", "eca", "timing"}
TIMING_DEFAULTS = {
    "pause_seconds": 1,
    "rating_wait_seconds": 120,
    "poll_budget_seconds": 300,
    "poll_interval_seconds": 10,
}
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
ZONE = re.compile(r"[+-]\d{2}:00")
DIGITS = re.compile(r"\d+")
MONEY = re.compile(r"-?\d+(\.\d+)?")
STEP_PREPARE = "Prepare usage"
STEP_CREATE = "Create usage (Seagull)"
STEP_COST = "Validate cost (ECA)"
STATUS_CREATED = "Usage Created"
STATUS_FAILED = "Failed"
STATUS_BROKEN = "Broken"
V1_PROFILE_MESSAGE = (
    'ddrs-profile.json version 1 is no longer supported: move "scenarios" to '
    'shared-ddrs/bulk/<family>/family.json and "timezone" to "eca": {"timezone": "+03:00"}'
)


@dataclass(frozen=True)
class Profile:
    eca_offset_hours: int  # zone of the ECA server: the poll windows and the day grouping
    session_format: str
    timing: dict


def load_profile(path):
    """Read ddrs-profile.json (version 2). Unknown keys and out-of-range values are errors."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except ValueError as error:
        raise ValueError(f"{PROFILE_FILE} is not valid JSON: {error}") from error
    if isinstance(data, dict) and data.get("version") == 1:
        raise ValueError(V1_PROFILE_MESSAGE)
    if not isinstance(data, dict) or data.get("version") != 2:
        raise ValueError(f'{PROFILE_FILE} must be an object with "version": 2')
    unknown = sorted(set(data) - PROFILE_KEYS)
    if unknown:
        raise ValueError(f"{PROFILE_FILE}: unknown field(s) {', '.join(unknown)}")
    eca = data.get("eca")
    if not isinstance(eca, dict) or set(eca) != {"timezone"}:
        raise ValueError(f'{PROFILE_FILE}: "eca" must be an object with only "timezone", e.g. {{"timezone": "+03:00"}}')
    zone = eca["timezone"]
    if not isinstance(zone, str) or not ZONE.fullmatch(zone):
        raise ValueError(f'{PROFILE_FILE}: eca.timezone must be a whole-hour offset such as "+03:00"')
    session = data.get("session_id_format")
    if not isinstance(session, str) or not session:
        raise ValueError(f'{PROFILE_FILE}: "session_id_format" is required')
    timing = dict(TIMING_DEFAULTS)
    given = data.get("timing", {})
    if not isinstance(given, dict) or set(given) - set(TIMING_DEFAULTS):
        raise ValueError(f'{PROFILE_FILE}: "timing" accepts {", ".join(TIMING_DEFAULTS)}')
    for key, value in given.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{PROFILE_FILE}: timing.{key} must be a whole number of seconds")
        timing[key] = value
    return Profile(
        eca_offset_hours=int(zone[1:3]) * (1 if zone[0] == "+" else -1), session_format=session, timing=timing
    )


def parse_event_time(text):
    """DDRS_EVENT_TIME: ISO 8601 with an explicit offset (2026-11-17T16:00:00+03:00 or ...Z), as aware UTC."""
    value = text.strip()
    if value[-1:] in ("Z", "z"):
        value = value[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(value)
    except ValueError as error:
        raise ValueError(
            f'DDRS_EVENT_TIME "{text}" is not a time: use ISO 8601 with an offset, e.g. 2026-11-17T16:00:00+03:00'
        ) from error
    if moment.tzinfo is None:
        raise ValueError("DDRS_EVENT_TIME must include an offset, e.g. 2026-11-17T16:00:00+03:00")
    return moment.astimezone(UTC)


class EventClock:
    """Event-Timestamp (UTC) for each row.

    Without start, the current UTC time. With start (DDRS_EVENT_TIME, ISO 8601 with an offset), the first
    row gets start and later rows advance by the real time elapsed since then.
    """

    def __init__(self, start, now):
        self._now = now
        self._anchor = None
        self._start = parse_event_time(start) if start else None

    def next(self):
        moment = self._now()
        if self._start is None:
            return moment.strftime(TIME_FORMAT)
        if self._anchor is None:
            self._anchor = moment
        return (self._start + (moment - self._anchor)).strftime(TIME_FORMAT)


@dataclass
class SeagullOutcome:
    exit_code: int
    log_text: str
    console_text: str
    log_path: Path | None = None


def run_seagull(binary, work, timeout):
    """One Seagull session in work (conf.client.xml, dictionary.xml, scenario.xml, logs/)."""
    (work / "logs").mkdir(exist_ok=True)
    console = work / "console.log"
    command = [
        binary,
        "-conf",
        "conf.client.xml",
        "-dico",
        "dictionary.xml",
        "-scen",
        "scenario.xml",
        "-log",
        "logs/usage",
        "-llevel",
        "A",
        # No -notimelog: the timestamp prefix of every line is what ddrs_decode's line patterns
        # anchor on (the engine passes -notimelog because its parser reads |U| rows from the start).
    ]
    try:
        code = ddrs_seagull.launch(command, work, console, timeout)
    except subprocess.TimeoutExpired as error:
        raise BrokenRow(f"Seagull session exceeded {timeout} seconds") from error
    logs = sorted((p for p in (work / "logs").glob("usage*") if p.is_file()), key=lambda p: p.stat().st_mtime)
    log = logs[-1] if logs else None
    return SeagullOutcome(
        exit_code=code,
        log_text=log.read_text(encoding="utf-8", errors="replace") if log else "",
        console_text=console.read_text(encoding="utf-8", errors="replace"),
        log_path=log,
    )


class BrokenRow(RuntimeError):
    """The row could not be run for infrastructure reasons (broken, not failed)."""


def ccr_sequence(text):
    lines = text.splitlines()
    types = []
    for index, line in enumerate(lines):
        if "Send [[CCR" not in line:
            continue
        block = "\n".join(lines[index : index + 140])
        match = re.search(r"\[CC-Request-Type\s*\r?\n[^\]]*\]\s*=\s*\[(\d+)\]", block)
        types.append(match.group(1) if match else "?")
    return types


def result_codes(text):
    lines = text.splitlines()
    codes = []
    for index, line in enumerate(lines):
        if not re.search(r"\[Result-Code\s*$", line):
            continue
        following = lines[index + 1] if index + 1 < len(lines) else ""
        match = re.search(r"\]\s*=\s*\[(\d+)\]", following)
        if match:
            codes.append(int(match.group(1)))
    return codes


def error_messages(text):
    """Error-Message AVPs of a Seagull log: hex byte rows up to the first NUL, distinct texts joined by ' / '."""
    lines = text.splitlines()
    messages = []
    for index, line in enumerate(lines):
        if not re.search(r"\[Error-Message\s*$", line):
            continue
        payload = []
        opened = False
        for current in lines[index + 1 :]:
            if not opened:
                if re.search(r"\]\s*=\s*\[", current):
                    opened = True
                elif "[Error-Message" not in current and re.match(r"^\s*\|M\|", current) is None:
                    break
                continue
            if re.match(r"^\s*\|M\|(\s*\|)*\s*\]\s*$", current):
                break
            hex_text = re.sub(r"^\s*\|M\|\s*(\|\s*)*", "", current).strip()
            if not re.fullmatch(r"[0-9a-fA-F]{2}(\s+[0-9a-fA-F]{2})*", hex_text):
                break
            payload.extend(int(part, 16) for part in hex_text.split())
        if payload:
            end = payload.index(0) if 0 in payload else len(payload)
            text_value = bytes(payload[:end]).decode("utf-8", "replace").strip()
            if text_value and text_value not in messages:
                messages.append(text_value)
    return " / ".join(messages)


def judge_seagull(outcome, expected):
    """(verdict, message): verdict is 'passed', 'failed' or 'broken', following runUsage() of bulk-runner.js.

    expected is the CC-Request-Type sequence of the family template (ddrs_families.Prepared.sequence).
    """
    expected = list(expected)
    if outcome.log_path is None:
        # Seagull died before it created a usage log, so the console output holds the reason.
        if "Fatal: Keyboard" in outcome.console_text:
            return "broken", "Seagull needs a real console (Fatal: Keyboard)"
        if re.search(r"Unable to open (log )?file", outcome.console_text):
            return "broken", "Seagull could not open its log file"
        return "broken", f"no log produced (exit {outcome.exit_code})"
    text = outcome.log_text
    if "Fatal: Keyboard" in text:
        return "broken", "Seagull needs a real console (Fatal: Keyboard)"
    if re.search(r"Unable to open (log )?file", text):
        return "broken", "Seagull could not open its log file"
    codes = result_codes(text)
    sent = [ddrs_families.CCR_NAMES.get(t, t) for t in ccr_sequence(text)]
    bad = [code for code in codes if code != 2001]
    if bad:
        reason = error_messages(text)
        message = f"OCS rejected (Result-Code {','.join(map(str, bad))})"
        message += f": {reason}" if reason else ""
        return "failed", message + (f" [sent: {', '.join(sent)}]" if sent else "")
    if not codes:
        return "broken", "no Result-Code in log (usage not confirmed)"
    sequence = ccr_sequence(text)
    if sequence != expected:
        shown = ",".join(sequence) or "none"
        return "failed", f"unexpected CCR sequence [{shown}], expected [{','.join(expected)}]"
    if "Scenario failed" in text:
        return "failed", "Scenario failed (see the Seagull log)"
    if "Scenario Traffic passed" not in text:
        return "broken", 'Scenario did not report "Traffic passed"'
    return "passed", "CCA 2001 on every request"


PEER_RETRY_DELAYS = (10, 20, 40)  # seconds between attempts when the OCS still holds the old peer
# Cost check floor: even when the run budget is used up, wait this long for rating and query ECA at least
# MIN_ECA_QUERIES times, so a row is marked "not checked" only after ECA was actually asked.
MIN_RATING_WAIT_SECONDS = 10
MIN_ECA_QUERIES = 2


def log(text):
    """Progress line for the container log. Flushed at once so a long wait is visibly not a hang."""
    print(text, flush=True)


def peer_conflict(outcome):
    """True when the OCS answered 5012 (CER Recieved from Different Connection) before any CCR was sent."""
    return 5012 in result_codes(outcome.log_text) and not ccr_sequence(outcome.log_text)


def money_text(value):
    """ECA minor units -> workbook figure: divide by 1,000,000, up to 6 decimals, no trailing zeros."""
    scaled = Decimal(value) / Decimal(1000000)
    text = f"{scaled.quantize(Decimal('0.000001'), rounding=ROUND_HALF_UP):f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def money_matches(expected, charged):
    """AR = ER on scaled integers, so rounding in the sheet cannot turn a mismatch into a pass."""
    try:
        er = (Decimal(expected) * 1000000).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        return er == Decimal(charged)
    except (InvalidOperation, ValueError):
        return False


def prepare_families(catalog, names):
    """(prepared, errors) for the given variant names: prepared[name] or errors[name], never both."""
    prepared, errors = {}, {}
    for name in dict.fromkeys(names):
        try:
            prepared[name] = ddrs_families.check(catalog, name)
        except ValueError as error:
            errors[name] = str(error)
    return prepared, errors


def validate_row(row, variant, prepared):
    """Errors of one input row (empty list when valid). Invalid rows are broken and never sent.

    variant is the family variant of the USAGE TYPE (None: the cell is in no family) and prepared is the
    checked templates of that variant. Rules that depend on the templates use prepared.tokens.
    """
    v = row.values
    errors = []
    if variant is None:
        errors.append(f'unknown USAGE TYPE "{v["USAGE TYPE"]}"')
    if not v["CALLING NUMBER"]:
        errors.append("CALLING NUMBER is empty")
    if not DIGITS.fullmatch(v["ACCOUNT NUMBER"]):
        errors.append("ACCOUNT NUMBER must be digits (cost validation needs it)")
    if variant is not None:
        errors.extend(_template_errors(v, variant, prepared.tokens))
    if not v["EVENT COST ER"]:
        errors.append("EVENT COST ER is empty (expected cost is required)")
    elif not MONEY.fullmatch(v["EVENT COST ER"]):
        errors.append(f'EVENT COST ER "{v["EVENT COST ER"]}" is not a number')
    return errors


def _template_errors(v, variant, tokens):
    """Rules that depend on the tokens of the variant's templates. A column the templates do not use is not checked."""
    errors = []
    called_token = "CALLING_PARTY" if variant.mt else "CALLED_PARTY"
    if called_token in tokens and not v["B"]:
        errors.append("B is empty")
    if "IMSI" in tokens:
        if not v["IMSI"]:
            errors.append(f"IMSI is required for {variant.name}")
        elif not DIGITS.fullmatch(v["IMSI"]):
            errors.append("IMSI must be digits")
    if "RATING_GROUP" in tokens:
        if v["RG"] and not DIGITS.fullmatch(v["RG"]):
            errors.append("RG must be digits")
        if not v["RG"] and "RATING_GROUP" not in variant.values:
            errors.append(f"RG is required for {variant.name}")
    if variant.kind != "sms":
        duration = v["DURATION"]
        if not DIGITS.fullmatch(duration) or int(duration) <= 0:
            errors.append("DURATION must be a whole number above 0 (voice: seconds, data: octets)")
    return errors


@dataclass
class RowState:
    row: object
    scenario: str = ""
    session_id: str = ""
    timestamp: str = ""
    steps: list = field(default_factory=list)
    attachments: list = field(default_factory=list)
    params: dict = field(default_factory=dict)
    status: str = "passed"
    message: str | None = None
    outcome: ddrs_xlsx.Outcome = field(default_factory=ddrs_xlsx.Outcome)
    pending: bool = False
    expected: str = ""

    def step(self, name, status, message=None):
        self.steps.append({"name": name, "status": status, "message": message})

    def attach(self, name, text, content_type="text/plain", suffix="txt", step=None):
        self.attachments.append({"name": name, "text": text, "type": content_type, "suffix": suffix, "step": step})

    def broken(self, step, message):
        self.status, self.message = "broken", message
        self.step(step, "broken", message)
        self.outcome.status = STATUS_BROKEN
        self.outcome.error = message
        self.outcome.tc_status = "BROKEN"

    def failed(self, step, message):
        self.status, self.message = "failed", message
        self.step(step, "failed", message)
        self.outcome.error = message
        self.outcome.tc_status = "FAILED"


def report_create(state):
    number = state.row.number
    if state.outcome.status == STATUS_CREATED:
        log(f"+ row {number}: Usage Created  session={state.session_id}")
    else:
        log(f"- row {number}: {state.outcome.status}  {state.message}")


class Pipeline:
    def __init__(
        self,
        run,
        workbook,
        profile,
        catalog,
        peer,
        eca,
        results,
        secrets,
        work,
        deadline,
        seagull_binary,
        seagull_timeout,
        clock,
        now,
        sleep,
        seagull=None,
        dry_run=False,
        result_dir=None,
    ):
        self.run = run
        self.workbook = workbook
        self.profile = profile
        self.catalog = catalog
        self.peer = peer
        self.eca = eca
        self.results = results
        self.secrets = secrets
        self.work = work
        self.deadline = deadline
        self.seagull_binary = seagull_binary
        self.seagull_timeout = seagull_timeout
        self.clock = clock
        self.now = now
        self.sleep = sleep
        self.seagull = seagull or (lambda directory: run_seagull(seagull_binary, directory, seagull_timeout))
        self.states = []
        self.links = {}
        self.seagull_runs = 0
        self.dry_run = dry_run  # render every usage, send nothing, write no result workbook
        self.result_dir = result_dir  # local runs: the result workbook is also copied here (next to the input)
        self.prepared = {}
        self.prepare_errors = {}

    def budget_left(self):
        return self.deadline - time.monotonic()

    def execute(self):
        rows = self.workbook.rows
        variants = [self.catalog.variant_for(row.values["USAGE TYPE"]) for row in rows]
        self.prepared, self.prepare_errors = prepare_families(
            self.catalog, [variant.name for variant in variants if variant is not None]
        )
        for row, variant in zip(rows, variants):
            state = RowState(row=row, scenario=variant.name if variant else "")
            self.states.append(state)
            if self.budget_left() <= 0:
                state.broken(STEP_PREPARE, ddrs_engine.budget_exhausted("not started: row was not sent"))
                continue
            if variant is not None and variant.name in self.prepare_errors:
                state.broken(STEP_PREPARE, f"family {variant.name}: {self.prepare_errors[variant.name]}")
                continue
            prepared = self.prepared[variant.name] if variant is not None else None
            errors = validate_row(row, variant, prepared)
            if errors:
                state.broken(STEP_PREPARE, "; ".join(errors))
                continue
            self._create(state, prepared)
        self._validate_costs()
        return self._finish()

    def _create(self, state, prepared):
        v = state.row.values
        state.expected = v["EVENT COST ER"]
        state.timestamp = self.clock.next()
        rg = int(v["RG"]) if DIGITS.fullmatch(v["RG"]) else None
        consumption = None if prepared.variant.kind == "sms" else int(v["DURATION"])
        row = ddrs_families.Row(
            timestamp=state.timestamp,
            msisdn=v["CALLING NUMBER"],
            imsi=v["IMSI"],
            called=v["B"],
            host=self.peer["OCS_HOST"],
            port=int(self.peer["OCS_PORT"]),
            consumption=consumption,
            rating_group=rg,
        )
        state.session_id = ddrs_families.expand_session_id(
            self.profile.session_format, lambda n: "".join(str(random.randrange(10)) for _ in range(n))
        )
        state.params.update(
            {
                "scenario": state.scenario,
                "usage_type": v["USAGE TYPE"],
                "calling_number": v["CALLING NUMBER"],
                "account": v["ACCOUNT NUMBER"],
                "session_id": state.session_id,
                "event_timestamp": state.timestamp,
                "expected_er": state.expected,
            }
        )
        try:
            files = ddrs_families.render(prepared, row, state.session_id)
        except ValueError as error:
            state.broken(STEP_PREPARE, f"template rendering failed: {error}")
            return
        state.attach("scenario.xml", files["scenario.xml"].decode("utf-8"), "application/xml", "xml", STEP_PREPARE)
        state.step(STEP_PREPARE, "passed")

        directory = self.work / f"row-{state.row.number}"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "scenario.xml").write_bytes(files["scenario.xml"])
        (directory / "conf.client.xml").write_bytes(files["conf.client.xml"])
        (directory / "dictionary.xml").write_bytes(prepared.dictionary)
        if self.dry_run:
            state.step(STEP_CREATE, "passed", "dry run: usage rendered, not sent")
            log(f"  row {state.row.number}: dry run, {state.scenario} rendered as session {state.session_id}")
            return
        if self.seagull_runs:
            # Pause between usages so the OCS releases the previous peer entry (see bulk-runner.js).
            self.sleep(self.profile.timing["pause_seconds"])
        log(
            f"> row {state.row.number}  {state.scenario}  calling={state.row.values['CALLING NUMBER']}  "
            f"called={state.row.values['B']}  ts={state.timestamp}"
        )
        attempts = 0
        while True:
            self.seagull_runs += 1
            attempts += 1
            try:
                outcome = self.seagull(directory)
            except BrokenRow as error:
                state.broken(STEP_CREATE, str(error))
                return
            except OSError as error:
                state.broken(STEP_CREATE, f"Seagull could not start: {error}")
                return
            verdict, message = judge_seagull(outcome, prepared.sequence)
            if not peer_conflict(outcome) or attempts > len(PEER_RETRY_DELAYS):
                break
            delay = PEER_RETRY_DELAYS[attempts - 1]
            if self.budget_left() < delay:
                break
            # Nothing was sent (no CCR), so the usage does not exist yet: retry after a longer pause.
            log(f"  row {state.row.number}: OCS still holds the previous peer (5012), retry in {delay}s")
            self.sleep(delay)
        if verdict == "failed" and peer_conflict(outcome):
            # judge_seagull sees the last outcome's 5012 and reports "OCS rejected"; peer_conflict
            # means no CCR was ever sent, so the usage does not exist: an infrastructure condition,
            # i.e. broken, whether the retries ran out or the budget cut them short.
            verdict = "broken"
            message = "OCS still holds the previous peer (Result-Code 5012)"
        if attempts > 1:
            message = f"{message} (after {attempts} attempts)"
        if outcome.log_text:
            state.attach("seagull.log", outcome.log_text, step=STEP_CREATE)
            # Every message decoded (requests and answers), so the report shows the answers readably.
            for title, xml in ddrs_decode.decode_log(outcome.log_text, prepared.dictionary):
                state.attach(f"Diameter {title}", xml, "text/xml", "xml", STEP_CREATE)
        elif outcome.console_text:
            # No usage log was created, so the console output is the only artifact holding the reason.
            state.attach("console.log", outcome.console_text, step=STEP_CREATE)
        if verdict == "broken":
            state.broken(STEP_CREATE, message)
        elif verdict == "failed":
            state.failed(STEP_CREATE, message)
            state.outcome.status = STATUS_FAILED
        else:
            state.step(STEP_CREATE, "passed", f"session={state.session_id}")
            state.pending = True
            state.outcome.status = STATUS_CREATED
            state.outcome.session_id = state.session_id
        report_create(state)

    def _validate_costs(self):
        pending = [s for s in self.states if s.pending]
        if not pending:
            return
        wait = min(self.profile.timing["rating_wait_seconds"], max(MIN_RATING_WAIT_SECONDS, self.budget_left()))
        log(f"--- Waiting {wait}s for the OCS to rate {len(pending)} usage(s) ---")
        self.sleep(wait)
        groups = {}
        for state in pending:
            day = ddrs_eca.local_day(state.timestamp, self.profile.eca_offset_hours)
            groups.setdefault((state.row.values["ACCOUNT NUMBER"], day), []).append(state)
        for (account, day), items in groups.items():
            self._validate_group(account, day, items)

    def _validate_group(self, account, day, items):
        resolved = {}
        last = None
        poll_end = time.monotonic() + self.profile.timing["poll_budget_seconds"]
        queries = 0
        while True:
            last = self.eca.query_day(account, day, now=self.now())
            queries += 1
            if last.ok:
                for state in items:
                    if id(state) in resolved:
                        continue
                    event = ddrs_eca.find_event_for_session(
                        last.events, state.session_id, state.timestamp, self.profile.eca_offset_hours
                    )
                    if event is not None:
                        resolved[id(state)] = event
            if last.ok:
                log(
                    f"> ECA account {account}, {day}: {len(last.events)} event(s), matched {len(resolved)}/{len(items)}"
                )
            else:
                log(f"! ECA account {account}, {day}: {last.fault}")
            missing = [s for s in items if id(s) not in resolved]
            if not missing:
                break
            if queries >= MIN_ECA_QUERIES and time.monotonic() >= min(poll_end, self.deadline):
                break
            self.sleep(self.profile.timing["poll_interval_seconds"])
        for state in items:
            if id(state) in resolved:
                self._cost_verdict(state, resolved[id(state)])
            elif last is not None and not last.ok:
                state.broken(STEP_COST, f"ECA error: {last.fault}")
                state.outcome.status = STATUS_CREATED
                state.outcome.session_id = state.session_id
            elif self.budget_left() <= 0:
                state.broken(
                    STEP_COST, ddrs_engine.budget_exhausted("not checked in ECA: usage was created, cost was not read")
                )
                state.outcome.status = STATUS_CREATED
                state.outcome.session_id = state.session_id
            else:
                state.failed(
                    STEP_COST,
                    f"no costed event in ECA for Session-Id {state.session_id} "
                    f"(account {account}, {len(last.events)} event(s) that day)",
                )
                state.outcome.status = STATUS_CREATED
                state.outcome.session_id = state.session_id

    def _cost_verdict(self, state, event):
        charged = event["eventCostMny"]
        state.outcome.status = STATUS_CREATED
        state.outcome.session_id = state.session_id
        state.outcome.bucket = ddrs_eca.event_bucket(event)
        if not DIGITS.fullmatch(charged.lstrip("-")) or not MONEY.fullmatch(state.expected):
            state.broken(STEP_COST, f"ECA returned no usable charged amount: {charged!r}")
            return
        state.outcome.cost_ar = money_text(charged)
        state.outcome.cost_ar_nd = money_text(event["preDiscountedCostMny"]) if event["preDiscountedCostMny"] else ""
        state.params.update(
            {"cost_ar": state.outcome.cost_ar, "cost_ar_nd": state.outcome.cost_ar_nd, "bucket": state.outcome.bucket}
        )
        if money_matches(state.expected, charged):
            state.step(STEP_COST, "passed", f"ER={state.expected} AR={state.outcome.cost_ar}")
            state.outcome.tc_status = "PASSED"
        else:
            state.failed(STEP_COST, f"ER={state.expected} AR={state.outcome.cost_ar}: AR differs from ER")

    def _finish(self):
        for state in self.states:
            if state.outcome.tc_status == "PASSED":
                log(f"+ row {state.row.number}: cost PASSED  ER={state.expected} AR={state.outcome.cost_ar}")
            elif state.outcome.tc_status:
                log(f"- row {state.row.number}: cost {state.outcome.tc_status}  {state.message}")
        if self.dry_run:
            log(f"=== bulk {self.workbook.path.name} (dry run): rows {len(self.states)}, nothing sent")
        else:
            counts = {
                name: sum(1 for s in self.states if s.outcome.status == name)
                for name in (STATUS_CREATED, STATUS_FAILED, STATUS_BROKEN)
            }
            log(
                f"=== bulk {self.workbook.path.name}: rows {len(self.states)}, "
                f"Usage Created {counts[STATUS_CREATED]}, Failed {counts[STATUS_FAILED]}, "
                f"Broken {counts[STATUS_BROKEN]}"
            )
            result = self.work / f"{self.workbook.path.stem}.result.xlsx"
            ddrs_xlsx.write_result(
                self.workbook.path, result, {state.row.number: state.outcome for state in self.states}
            )
            if self.result_dir is not None:
                self.result_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(result, self.result_dir / result.name)
                log(f"result: {self.result_dir / result.name}")
        cases = [self._case(state) for state in self.states]
        ddrs_allure.write_cases(self.run, self.results, self.secrets, cases, None, "")
        if not self.dry_run:
            ddrs_allure.publish_workbook(self.run, self.results, result, self.links)
        return [state.status for state in self.states]

    def _case(self, state):
        items = list(state.attachments)
        attachments = []
        for number, item in enumerate(items, start=1):
            path = self.work / f"attachment-{state.row.number}-{number}.{item['suffix']}"
            path.write_text(item["text"], encoding="utf-8")
            attachments.append(
                {
                    "name": item["name"],
                    "file": path,
                    "suffix": item["suffix"],
                    "type": item["type"],
                    "step": item["step"],
                }
            )
        tc = state.row.values["TC ID"] or state.row.values["ID"] or str(state.row.number)
        return {
            "id": f"row-{state.row.number}",
            "name": f"Row {state.row.number}: {tc}",
            "status": state.status,
            "message": state.message,
            "parameters": {k: str(v) for k, v in state.params.items() if v not in (None, "")},
            "steps": state.steps,
            "attachments": attachments,
        }


def _broken_suite(run, results, secrets, message):
    """A workbook-level failure: one broken case explains it, nothing is sent."""
    case = {
        "id": "workbook",
        "name": "Workbook",
        "status": "broken",
        "message": message,
        "parameters": {},
        "steps": [{"name": "Read workbook", "status": "broken", "message": message}],
        "attachments": [],
    }
    ddrs_allure.write_cases(run, results, secrets, [case], None, "")
    return ["broken"]


def execute(
    run,
    peer,
    document,
    results,
    secrets,
    deadline,
    seagull_timeout,
    links=None,
    now=None,
    sleep=time.sleep,
    eca=None,
    seagull=None,
    dry_run=False,
    result_dir=None,
):
    """Run one bulk workbook (run.bulk) and return one status per row, for the exit code.

    dry_run: render and validate every row, start no Seagull and call no ECA (ddrs.pyz run --dry-run).
    result_dir: local runs only; the result workbook is copied there in addition to the Allure attachments.
    """
    workbook_run = dataclasses.replace(run, folder=f"{run.folder}/{run.scenario.name}")
    if peer is None:
        return _broken_suite(workbook_run, results, secrets, "ddrs.DIAMETER endpoint is not configured")
    try:
        profile = load_profile(run.bulk.profile)
    except (OSError, ValueError) as error:
        return _broken_suite(workbook_run, results, secrets, str(error))
    try:
        workbook = ddrs_xlsx.read(run.bulk.workbook)
    except ddrs_xlsx.SchemaError as error:
        return _broken_suite(
            workbook_run, results, secrets, "Workbook does not match schema v2: " + "; ".join(error.messages)
        )
    except Exception as error:  # unreadable file
        return _broken_suite(workbook_run, results, secrets, f"Workbook could not be read: {error}")
    try:
        catalog = ddrs_families.load_catalog(run.bulk.families)
    except ddrs_families.CatalogError as error:
        return _broken_suite(workbook_run, results, secrets, "Bulk families are invalid: " + "; ".join(error.messages))
    binary = ddrs_seagull.resolve_binary(os.environ.get("SEAGULL_BINARY"))
    if seagull is None and not binary and not dry_run:
        return _broken_suite(workbook_run, results, secrets, "Seagull executable is not available in the runner")
    if eca is None and not dry_run:
        try:
            connection = ddrs_environment.connection(document, "ddrs", "ECA")
            eca = ddrs_eca.EcaClient(
                ddrs_environment.required(connection, "host"),
                ddrs_environment.required(connection, "port"),
                ddrs_environment.required(connection, "username"),
                ddrs_environment.required(connection, "password"),
                offset_hours=profile.eca_offset_hours,
            )
        except ValueError as error:
            return _broken_suite(
                workbook_run, results, secrets, f"cost validation needs ECA, and it is not configured: {error}"
            )
    clock = EventClock(os.environ.get("DDRS_EVENT_TIME", ""), now or (lambda: datetime.now(UTC)))
    work = Path(tempfile.mkdtemp(prefix="ddrs-bulk-", dir=ddrs_seagull.scratch_root(binary)))
    try:
        pipeline = Pipeline(
            workbook_run,
            workbook,
            profile,
            catalog,
            peer,
            eca,
            results,
            secrets,
            work,
            deadline,
            binary,
            seagull_timeout,
            clock,
            now or (lambda: datetime.now(UTC)),
            sleep,
            seagull,
            dry_run=dry_run,
            result_dir=Path(result_dir) if result_dir else None,
        )
        statuses = pipeline.execute()
        if links is not None:
            links.update(pipeline.links)
        return statuses
    finally:
        shutil.rmtree(work, ignore_errors=True)
