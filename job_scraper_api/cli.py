"""Command line for the job scraper API client.

    python -m job_scraper_api "data analyst" --location "Austin, TX" --max-results 5 -o jobs.json

Rows go to stdout (or --output); progress and the per-board summary go to stderr.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, TextIO

from . import __version__
from .client import ACTOR_ID, RUN_SYNC_TIMEOUT_SECS, TOKEN_ENV, ApifyError, JobsClient, build_input

DESCRIPTION = (
    "Search LinkedIn, Indeed and Glassdoor jobs with the Job Board Scraper actor on Apify "
    "(https://apify.com/flash_scraper/multi-jobboard-scraper) and get one deduplicated row per job. "
    f"Needs your own Apify API token in the {TOKEN_ENV} environment variable; "
    "runs are billed to your Apify account."
)

EPILOG = """\
boards (--sites):
  default      linkedin indeed glassdoor
  remote-only  remotive jobicy himalayas hn_hiring remoteok weworkremotely working_nomads
  opt-in       devitjobs_us devitjobs_uk naukri (places in India) bdjobs (places in Bangladesh)

examples:
  python -m job_scraper_api "data analyst" -l "Austin, TX" -n 5
  python -m job_scraper_api "python developer" --remote --sites remotive remoteok himalayas --format csv -o jobs.csv
  python -m job_scraper_api "nurse" -l "Dallas, TX" --require-salary --set excludeTitleKeywords='["travel"]'
  python -m job_scraper_api --input examples/input.json --dry-run

All input fields: https://apify.com/flash_scraper/multi-jobboard-scraper/input-schema
"""


class _Captured(Exception):
    """Raised by the dry-run opener: carries the request instead of sending it."""

    def __init__(self, request: Any):
        super().__init__("dry run")
        self.request = request


def _capture(request: Any, timeout: Optional[float] = None) -> Any:
    raise _Captured(request)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m job_scraper_api",
        description=DESCRIPTION,
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "search_term",
        nargs="?",
        help='job title or keywords, e.g. "data analyst" (sent as searchTerm)',
    )
    search = parser.add_argument_group("search")
    search.add_argument(
        "-l", "--location",
        help='city, state or country, e.g. "Austin, TX"; leave it out to search the whole country '
             "on Indeed/Glassdoor (USA unless countryIndeed says otherwise)",
    )
    search.add_argument(
        "--sites", nargs="+", metavar="BOARD",
        help="boards to search (see the list below); the form default is linkedin indeed glassdoor",
    )
    search.add_argument(
        "-n", "--max-results", type=int, metavar="N",
        help="rows asked from each board per search, 1-500 (actor default: 20)",
    )
    search.add_argument("--remote", action="store_true", help="remote jobs only (isRemote)")
    search.add_argument(
        "--hours-old", type=int, metavar="H", help="only postings from the last H hours (hoursOld)"
    )
    search.add_argument(
        "--require-salary", action="store_true",
        help="keep only rows with a salary figure; dropped rows are not billed (requireSalary)",
    )
    search.add_argument(
        "--only-new", action="store_true",
        help="monitoring mode (onlyNewJobs): deliver and bill only postings this search has not "
             "delivered before",
    )
    search.add_argument(
        "--set", action="append", default=[], metavar="FIELD=VALUE",
        help="any other actor input field; VALUE is read as JSON when it parses, else as text "
             "(repeatable)",
    )
    search.add_argument(
        "--input", metavar="FILE",
        help="JSON file holding a full actor input; the options above are applied on top of it",
    )
    output = parser.add_argument_group("output")
    output.add_argument("--format", choices=("json", "jsonl", "csv"), default="json",
                        help="output format (default: json)")
    output.add_argument("-o", "--output", metavar="FILE", help="write rows to FILE instead of stdout")
    output.add_argument(
        "--fields", metavar="COLS",
        help="comma-separated columns to keep, e.g. title,company,location,salary_text,job_url",
    )
    run = parser.add_argument_group("run")
    run.add_argument(
        "--timeout", type=int, metavar="SECS",
        help=f"run timeout in seconds (default {RUN_SYNC_TIMEOUT_SECS}: Apify's run-sync endpoint "
             "stops waiting at 300 s; with --async the actor's own default applies)",
    )
    run.add_argument("--memory", type=int, metavar="MB", help="run memory in MB (actor default: 1024)")
    run.add_argument(
        "--max-charge-usd", type=float, metavar="USD",
        help="the most this run may charge your account (Apify maxTotalChargeUsd)",
    )
    run.add_argument(
        "--async", dest="use_async", action="store_true",
        help="start the run and poll it instead of one run-sync request (for runs that may take "
             "over 300 s); also prints the run's status message and per-board summary",
    )
    run.add_argument("--actor", default=ACTOR_ID, help=f"actor to call (default: {ACTOR_ID})")
    run.add_argument(
        "--dry-run", action="store_true",
        help="print the request that would be sent and exit (no token needed, nothing is billed)",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _parse_set(items: Sequence[str], parser: argparse.ArgumentParser) -> Dict[str, Any]:
    fields: Dict[str, Any] = {}
    for item in items:
        name, sep, raw = item.partition("=")
        if not sep or not name.strip():
            parser.error(f"--set needs FIELD=VALUE, got {item!r}")
        try:
            value = json.loads(raw)
        except ValueError:
            value = raw
        fields[name.strip()] = value
    return fields


def build_run_input(args: argparse.Namespace, parser: argparse.ArgumentParser) -> Dict[str, Any]:
    """--input file first, then the flags, then --set (later ones win)."""
    run_input: Dict[str, Any] = {}
    if args.input:
        try:
            with open(args.input, encoding="utf-8") as handle:
                loaded = json.load(handle)
        except (OSError, ValueError) as exc:
            parser.error(f"cannot read --input {args.input}: {exc}")
        if not isinstance(loaded, dict):
            parser.error("--input must hold a JSON object")
        run_input.update(loaded)
    run_input.update(
        build_input(
            args.search_term,
            args.location,
            sites=args.sites,
            max_results=args.max_results,
            isRemote=True if args.remote else None,
            hoursOld=args.hours_old,
            requireSalary=True if args.require_salary else None,
            onlyNewJobs=True if args.only_new else None,
        )
    )
    run_input.update(_parse_set(args.set, parser))
    return run_input


def _csv_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def prefer_utf8(stream: TextIO) -> None:
    """Switch a real text stream (stdout) to UTF-8 before rows are written to it.

    Rows carry characters such as the "–" of a salary range in salary_text, and on Windows (Python
    3.14 or older) a redirected stdout defaults to a legacy code page such as cp1252: accented text
    and dashes would then not be valid UTF-8, and an emoji would crash the CLI after the run was billed.
    """
    reconfigure = getattr(stream, "reconfigure", None)
    encoding = (getattr(stream, "encoding", None) or "").lower().replace("-", "").replace("_", "")
    if reconfigure is not None and encoding != "utf8":
        try:
            reconfigure(encoding="utf-8")
        except (ValueError, OSError):  # pragma: no cover - a stream that cannot switch keeps its own
            pass


def write_rows(rows: List[Dict[str, Any]], fmt: str, stream: TextIO) -> None:
    if fmt == "json":
        json.dump(rows, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    elif fmt == "jsonl":
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    elif rows:  # csv: one header, every column seen, in first-seen order
        columns: List[str] = []
        for row in rows:
            columns.extend(key for key in row if key not in columns)
        # "\n" row ends: a file opened with newline="" keeps them as they are, and a text-mode stdout
        # turns them into the platform's line ending (the csv default "\r\n" became "\r\r\n" there).
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([_csv_cell(row.get(column)) for column in columns])


def _board_counts(rows: List[Dict[str, Any]]) -> str:
    counts = Counter(str(row.get("site") or "unknown") for row in rows)
    return ", ".join(f"{board} {count}" for board, count in counts.most_common())


def _dry_run(client: JobsClient, args: argparse.Namespace, run_input: Dict[str, Any],
             fields: Optional[List[str]], timeout: Optional[int]) -> int:
    try:
        if args.use_async:
            client.start(run_input, timeout_secs=timeout, memory_mbytes=args.memory,
                         max_total_charge_usd=args.max_charge_usd)
        else:
            client.run_sync(run_input, timeout_secs=timeout, memory_mbytes=args.memory,
                            max_total_charge_usd=args.max_charge_usd, fields=fields)
    except _Captured as captured:
        request = captured.request
        preview = {
            "method": request.get_method(),
            "url": request.full_url,
            "headers": {"Authorization": f"Bearer ${TOKEN_ENV}", "Content-Type": "application/json"},
            "input": run_input,
        }
        prefer_utf8(sys.stdout)
        json.dump(preview, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return 0
    raise AssertionError("dry run sent nothing")  # pragma: no cover


def _emit(rows: List[Dict[str, Any]], args: argparse.Namespace) -> None:
    if args.output:
        with open(args.output, "w", encoding="utf-8", newline="") as handle:
            write_rows(rows, args.format, handle)
    else:
        prefer_utf8(sys.stdout)
        write_rows(rows, args.format, sys.stdout)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    run_input = build_run_input(args, parser)
    if not run_input:
        parser.error("give a search term, --input FILE or --set FIELD=VALUE (an empty input would "
                     "run the actor's default 'software engineer' search)")
    fields = [f.strip() for f in args.fields.split(",") if f.strip()] if args.fields else None
    timeout = args.timeout if args.timeout is not None else (None if args.use_async else RUN_SYNC_TIMEOUT_SECS)
    if not args.use_async and timeout is not None and timeout > 290:
        print(f"note: run-sync stops waiting at 300 s (HTTP 408); --timeout {timeout} only makes "
              "sense with --async", file=sys.stderr)

    if args.dry_run:
        return _dry_run(JobsClient(token="dry-run", actor_id=args.actor, opener=_capture),
                        args, run_input, fields, timeout)

    try:
        client = JobsClient(actor_id=args.actor)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    try:
        if args.use_async:
            run, rows = client.run(run_input, timeout_secs=timeout, memory_mbytes=args.memory,
                                   max_total_charge_usd=args.max_charge_usd, fields=fields)
            print(f"run {run.get('id')}: {run.get('status')}", file=sys.stderr)
            if run.get("statusMessage"):
                print(f"status message: {run['statusMessage']}", file=sys.stderr)
            try:
                summary = client.run_summary(run) or {}
            except (ApifyError, OSError, ValueError):
                summary = {}
            for key in ("jobs_per_board", "per_board_status"):
                if summary.get(key):
                    print(f"{key}: {json.dumps(summary[key], ensure_ascii=False)}", file=sys.stderr)
            ok = run.get("status") == "SUCCEEDED"
        else:
            rows = client.run_sync(run_input, timeout_secs=timeout, memory_mbytes=args.memory,
                                   max_total_charge_usd=args.max_charge_usd, fields=fields)
            ok = True
    except ApifyError as exc:
        print(f"error: Apify API answered {exc}", file=sys.stderr)
        if exc.status == 401:
            print(f"hint: check the token in {TOKEN_ENV}", file=sys.stderr)
        elif exc.status == 402:
            print("hint: your Apify account is out of credit or over a plan limit", file=sys.stderr)
        elif exc.status == 408:
            print("hint: the run outlived the 300 s run-sync window and goes on in your Apify "
                  "account; ask for fewer rows or use --async", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"error: network problem talking to the Apify API: {exc}", file=sys.stderr)
        if not args.use_async:
            print("hint: if the run had started, it goes on in your Apify account (Console > Runs)",
                  file=sys.stderr)
        return 1

    _emit(rows, args)
    if rows:
        boards = _board_counts(rows) if any("site" in row for row in rows) else ""
        print(f"{len(rows)} rows" + (f" ({boards})" if boards else ""), file=sys.stderr)
    else:
        print("0 rows: nothing matched, nothing was new, or the boards were blocked this run. "
              "Use --async to see the run's status message, which says which.", file=sys.stderr)
    return 0 if ok else 1
