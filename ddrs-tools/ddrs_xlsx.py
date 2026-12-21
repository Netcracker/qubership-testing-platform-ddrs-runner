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

"""Bulk input workbook, schema v2: read it strictly and write the outcome as a separate file.

Schema v2 (draft, unstable): the header is row 1 of the first sheet. Every canonical name appears at
most once. Required columns are the ones the runner reads; optional columns may be absent (their
values are "" in Row.values); output columns may be absent in the input and are appended to the result.
There are no synonyms. Columns that are not in the schema are kept in the result file as they are.
The input file is never changed.

All schema problems are collected and reported together (see SchemaError), so one run shows
every missing column instead of one per attempt.
"""

from dataclasses import dataclass, field
from pathlib import Path

import openpyxl
from openpyxl.styles import PatternFill

REQUIRED_HEADERS = (
    "TC ID",
    "CALLING NUMBER",
    "ACCOUNT NUMBER",
    "USAGE TYPE",
    "EVENT COST ER",
    "B",
    "IMSI",
    "RG",
    "DURATION",
)
OPTIONAL_HEADERS = ("ID", "EVENT TYPE", "DIRECTION", "A")
# Written by the run. Input files may omit them; the missing ones are appended to the result.
OUTPUT_HEADERS = ("STATUS", "ERROR DESC", "SESSION ID", "BUCKET", "EVENT COST AR", "EVENT COST AR (ND)", "TC STATUS")
# Every known column, in the order of the schema template (xlsx-template writes this row).
HEADERS = (
    "ID",
    "TC ID",
    "CALLING NUMBER",
    "IMSI",
    "ACCOUNT NUMBER",
    "USAGE TYPE",
    "EVENT TYPE",
    "DIRECTION",
    "RG",
    "A",
    "B",
    "DURATION",
    "STATUS",
    "ERROR DESC",
    "SESSION ID",
    "BUCKET",
    "EVENT COST ER",
    "EVENT COST AR",
    "EVENT COST AR (ND)",
    "TC STATUS",
)
FILLS = {
    "PASSED": "FFC6EFCE",  # green
    "FAILED": "FFFFC7CE",  # red
    "BROKEN": "FFFFEB9C",  # amber
}


class SchemaError(ValueError):
    """The workbook does not match schema v2. messages lists every violation."""

    def __init__(self, messages):
        self.messages = list(messages)
        super().__init__("; ".join(self.messages))


@dataclass
class Row:
    number: int  # 1-based sheet row, as Excel shows it
    values: dict  # canonical header -> text ("" when empty or the column is absent)
    extras: dict = field(default_factory=dict)  # unknown header -> raw cell value


@dataclass
class Workbook:
    path: Path
    headers: dict  # canonical header present in the file -> column index (0-based)
    extra_headers: list  # unknown headers, in column order
    rows: list  # non-empty data rows only


def cell_text(value):
    """Cell value as text. Integral numbers lose their ".0"; long numbers stay digits."""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    return str(value).strip()


def read(path):
    """Read schema v2 from path. Raises SchemaError with every header problem."""
    book = openpyxl.load_workbook(path, data_only=True)
    sheet = book.worksheets[0]
    raw = [cell_text(cell) for cell in next(sheet.iter_rows(min_row=1, max_row=1, values_only=True), ())]
    errors = []
    indexes = {}
    for index, name in enumerate(raw):
        if name in HEADERS:
            if name in indexes:
                errors.append(f"duplicate column {name!r}")
            indexes.setdefault(name, index)
    missing = [name for name in REQUIRED_HEADERS if name not in indexes]
    if missing:
        errors.append("missing column(s): " + ", ".join(missing))
    if errors:
        raise SchemaError(errors)

    extra = [(index, name) for index, name in enumerate(raw) if name and name not in HEADERS]
    rows = []
    for number, values in enumerate(sheet.iter_rows(min_row=2, values_only=True), start=2):
        texts = {
            name: cell_text(values[indexes[name]]) if name in indexes and indexes[name] < len(values) else ""
            for name in HEADERS
        }
        extras = {name: values[index] for index, name in extra if index < len(values)}
        if not any(texts.values()) and not any(v not in (None, "") for v in extras.values()):
            continue
        rows.append(Row(number=number, values=texts, extras=extras))
    return Workbook(path=Path(path), headers=dict(indexes), extra_headers=[name for _, name in extra], rows=rows)


@dataclass
class Outcome:
    """Values written to the output columns of one row."""

    status: str = ""  # Usage Created | Failed | Broken
    error: str = ""  # ERROR DESC
    session_id: str = ""
    bucket: str = ""
    cost_ar: str = ""
    cost_ar_nd: str = ""
    tc_status: str = ""  # PASSED | FAILED | BROKEN


def write_result(source, target, outcomes):
    """Copy source to target with the output columns of every row in outcomes filled.

    outcomes maps the sheet row number to an Outcome. Input cells and unknown columns are kept.
    Output columns missing from the input are appended to the header row after the last used column.
    """
    book = openpyxl.load_workbook(source)
    sheet = book.worksheets[0]
    header_cells = list(sheet[1])
    columns = {}
    for index, cell in enumerate(header_cells, start=1):
        name = cell_text(cell.value)
        if name in HEADERS:
            columns.setdefault(name, index)
    used = [index for index, cell in enumerate(header_cells, start=1) if cell_text(cell.value)]
    next_column = (max(used) if used else 0) + 1
    for name in OUTPUT_HEADERS:
        if name not in columns:
            sheet.cell(row=1, column=next_column, value=name)
            columns[name] = next_column
            next_column += 1
    for number, outcome in outcomes.items():
        values = {
            "STATUS": outcome.status,
            "ERROR DESC": outcome.error,
            "SESSION ID": outcome.session_id,
            "BUCKET": outcome.bucket,
            "EVENT COST AR": outcome.cost_ar,
            "EVENT COST AR (ND)": outcome.cost_ar_nd,
            "TC STATUS": outcome.tc_status,
        }
        for name in OUTPUT_HEADERS:
            cell = sheet.cell(row=number, column=columns[name])
            cell.value = values[name]
            if name == "TC STATUS":
                color = FILLS.get(outcome.tc_status)
                cell.fill = PatternFill(fill_type="solid", fgColor=color) if color else PatternFill()
    book.save(target)
    return Path(target)
