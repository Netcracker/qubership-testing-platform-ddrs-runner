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

"""Decode a Seagull usage log into one XML document per Diameter message.

Seagull writes every message twice: as a tree of AVPs and as hex bytes. The tree is read here; the
hex is used for AVPs whose value the log does not print, and for printable ASCII text.

The Diameter dictionary of the run (the same dictionary.xml that Seagull is started with) is always
required. It gives each AVP its type, so a number is written as a number, a string as text, and
bytes that are not text as 0x followed by hex. Its AVP codes and vendors identify an AVP that the
log names differently.

Two forms are available:

- "steps" (the default): the form of the recorded steps that the scenario generator reads. The
  command is the root element, each AVP is an element named as in the log, and a grouped AVP holds
  its members.
- "avp": a <message> element with a <header> and one <avp> element per AVP, carrying its name,
  code, flags, vendor, value or hex, and the type from the dictionary.

decode_log() is used by ddrs_bulk. Run this file directly to write one file per message:

    python ddrs_decode.py LOG [--out FOLDER] [--dictionary PATH]
                          [--numbering step|sequence] [--format steps|avp]

The line patterns anchor on the Seagull message format with a timelog timestamp
("2026-12-22.15:09:44.056|M|Send [[CER") - what the bulk runner produces, pinned by
tests/test_bulk.py against a captured log. The notimelog form (message lines starting with |M|)
is not parsed.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree

DEFAULT_FORMAT = "steps"
DEFAULT_DICTIONARY = (
    Path(__file__).resolve().parents[1] / "example-tests" / "tests-ddrs" / "shared-ddrs" / "bulk" / "dictionary.xml"
)
START = re.compile(r"^(\S+)\|M\|(Send|Received) \[\[(\S+)")
BODY = re.compile(r"^\s+\|M\|(.*)$")
HEADER = re.compile(r"^\[([\w-]+)\] = \[\s*(-?\d+)\]$")
AVP_START = re.compile(r"^\[([^\s\]]+)$")
AVP_ATTRS = re.compile(r"^\(avp-code = (\d+)\)\(flags = (\d+)\)(?:\(Vendor-ID = (\d+)\))?\] = \[(.*)$")
HEX = re.compile(r"^(?:[0-9a-fA-F]{2}\s*)+$")
PROTOCOL = re.compile(r"<protocol\b")
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
DEFINE = re.compile(r'<define\s+name="([^"]+)"\s+type="([^"]+)"\s*>(.*?)</define>', re.DOTALL)
SETFIELD = re.compile(r'<setfield\s+name="([^"]+)"\s+value="([^"]*)"')
REQUEST_BIT = 0x80
CC_REQUEST_LETTERS = {"1": "I", "2": "U", "3": "T", "4": "E"}  # CC-Request-Type -> INITIAL, UPDATE, TERMINATION, EVENT
MIN_DIGITS = 3
NTP_EPOCH = datetime(1900, 1, 1, tzinfo=UTC)
TIME_AVPS = frozenset({"Event-Timestamp"})
SIGNED_TYPES = frozenset({"Integer32", "Integer64"})
NUMBER_TYPES = SIGNED_TYPES | frozenset({"Unsigned32", "Unsigned64"})
FORMATS = ("steps", "avp")
NUMBERINGS = ("step", "sequence")


@dataclass(frozen=True)
class Definition:
    """An AVP of the dictionary: its name and its type."""

    name: str
    type: str


class Dictionary:
    """The AVP definitions of a Diameter dictionary, keyed by AVP code and vendor."""

    def __init__(self, definitions: dict[tuple[str, str], Definition]) -> None:
        self.definitions = definitions

    @classmethod
    def parse(cls, data: bytes) -> Dictionary:
        """Read a Seagull Diameter dictionary; raise ValueError when it holds no AVP."""
        # Seagull dictionaries are not strict XML (the declaration follows a comment, comments hold
        # stray markup), so the defines are read with patterns after the comments are removed.
        text = COMMENT.sub("", data.decode("iso-8859-1"))
        if PROTOCOL.search(text) is None:
            raise ValueError("not a Diameter dictionary: no <protocol> element")
        definitions: dict[tuple[str, str], Definition] = {}
        for define in DEFINE.finditer(text):
            fields = dict(SETFIELD.findall(define.group(3)))
            code = fields.get("avp-code")
            if code is not None:
                definitions[(code, fields.get("Vendor-ID", ""))] = Definition(define.group(1), define.group(2))
        if not definitions:
            raise ValueError("the Diameter dictionary holds no AVP definition")
        return cls(definitions)

    def lookup(self, code: str, vendor: str) -> Definition | None:
        """Return the definition of an AVP; a vendor AVP falls back to the base definition of its code."""
        return self.definitions.get((code, vendor)) or self.definitions.get((code, ""))


@dataclass
class Avp:
    """An AVP of the log: its attributes, and a value or children."""

    name: str
    code: str
    flags: str
    vendor: str
    value: str | None = None
    hex_bytes: list[str] = field(default_factory=list)
    children: list[Avp] = field(default_factory=list)


@dataclass
class Message:
    """A message of the log, with its direction, its header, and its AVPs."""

    time: str
    direction: str
    logged_name: str
    header: dict[str, str]
    avps: list[Avp]
    step: int = 0
    sequence: int = 0

    @property
    def is_request(self) -> bool:
        """True when the R bit of the flags is set."""
        return int(self.header.get("flags", "0")) & REQUEST_BIT != 0

    @property
    def name(self) -> str:
        """The command name; an answer is named CCA and not CCR (both share one dictionary command)."""
        if not self.is_request and self.logged_name.endswith("R"):
            return self.logged_name[:-1] + "A"
        return self.logged_name

    @property
    def label(self) -> str:
        """The name with the CC-Request-Type letter of a credit-control message: CCR-I, CCR-U, CCA-I, ..."""
        if self.name in ("CCR", "CCA"):
            for avp in self.avps:
                if avp.name == "CC-Request-Type" and avp.value in CC_REQUEST_LETTERS:
                    return f"{self.name}-{CC_REQUEST_LETTERS[avp.value]}"
        return self.name


class _BodyParser:
    """Read the lines of one message, after the mark |M|, into a header and AVPs."""

    def __init__(self) -> None:
        self.header: dict[str, str] = {}
        self.roots: list[Avp] = []
        self.stack: list[Avp] = []
        self.pending = ""

    def feed(self, line: str) -> None:
        text = line.lstrip(" |").rstrip()
        header = HEADER.match(text)
        start = AVP_START.match(text)
        attrs = AVP_ATTRS.match(text)
        if header:
            self.header[header.group(1)] = header.group(2)
        elif start:
            self.pending = start.group(1)
        elif attrs:
            self._open_avp(attrs.groups())
        elif text and set(text) == {"]"}:
            for _ in text:
                if self.stack:
                    self.stack.pop()
        elif self.stack and HEX.match(text):
            self.stack[-1].hex_bytes.extend(text.split())

    def _open_avp(self, attrs: tuple) -> None:
        code, flags, vendor, rest = attrs
        avp = Avp(self.pending, code, flags, vendor or "")
        (self.stack[-1].children if self.stack else self.roots).append(avp)
        if rest.strip():
            value = rest.strip()
            avp.value = (value.removesuffix("]")).strip()
        else:
            self.stack.append(avp)


def read_messages(lines: list[str]) -> list[Message]:
    """Return the messages of the log in order; a block without a header is not a message."""
    messages = []
    index = 0
    while index < len(lines):
        start = START.match(lines[index])
        index += 1
        if not start:
            continue
        parser = _BodyParser()
        while index < len(lines) and BODY.match(lines[index]):
            parser.feed(BODY.match(lines[index]).group(1))  # type: ignore[union-attr]
            index += 1
        if "flags" not in parser.header or "cmd-code" not in parser.header:
            continue
        direction = "sent" if start.group(2) == "Send" else "received"
        messages.append(Message(start.group(1), direction, start.group(3), parser.header, parser.roots))
    return messages


def number_messages(messages: list[Message], numbering: str) -> None:
    """Set the step and the sequence number of every message.

    step: a request and its answer share one number (the answer belongs to the open request of the
    opposite direction with the same cmd-code, Hop-by-Hop, and End-to-End identifiers).
    sequence: the messages are numbered in the order of the log.
    """
    if numbering not in NUMBERINGS:
        raise ValueError(f"numbering must be one of {', '.join(NUMBERINGS)}, not {numbering!r}")
    open_requests: dict[tuple, int] = {}
    step = 0
    for sequence, message in enumerate(messages, start=1):
        message.sequence = sequence
        header = message.header
        ids = (header.get("HbH-id", ""), header.get("EtE-id", ""), header["cmd-code"])
        opposite = "received" if message.direction == "sent" else "sent"
        if message.is_request:
            step += 1
            open_requests[(*ids, message.direction)] = step
            message.step = step
        elif (*ids, opposite) in open_requests:
            message.step = open_requests.pop((*ids, opposite))
        else:
            step += 1
            message.step = step
    if numbering == "sequence":
        for message in messages:
            message.step = message.sequence


def _printable(hex_bytes: list[str]) -> str | None:
    """The bytes as text when every one is a printable ASCII character, else None."""
    data = bytes(int(item, 16) for item in hex_bytes)
    if data and all(0x20 <= byte < 0x7F for byte in data):
        return data.decode("ascii")
    return None


def _integer(hex_bytes: list[str], signed: bool) -> int:
    """The bytes as one big-endian integer."""
    number = int("".join(hex_bytes), 16)
    if signed and hex_bytes and number >> (len(hex_bytes) * 8 - 1):
        number -= 1 << (len(hex_bytes) * 8)
    return number


def _time(value: str) -> str:
    """Seconds since 1900 as a date, such as 2026-10-27 14:00:52 +0000 UTC."""
    moment = NTP_EPOCH + timedelta(seconds=int(value))
    return moment.strftime("%Y-%m-%d %H:%M:%S +0000 UTC")


def _steps_name(name: str) -> str:
    """An XML element name for an AVP name: 3GPP-X becomes TGPP-X."""
    name = re.sub(r"^3GPP", "TGPP", name)
    return name if re.match(r"[A-Za-z_]", name) else f"_{name}"


def _leaf_text(avp: Avp, definition: Definition | None) -> str:
    """The value of a leaf AVP, typed by the dictionary when it knows the AVP."""
    kind = definition.type if definition else ""
    if avp.value is None and kind in NUMBER_TYPES and avp.hex_bytes:
        value: str | None = str(_integer(avp.hex_bytes, signed=kind in SIGNED_TYPES))
    else:
        value = avp.value
    if value is not None:
        if avp.name in TIME_AVPS and value.isdigit():
            return _time(value)
        return value
    text = _printable(avp.hex_bytes)
    return text if text is not None else "0x" + "".join(avp.hex_bytes).lower()


class _Writer:
    """Turn the messages into XML, with the AVP types of one dictionary."""

    def __init__(self, dictionary: Dictionary) -> None:
        self.dictionary = dictionary

    def definition(self, avp: Avp) -> Definition | None:
        return self.dictionary.lookup(avp.code, avp.vendor)

    def steps_avp(self, avp: Avp) -> ElementTree.Element:
        element = ElementTree.Element(_steps_name(avp.name))
        if avp.children:
            element.extend(self.steps_avp(child) for child in avp.children)
        else:
            element.text = _leaf_text(avp, self.definition(avp))
        return element

    def steps_message(self, message: Message) -> ElementTree.Element:
        root = ElementTree.Element(_steps_name(message.name))
        root.extend(self.steps_avp(avp) for avp in message.avps)
        return root

    def avp_element(self, avp: Avp) -> ElementTree.Element:
        definition = self.definition(avp)
        attrs = {"name": avp.name, "code": avp.code, "flags": avp.flags}
        if avp.vendor:
            attrs["vendor-id"] = avp.vendor
        if definition:
            attrs["type"] = definition.type
        if avp.value is not None:
            attrs["value"] = avp.value
        if avp.hex_bytes:
            attrs["hex"] = " ".join(avp.hex_bytes)
            text = _printable(avp.hex_bytes)
            if text is not None:
                attrs["text"] = text
        element = ElementTree.Element("avp", attrs)
        element.extend(self.avp_element(child) for child in avp.children)
        return element

    def avp_message(self, message: Message) -> ElementTree.Element:
        root = ElementTree.Element(
            "message",
            {
                "name": message.name,
                "direction": message.direction,
                "step": str(message.step),
                "sequence": str(message.sequence),
                "time": message.time,
            },
        )
        ElementTree.SubElement(root, "header", message.header)
        root.extend(self.avp_element(avp) for avp in message.avps)
        return root


def load_dictionary(data: bytes) -> Dictionary:
    """Read the Diameter dictionary of a run. Raise ValueError when it is not a usable dictionary."""
    return Dictionary.parse(data)


def decode_messages(
    text: str, dictionary: Dictionary, xml_format: str = DEFAULT_FORMAT, numbering: str = "step"
) -> list[tuple[str, str, Message]]:
    """Return (title, xml, message) for each Diameter message of a Seagull log, in log order."""
    if xml_format not in FORMATS:
        raise ValueError(f"format must be one of {', '.join(FORMATS)}, not {xml_format!r}")
    messages = read_messages(text.splitlines())
    number_messages(messages, numbering)
    writer = _Writer(dictionary)
    build = writer.steps_message if xml_format == "steps" else writer.avp_message
    decoded = []
    for message in messages:
        root = build(message)
        if hasattr(ElementTree, "indent"):  # Python 3.9 and later
            ElementTree.indent(root)
        xml = ElementTree.tostring(root, encoding="unicode", xml_declaration=False)
        title = f"{message.step:03d} {message.direction} {message.label}"
        decoded.append((title, xml, message))
    return decoded


def decode_log(
    text: str, dictionary: bytes | Dictionary, xml_format: str = DEFAULT_FORMAT, numbering: str = "step"
) -> list[tuple[str, str]]:
    """Return (title, xml) for every Diameter message of a Seagull log, in log order.

    The dictionary is the bytes of the run's dictionary.xml (or a parsed Dictionary). The title reads
    like "001 sent CCR". Returns [] when the log has no message.
    """
    if not isinstance(dictionary, Dictionary):
        dictionary = load_dictionary(dictionary)
    return [(title, xml) for title, xml, _ in decode_messages(text, dictionary, xml_format, numbering)]


def _write_files(log: Path, folder: Path, dictionary: Dictionary, xml_format: str, numbering: str) -> int:
    decoded = decode_messages(log.read_text(encoding="utf-8", errors="replace"), dictionary, xml_format, numbering)
    folder.mkdir(parents=True, exist_ok=True)
    digits = max(MIN_DIGITS, len(str(max((message.step for *_, message in decoded), default=0))))
    for _, xml, message in decoded:
        command = re.sub(r"[^\w.-]", "_", message.label)
        (folder / f"{message.step:0{digits}d}_{message.direction}_{command}.xml").write_text(xml, encoding="utf-8")
    return len(decoded)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Write each Diameter message of a Seagull log to an XML file.")
    parser.add_argument("log", type=Path, help="the Seagull log, for example *.client")
    parser.add_argument("--out", type=Path, help="a new or empty folder; default: LOG-xml next to the log")
    parser.add_argument(
        "--dictionary",
        type=Path,
        default=DEFAULT_DICTIONARY,
        help="the Diameter dictionary of the run (default: shared-ddrs/bulk/dictionary.xml)",
    )
    parser.add_argument("--numbering", choices=NUMBERINGS, default="step")
    parser.add_argument("--format", dest="xml_format", choices=FORMATS, default=DEFAULT_FORMAT)
    args = parser.parse_args(argv)

    if not args.log.is_file():
        sys.stderr.write(f"{args.log} is not a file\n")
        return 2
    if not args.dictionary.is_file():
        sys.stderr.write(f"dictionary not found: {args.dictionary}\n")
        return 2
    folder = args.out or args.log.with_name(f"{args.log.name}-xml")
    if folder.exists() and any(folder.iterdir()):
        sys.stderr.write(f"{folder} is not empty; give a new or empty one\n")
        return 2
    dictionary = load_dictionary(args.dictionary.read_bytes())
    count = _write_files(args.log, folder, dictionary, args.xml_format, args.numbering)
    if count == 0:
        sys.stderr.write(f"no Diameter message in {args.log}\n")
        return 1
    sys.stdout.write(f"wrote {count} file(s) to {folder}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
