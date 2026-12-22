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

"""ddrs.pyz: run a bulk workbook on a developer machine with the runner's own code.

    ddrs.pyz run <workbook.xlsx | folder> [--env FILE] [--seagull PATH] [--results DIR] [--dry-run]
    ddrs.pyz validate <workbook.xlsx | folder>
    ddrs.pyz xlsx-template <file.xlsx>
    ddrs.pyz --version

The workbook is a path in the test repository: relative to the current folder or absolute. The test
repository is the folder above tools/ddrs/ddrs.pyz (override with --project).

Environment: the environment-configuration template (default environment-configuration/
environment-configuration-template.json, or --env). ${VAR} values come from the variables of this shell.
Budget: ATP_RUN_TIMEOUT_SECONDS, 1800 s for a local run unless set. Seagull: --seagull, SEAGULL_BINARY,
or seagull on PATH.

Results: <folder of the workbook>/ddrs-results/<time>/ with Allure files and attachments. The result
workbook <name>.result.xlsx is written next to the input workbook.

Exit: 0 passed, 1 failed, 2 broken or setup error. Validation exits 0 only when every row is valid.
"""

import argparse
import os
import sys
import tempfile
import time
from pathlib import Path

import ddrs_allure
import ddrs_bulk
import ddrs_contract
import ddrs_engine
import ddrs_environment
import ddrs_families
import ddrs_seagull
import ddrs_version
import ddrs_xlsx

LOCAL_BUDGET_SECONDS = 1800
DEFAULT_ENVIRONMENT = Path("environment-configuration", "environment-configuration-template.json")
RESULTS_FOLDER = "ddrs-results"


class SetupError(Exception):
    """The command cannot start: a missing file, an unusable setting or a missing Seagull."""


def project_root(explicit=None):
    if explicit:
        return Path(explicit).resolve()
    # ddrs.pyz lives at <test repository>/tools/ddrs/ddrs.pyz
    return Path(os.path.abspath(sys.argv[0])).parents[2]


def repo_relative(value, root, cwd):
    """Repository-relative path (forward slashes) of a workbook or folder given on the command line."""
    path = Path(value)
    if not path.is_absolute():
        here = Path(cwd) / path
        path = here if here.exists() else root / path
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError as error:
        raise SetupError(f"{value} is outside the test repository {root}") from error


def selection_for(root, selection):
    """TEST_PARAMS entry for a path: a file is one test, a folder is a scope."""
    return [("test" if (root / selection).is_file() else "scope", selection)]


def environment_source(path, root):
    if path is None:
        source = root / DEFAULT_ENVIRONMENT
    else:
        given = Path(path)
        source = given if given.is_absolute() or given.exists() else root / given
    if not source.is_file():
        raise SetupError(f"environment configuration not found: {source} (use --env)")
    return source


def load_environment(source, environ):
    """Render the template with the variables of this shell and load it through the runner's loader."""
    rendered = ddrs_environment.render(source.read_text(encoding="utf-8-sig"), environ)
    with tempfile.TemporaryDirectory(prefix="ddrs-env-") as directory:
        target = Path(directory) / ddrs_environment.ENVIRONMENT_FILE
        target.write_text(rendered, encoding="utf-8")
        return ddrs_environment.load(target)


def local_budget(environ):
    """ATP_RUN_TIMEOUT_SECONDS for a local run: LOCAL_BUDGET_SECONDS unless the shell sets it."""
    if not environ.get("ATP_RUN_TIMEOUT_SECONDS", "").strip():
        environ["ATP_RUN_TIMEOUT_SECONDS"] = str(LOCAL_BUDGET_SECONDS)
    return ddrs_engine.positive_int("ATP_RUN_TIMEOUT_SECONDS", LOCAL_BUDGET_SECONDS)


def command_run(args):
    root = project_root(args.project)
    selection = repo_relative(args.workbook, root, os.getcwd())
    input_dir = root / selection
    input_dir = input_dir if input_dir.is_dir() else input_dir.parent
    if args.seagull:
        os.environ["SEAGULL_BINARY"] = args.seagull
    if not args.dry_run and ddrs_seagull.resolve_binary(os.environ.get("SEAGULL_BINARY")) is None:
        source = "--seagull" if args.seagull else "SEAGULL_BINARY" if os.environ.get("SEAGULL_BINARY") else "default"
        details = "\n  ".join(ddrs_seagull.diagnose_binary(os.environ.get("SEAGULL_BINARY"), source))
        raise SetupError("Seagull executable not found; pass --seagull PATH or set SEAGULL_BINARY\n  " + details)
    budget = local_budget(os.environ)
    seagull_timeout = ddrs_engine.positive_int("SEAGULL_TIMEOUT_SECONDS", 120, 600)
    document = load_environment(environment_source(args.env, root), os.environ)
    peer = ddrs_engine.peer_values(document)
    secrets = ddrs_environment.secrets(document)
    runs = ddrs_contract.resolve_runs(root, selection_for(root, selection), os.environ)

    stamp = time.strftime("%Y%m%d-%H%M%S")
    results = Path(args.results) if args.results else input_dir / RESULTS_FOLDER / stamp / "allure-results"
    deadline = time.monotonic() + budget
    links = ddrs_version.environment_rows(root)
    statuses = []
    for run in runs:
        if run.error:
            statuses.append(ddrs_engine.broken_run(run, results, secrets, run.error))
        elif not run.bulk:
            statuses.append(
                ddrs_engine.broken_run(
                    run, results, secrets, "ddrs.pyz runs bulk workbooks only; template scenarios need the runner"
                )
            )
        else:
            try:
                statuses.extend(
                    ddrs_bulk.execute(
                        run,
                        peer,
                        document,
                        results,
                        secrets,
                        deadline,
                        seagull_timeout,
                        links,
                        dry_run=args.dry_run,
                        result_dir=input_dir,
                    )
                )
            except Exception as error:
                statuses.append(ddrs_engine.broken_run(run, results, secrets, str(error) or type(error).__name__))
    ddrs_allure.write_metadata(results, links, secrets)
    if not list(results.glob("*-result.json")):
        ddrs_allure.broken_result(results, "No Allure results were produced", secrets)
        return 2
    print(f"allure results: {results}")
    return ddrs_engine.exit_code(statuses)


def command_validate(args):
    """Profile, schema, every family of the repository, rows.

    The families are checked whether the workbook uses them or not.
    """
    root = project_root(args.project)
    selection = repo_relative(args.workbook, root, os.getcwd())
    problems = 0
    for run in ddrs_contract.resolve_runs(root, selection_for(root, selection), os.environ):
        if run.error:
            print(f"ERROR {run.folder}: {run.error}")
            problems += 1
            continue
        if not run.bulk:
            print(f"ERROR {run.folder}: not a bulk workbook")
            problems += 1
            continue
        try:
            ddrs_bulk.load_profile(run.bulk.profile)
        except (OSError, ValueError) as error:
            print(f"ERROR profile: {error}")
            problems += 1
        try:
            workbook = ddrs_xlsx.read(run.bulk.workbook)
        except ddrs_xlsx.SchemaError as error:
            print("ERROR schema: " + "; ".join(error.messages))
            problems += 1
            continue
        except Exception as error:  # unreadable file
            print(f"ERROR workbook could not be read: {error}")
            problems += 1
            continue
        try:
            catalog = ddrs_families.load_catalog(run.bulk.families)
        except ddrs_families.CatalogError as error:
            for message in error.messages:
                print(f"ERROR families: {message}")
            print("ERROR rows not checked: the families are invalid")
            problems += len(error.messages) + 1
            continue
        prepared, failed = ddrs_bulk.prepare_families(catalog, list(catalog.variants))
        for name in sorted(failed):
            print(f"ERROR family {name}: {failed[name]}")
            problems += 1
        for row in workbook.rows:
            variant = catalog.variant_for(row.values["USAGE TYPE"])
            if variant is not None and variant.name in failed:
                print(f"ERROR row {row.number}: family {variant.name}: {failed[variant.name]}")
                problems += 1
                continue
            errors = ddrs_bulk.validate_row(row, variant, prepared[variant.name] if variant else None)
            if errors:
                print(f"ERROR row {row.number}: " + "; ".join(errors))
                problems += 1
        print(f"{run.bulk.workbook.name}: {len(workbook.rows)} row(s) checked")
    print("OK" if not problems else f"{problems} problem(s)")
    return 0 if not problems else 2


def command_xlsx_template(args):
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.title = "Usages"
    sheet.append(list(ddrs_xlsx.HEADERS))
    book.save(args.path)
    print(f"written {args.path}: schema v2 header, {len(ddrs_xlsx.HEADERS)} columns")
    return 0


def build_parser():
    parser = argparse.ArgumentParser(prog="ddrs.pyz", description="DDRS bulk usage runner for local use.")
    parser.add_argument("--version", action="version", version=f"ddrs {ddrs_version.VERSION}")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="send the usages of a workbook and check the cost")
    run.add_argument("workbook", help="workbook (.xlsx) or folder, inside the test repository")
    run.add_argument("--env", help="environment configuration template (default: the repository's)")
    run.add_argument("--seagull", help="Seagull executable (default: SEAGULL_BINARY or PATH)")
    run.add_argument("--results", help="Allure results folder (default: next to the workbook)")
    run.add_argument("--dry-run", action="store_true", help="render and check every row; send nothing")
    run.add_argument("--project", help="test repository root (default: the folder above tools/ddrs)")
    run.set_defaults(handler=command_run)

    validate = commands.add_parser("validate", help="check the schema and every row, without sending")
    validate.add_argument("workbook")
    validate.add_argument("--project")
    validate.set_defaults(handler=command_validate)

    template = commands.add_parser("xlsx-template", help="write an empty workbook with the schema v2 header")
    template.add_argument("path")
    template.set_defaults(handler=command_xlsx_template)
    return parser


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except (SetupError, ValueError, OSError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
