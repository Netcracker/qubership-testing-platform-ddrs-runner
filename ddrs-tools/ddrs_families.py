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

"""Bulk usage families: the catalog of shared-ddrs/bulk and rendering of their templates.

A family is a folder <shared-ddrs>/bulk/<folder>/ of the test repository with family.json,
scenario.xml.tpl and conf.client.xml.tpl (and an optional dictionary.xml). family.json lists one or
more variants; a variant is one USAGE TYPE group with its constants (values). The runner owns the
kinds (voice, data, sms): the tokens it computes for each kind are listed in KIND_TOKENS.

Layers, from lowest to highest priority: variant values (family.json), the runner's computed tokens,
xlsx row (Row), endpoint (host and port of Row). A row value wins over a variant value only where
the runner says so (RATING_GROUP).

Draft (unstable): the family.json fields and the token list may change without a contract version.
The golden tests in tests/test_golden.py pin the rendered output byte for byte.
"""

import calendar
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

import ddrs_render

FAMILY_FILE = "family.json"
SCENARIO_TEMPLATE = "scenario.xml.tpl"
CONF_TEMPLATE = "conf.client.xml.tpl"
DICTIONARY_FILE = "dictionary.xml"
KINDS = ("voice", "data", "sms")
FAMILY_KEYS = {"kind", "mt", "variants"}
VARIANT_KEYS = {"usage_types", "values"}
VARIANT_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
CCR_NAMES = {"1": "CCR-I", "2": "CCR-U", "3": "CCR-T", "4": "CCR-E"}

NTP_EPOCH_OFFSET = 2208988800
TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")
DATA_CCR_T_GAP = 15  # seconds between CCR-I and CCR-T for data usages
DEFAULT_VOICE_SECONDS = 60
DEFAULT_DATA_OCTETS = 1048576

OCTET_TOKENS = frozenset(
    {
        "OCTETS_U_TOTAL",
        "OCTETS_U_INPUT",
        "OCTETS_U_OUTPUT",
        "OCTETS_T_TOTAL",
        "OCTETS_T_INPUT",
        "OCTETS_T_OUTPUT",
    }
)
COMMON_TOKENS = frozenset(
    {
        "SESSION_ID",
        "DESTINATION_HOST",
        "DESTINATION_PORT",
        "EVENT_TS_I",
        "CALL_TIMEOUT_MS",
        "MSISDN",
        "CALLING_PARTY",
        "CALLED_PARTY",
        "IMSI",
        "RATING_GROUP",
    }
)
# Tokens the runner computes for each kind. Any other token of a template must come from values.
KIND_TOKENS = {
    "voice": COMMON_TOKENS | {"EVENT_TS_U", "EVENT_TS_T", "CC_TIME"},
    "data": COMMON_TOKENS | {"EVENT_TS_U", "EVENT_TS_T"} | OCTET_TOKENS,
    "sms": COMMON_TOKENS,
}
RUNNER_TOKENS = frozenset().union(*KIND_TOKENS.values())


@dataclass(frozen=True)
class Row:
    """One usage row. timestamp is "YYYY-MM-DD HH:MM:SS" in UTC. called may be "" (data, SMS without B)."""

    timestamp: str
    msisdn: str
    imsi: str
    called: str
    host: str
    port: int
    consumption: int | None = None  # seconds for voice, octets for data
    rating_group: int | None = None


@dataclass(frozen=True)
class Variant:
    name: str  # "data-domestic"
    kind: str  # voice | data | sms
    mt: bool  # MT: the B number is the Calling-Party (voice only)
    folder: Path  # <shared-ddrs>/bulk/<folder>
    usage_types: tuple  # USAGE TYPE cells of this variant, as written in family.json
    values: dict = field(default_factory=dict)  # UPPER_CASE -> constant of the template


class CatalogError(ValueError):
    """family.json is invalid or no family exists: the whole workbook is broken. messages lists every problem."""

    def __init__(self, messages):
        self.messages = list(messages)
        super().__init__("; ".join(self.messages))


@dataclass
class Catalog:
    variants: dict  # variant name -> Variant
    usage: dict  # normalized USAGE TYPE -> variant name
    bulk_dirs: tuple  # <shared-ddrs>/bulk folders, nearest first (dictionary lookup)

    def variant_for(self, usage_type):
        """Variant of a USAGE TYPE cell, or None when the cell is not in any family."""
        name = self.usage.get(normalize_usage(usage_type))
        return self.variants[name] if name else None


@dataclass(frozen=True)
class Prepared:
    """A variant whose templates passed check(). Built once per variant by the pipeline."""

    variant: Variant
    scenario_tpl: str
    conf_tpl: str
    dictionary: bytes
    tokens: frozenset
    sequence: tuple  # CC-Request-Type values of the CCR requests in order, e.g. ("1", "2", "3")


def normalize_usage(usage_type):
    """USAGE TYPE for matching: no case, spaces, dashes or underscores ("Domestic Data" == "domestic-data")."""
    return re.sub(r"[\s_-]+", "", str(usage_type or "")).lower()


def load_catalog(bulk_dirs):
    """Families of every bulk folder (nearest first). A folder with the same name as a nearer one is skipped.

    Raises CatalogError with every problem in family.json, or when no family was found at all.
    """
    dirs = tuple(Path(d) for d in bulk_dirs)
    problems, variants, usage, origin, seen = [], {}, {}, {}, set()
    found = 0
    for base in dirs:
        if not base.is_dir():
            continue
        for folder in sorted(base.iterdir(), key=lambda path: path.name):
            if folder.is_symlink() or not folder.is_dir() or folder.name.startswith("."):
                continue
            if not (folder / FAMILY_FILE).is_file() or folder.name in seen:
                continue
            seen.add(folder.name)
            found += 1
            for variant in _read_family(folder, problems):
                if variant.name in variants:
                    problems.append(
                        f"variant {variant.name} is defined in {variants[variant.name].folder} and {variant.folder}"
                    )
                    continue
                variants[variant.name] = variant
                origin[variant.name] = variant.folder
                for usage_type in variant.usage_types:
                    key = normalize_usage(usage_type)
                    if key in usage:
                        owner = usage[key]
                        problems.append(
                            f'USAGE TYPE "{usage_type}" is in variant {owner} '
                            f"({origin[owner]}) and variant {variant.name} ({variant.folder})"
                        )
                        continue
                    usage[key] = variant.name
    if not found:
        checked = ", ".join(str(d) for d in dirs) or "none"
        raise CatalogError([f"no bulk families found; checked: {checked}"])
    if problems:
        raise CatalogError(problems)
    return Catalog(variants=variants, usage=usage, bulk_dirs=dirs)


def _read_family(folder, problems):
    """Variants of one family folder. Every problem is appended to problems; a broken family gives no variants."""
    label = f"{folder.name}/{FAMILY_FILE}"
    try:
        data = json.loads((folder / FAMILY_FILE).read_text(encoding="utf-8-sig"))
    except OSError as error:
        problems.append(f"{label} could not be read: {error}")
        return []
    except ValueError as error:
        problems.append(f"{label} is not valid JSON: {error}")
        return []
    if not isinstance(data, dict):
        problems.append(f"{label} must be a JSON object")
        return []
    unknown = sorted(set(data) - FAMILY_KEYS)
    if unknown:
        problems.append(f"{label}: unknown field(s) {', '.join(unknown)}")
    kind = data.get("kind")
    if kind not in KINDS:
        problems.append(f'{label}: "kind" must be one of {", ".join(KINDS)}')
    mt = data.get("mt", False)
    if not isinstance(mt, bool):
        problems.append(f'{label}: "mt" must be true or false')
        mt = False
    elif mt and kind != "voice":
        problems.append(f'{label}: "mt" is only allowed for kind "voice"')
    variants = data.get("variants")
    if not isinstance(variants, dict) or not variants:
        problems.append(f'{label}: "variants" must be a non-empty object')
        return []
    result = []
    for name, spec in variants.items():
        where = f"{label}: variant {name!r}"
        if not VARIANT_NAME.fullmatch(name):
            problems.append(f"{where}: name must match [a-z0-9][a-z0-9-]*")
            continue
        if not isinstance(spec, dict):
            problems.append(f"{where} must be an object")
            continue
        for key in sorted(set(spec) - VARIANT_KEYS):
            problems.append(f"{where}: unknown field {key!r}")
        usage_types = spec.get("usage_types")
        if (
            not isinstance(usage_types, list)
            or not usage_types
            or not all(isinstance(x, str) and x.strip() for x in usage_types)
        ):
            problems.append(f'{where}: "usage_types" must be a non-empty list of names')
            continue
        values = spec.get("values", {})
        if not isinstance(values, dict) or not all(
            ddrs_render.PARAMETER_NAME.fullmatch(k) and isinstance(v, (str, int)) and not isinstance(v, bool)
            for k, v in values.items()
        ):
            problems.append(f"{where}: values must map UPPER_CASE names to strings or integers")
            continue
        if kind in KINDS:
            result.append(
                Variant(name=name, kind=kind, mt=mt, folder=folder, usage_types=tuple(usage_types), values=dict(values))
            )
    return result


def check(catalog, name):
    """Prepared for one variant. Raises ValueError with a readable message when the templates cannot run."""
    variant = catalog.variants.get(name)
    if variant is None:
        raise ValueError(f"unknown bulk family variant: {name}")
    scenario_tpl = _read_template(variant.folder / SCENARIO_TEMPLATE)
    conf_tpl = _read_template(variant.folder / CONF_TEMPLATE)
    tokens = frozenset(ddrs_render.tokens(scenario_tpl) | ddrs_render.tokens(conf_tpl))
    unknown = sorted(tokens - KIND_TOKENS[variant.kind] - set(variant.values))
    if unknown:
        raise ValueError(f"unknown token(s) in {variant.folder}: {', '.join(unknown)}")
    clash = sorted(key for key in variant.values if key in RUNNER_TOKENS and key != "RATING_GROUP")
    if clash:
        raise ValueError(f"values of {name} repeat runner token(s): {', '.join(clash)}")
    if variant.kind == "voice" and "CC_TIME" not in tokens:
        raise ValueError(f"voice template in {variant.folder} must use @@CC_TIME@@")
    if variant.kind == "data" and "OCTETS_T_TOTAL" not in tokens:
        raise ValueError(f"data template in {variant.folder} must use @@OCTETS_T_TOTAL@@")
    try:
        ddrs_render.check_values(variant.values)
    except ValueError as error:
        raise ValueError(f"values of {name}: {error}") from error
    sequence = ccr_sequence_of(scenario_tpl)
    if not sequence or any(step not in CCR_NAMES for step in sequence):
        raise ValueError(
            f"CCR requests of {variant.folder} must have CC-Request-Type 1..4, found [{', '.join(sequence) or 'none'}]"
        )
    return Prepared(
        variant=variant,
        scenario_tpl=scenario_tpl,
        conf_tpl=conf_tpl,
        dictionary=_dictionary(variant, catalog),
        tokens=tokens,
        sequence=sequence,
    )


def _read_template(path):
    if not path.is_file():
        raise ValueError(f"template not found: {path}")
    # utf-8-sig, like the other config readers: a template saved with a BOM must not fail as
    # "XML or text declaration not at start of entity".
    return path.read_bytes().decode("utf-8-sig")


def _dictionary(variant, catalog):
    checked = []
    for directory in (variant.folder, *catalog.bulk_dirs):
        path = directory / DICTIONARY_FILE
        checked.append(str(path))
        if path.is_file():
            return path.read_bytes()
    raise ValueError(f"dictionary.xml not found; checked: {', '.join(checked)}")


def ccr_sequence_of(scenario_text):
    """CC-Request-Type values of the CCR commands in traffic, in order: ("1", "2", "3") for a voice usage.

    Tokens are replaced by 0 first, so the template parses as XML.
    """
    try:
        root = ET.fromstring(ddrs_render.TOKEN.sub("0", scenario_text))
    except ET.ParseError as error:
        raise ValueError(f"scenario template is not XML: {error}") from error
    sequence = []
    for traffic in root.iter("traffic"):
        for send in traffic.findall("send"):
            for command in send.findall("command"):
                if command.get("name") != "CCR":
                    continue
                sequence.append(
                    next(
                        (avp.get("value", "?") for avp in command.iter("avp") if avp.get("name") == "CC-Request-Type"),
                        "?",
                    )
                )
    return tuple(sequence)


def expand_session_id(format_text, random_digits):
    """Expand {random:N} with random_digits(N) (returns N digits). Any other {...} is an error.

    The Session-Id format is part of the profile, for example
    "ocs01.example.com;{random:10};36733440;{random:10}".
    """
    leftover = SESSION_RANDOM.sub("", format_text)
    if SESSION_TOKEN.search(leftover):
        raise ValueError(f"unknown placeholder in session_id_format: {format_text}")
    return SESSION_RANDOM.sub(lambda match: random_digits(int(match.group(1))), format_text)


SESSION_RANDOM = re.compile(r"\{random:(\d+)\}")
SESSION_TOKEN = re.compile(r"\{[^}]*\}")


def ntp_seconds(timestamp):
    """NTP seconds of a UTC "YYYY-MM-DD HH:MM:SS" string (no local offset)."""
    if not TIMESTAMP.fullmatch(timestamp):
        raise ValueError(f"timestamp must be 'YYYY-MM-DD HH:MM:SS': {timestamp}")
    date, clock = timestamp.split(" ")
    year, month, day = (int(x) for x in date.split("-"))
    hour, minute, second = (int(x) for x in clock.split(":"))
    return calendar.timegm((year, month, day, hour, minute, second, 0, 0, 0)) + NTP_EPOCH_OFFSET


def usage_amount(kind, consumption):
    if consumption is None:
        return {"voice": DEFAULT_VOICE_SECONDS, "data": DEFAULT_DATA_OCTETS, "sms": None}[kind]
    if kind == "sms":
        return None
    if consumption <= 0:
        raise ValueError("consumption must be positive")
    return int(consumption)


def event_timestamps(kind, t0, amount):
    """(CCR-I, CCR-U, CCR-T) Event-Timestamp values, as in the golden files."""
    if kind == "voice":
        return (t0, t0 + amount // 2, t0 + amount)
    if kind == "data":
        return (t0, t0, t0 + DATA_CCR_T_GAP)
    return (t0,)


def octets(total_t):
    """Data CC-Total/Input/Output: CCR-U carries half of the usage, CCR-T the whole of it."""
    total_u = total_t // 2
    return {
        "OCTETS_U_TOTAL": total_u,
        "OCTETS_U_INPUT": total_u // 2,
        "OCTETS_U_OUTPUT": total_u - total_u // 2,
        "OCTETS_T_TOTAL": total_t,
        "OCTETS_T_INPUT": total_t // 2,
        "OCTETS_T_OUTPUT": total_t - total_t // 2,
    }


def call_timeout_ms(kind, amount):
    # call-timeout is a watchdog for one usage: voice covers its full duration, data and SMS a fixed 10 s.
    return amount * 1000 if kind == "voice" else 10000


def values(variant, row, session_id):
    """Every token value for the variant's templates. The variant's values are the base."""
    amount = usage_amount(variant.kind, row.consumption)
    t0 = ntp_seconds(row.timestamp)
    stamps = event_timestamps(variant.kind, t0, amount or 0)
    # The B number is the Calling-Party in MT, the subscriber (MSISDN) is the Called-Party.
    calling, called = (row.called, row.msisdn) if variant.mt else (row.msisdn, row.called)

    result = dict(variant.values)
    result.update(
        {
            "SESSION_ID": session_id,
            "DESTINATION_HOST": row.host,
            "DESTINATION_PORT": str(row.port),
            "MSISDN": row.msisdn,
            "IMSI": row.imsi,
            "CALLING_PARTY": calling,
            "CALLED_PARTY": called,
            "EVENT_TS_I": str(stamps[0]),
            "CALL_TIMEOUT_MS": str(call_timeout_ms(variant.kind, amount or 0)),
        }
    )
    if variant.kind == "voice":
        result["EVENT_TS_U"] = str(stamps[1])
        result["EVENT_TS_T"] = str(stamps[2])
        result["CC_TIME"] = str(amount)
    if variant.kind == "data":
        result["EVENT_TS_U"] = str(stamps[1])
        result["EVENT_TS_T"] = str(stamps[2])
        result.update({k: str(v) for k, v in octets(amount).items()})
    if row.rating_group is not None:
        result["RATING_GROUP"] = str(row.rating_group)
    return result


def render(prepared, row, session_id):
    """Render scenario.xml and conf.client.xml for one row. Returns {file name: bytes}."""
    vals = ddrs_render.check_values(values(prepared.variant, row, session_id))
    return {
        "scenario.xml": ddrs_render.render_template(SCENARIO_TEMPLATE, prepared.scenario_tpl, vals),
        "conf.client.xml": ddrs_render.render_template(CONF_TEMPLATE, prepared.conf_tpl, vals),
    }
