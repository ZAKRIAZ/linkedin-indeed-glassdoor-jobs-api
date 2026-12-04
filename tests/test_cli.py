import contextlib
import csv
import io
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

from job_scraper_api import cli, client
from tests.helpers import StubApify, example_rows

RUN_SYNC = "POST /v2/actors/flash_scraper~multi-jobboard-scraper/run-sync-get-dataset-items"


def run_cli(*argv, env=None, out=None):
    """Run the CLI in-process; returns (exit code, stdout, stderr)."""
    out, err = out or io.StringIO(), io.StringIO()
    environment = {"no_proxy": "*", "NO_PROXY": "*"}
    environment.update(env or {})
    with mock.patch.dict(os.environ, environment, clear=True), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(list(argv))
        except SystemExit as exc:  # argparse exits on --help, --version and usage errors
            code = exc.code
    return code, out.getvalue() if isinstance(out, io.StringIO) else None, err.getvalue()


def windows_stdout():
    """A stdout like a redirected one on Windows with Python 3.14 or older: the cp1252 code page, and
    text mode, which turns every "\n" into "\r\n"."""
    raw = io.BytesIO()
    return raw, io.TextIOWrapper(raw, encoding="cp1252", newline="\r\n")


class ParserTests(unittest.TestCase):
    def test_help(self):
        code, out, _ = run_cli("--help")
        self.assertEqual(code, 0)
        self.assertIn("APIFY_TOKEN", out)
        self.assertIn("https://apify.com/flash_scraper/multi-jobboard-scraper", out)
        self.assertIn("billed to your Apify account", out)

    def test_version(self):
        code, out, _ = run_cli("--version")
        self.assertEqual(code, 0)
        self.assertIn("0.1.0", out)

    def test_an_empty_input_is_refused(self):
        code, _, err = run_cli()
        self.assertEqual(code, 2)
        self.assertIn("give a search term", err)

    def test_set_needs_field_equals_value(self):
        code, _, err = run_cli("nurse", "--set", "requireSalary")
        self.assertEqual(code, 2)
        self.assertIn("FIELD=VALUE", err)

    def test_missing_token(self):
        code, _, err = run_cli("nurse")
        self.assertEqual(code, 1)
        self.assertIn("APIFY_TOKEN", err)


class DryRunTests(unittest.TestCase):
    def dry(self, *argv):
        code, out, err = run_cli(*argv, "--dry-run")  # no token in the environment
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def test_run_sync_request(self):
        preview = self.dry("data analyst", "-l", "Austin, TX", "-n", "5")
        self.assertEqual(preview["method"], "POST")
        self.assertEqual(
            preview["url"],
            "https://api.apify.com/v2/actors/flash_scraper~multi-jobboard-scraper/"
            "run-sync-get-dataset-items?timeout=280",
        )
        self.assertEqual(preview["input"], {"searchTerm": "data analyst", "location": "Austin, TX", "maxResults": 5})
        self.assertEqual(preview["headers"]["Authorization"], "Bearer $APIFY_TOKEN")

    def test_async_request_uses_the_actor_timeout(self):
        preview = self.dry("nurse", "--async", "--memory", "1024", "--max-charge-usd", "0.25")
        self.assertTrue(preview["url"].endswith("/runs?memory=1024&maxTotalChargeUsd=0.25"))

    def test_flags_and_set_values(self):
        preview = self.dry(
            "nurse", "--sites", "indeed", "glassdoor", "--remote", "--hours-old", "72",
            "--require-salary", "--only-new",
            "--set", 'excludeTitleKeywords=["travel", "per diem"]',
            "--set", "countryIndeed=usa", "--set", "maxAgeDays=7",
        )
        self.assertEqual(preview["input"], {
            "searchTerm": "nurse", "sites": ["indeed", "glassdoor"], "isRemote": True, "hoursOld": 72,
            "requireSalary": True, "onlyNewJobs": True, "excludeTitleKeywords": ["travel", "per diem"],
            "countryIndeed": "usa", "maxAgeDays": 7,
        })

    def test_input_file_then_flags_then_set(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp, "input.json")
            path.write_text(json.dumps({"searchTerm": "old", "location": "Austin, TX", "maxResults": 50}))
            preview = self.dry("--input", str(path), "new", "-n", "10", "--set", "location=Denver, CO")
        self.assertEqual(preview["input"], {"searchTerm": "new", "location": "Denver, CO", "maxResults": 10})

    def test_input_file_must_be_an_object(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp, "input.json")
            path.write_text("[1, 2]")
            code, _, err = run_cli("--input", str(path), "--dry-run")
        self.assertEqual(code, 2)
        self.assertIn("JSON object", err)


class OutputTests(unittest.TestCase):
    def test_csv_cells(self):
        stream = io.StringIO()
        cli.write_rows([{"a": None, "b": True, "c": ["x", "y"], "d": 1.5}, {"e": "only here"}], "csv", stream)
        lines = list(csv.reader(io.StringIO(stream.getvalue())))
        self.assertEqual(lines[0], ["a", "b", "c", "d", "e"])
        self.assertEqual(lines[1], ["", "true", '["x", "y"]', "1.5", ""])
        self.assertEqual(lines[2], ["", "", "", "", "only here"])

    def test_jsonl(self):
        stream = io.StringIO()
        cli.write_rows([{"title": "Analyst é"}, {"title": "b"}], "jsonl", stream)
        self.assertEqual(stream.getvalue().splitlines(), ['{"title": "Analyst é"}', '{"title": "b"}'])

    def test_no_rows_writes_no_csv(self):
        stream = io.StringIO()
        cli.write_rows([], "csv", stream)
        self.assertEqual(stream.getvalue(), "")


class EndToEndTests(unittest.TestCase):
    """The CLI against a local stub of the Apify API (real HTTP, real urllib, no Apify)."""

    def test_run_sync_to_csv(self):
        rows = example_rows()
        with StubApify({RUN_SYNC: (201, rows)}) as stub, tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(client, "API_BASE", stub.base):
            out_path = pathlib.Path(tmp, "jobs.csv")
            code, _, err = run_cli("data analyst", "-l", "Austin, TX", "-n", "5", "--format", "csv",
                                   "-o", str(out_path), env={"APIFY_TOKEN": "stub-token"})
            with open(out_path, encoding="utf-8", newline="") as handle:
                table = list(csv.reader(handle))
        self.assertEqual(code, 0, err)
        self.assertEqual(table[0], list(rows[0]))
        self.assertEqual(len(table), len(rows) + 1)
        sent = stub.seen[0]
        self.assertEqual(sent["query"], {"timeout": "280"})
        self.assertEqual(sent["headers"]["Authorization"], "Bearer stub-token")
        self.assertEqual(sent["body"], {"searchTerm": "data analyst", "location": "Austin, TX", "maxResults": 5})
        self.assertIn(f"{len(rows)} rows (", err)

    def test_async_prints_status_and_board_summary(self):
        run = {"id": "r1", "status": "RUNNING", "defaultDatasetId": "d1", "defaultKeyValueStoreId": "k1"}
        done = dict(run, status="SUCCEEDED", statusMessage="Done — 2 jobs delivered.")
        routes = {
            "POST /v2/actors/flash_scraper~multi-jobboard-scraper/runs": (201, {"data": run}),
            "GET /v2/actor-runs/r1": (200, {"data": done}),
            "GET /v2/datasets/d1/items": (200, [{"title": "a", "site": "indeed"}, {"title": "b", "site": "linkedin"}]),
            "GET /v2/key-value-stores/k1/records/RUN_SUMMARY": (200, {
                "jobs_per_board": {"indeed": 1, "linkedin": 1},
                "per_board_status": {"glassdoor": "blocked or erroring: 403"},
            }),
        }
        with StubApify(routes) as stub, mock.patch.object(client, "API_BASE", stub.base):
            code, out, err = run_cli("nurse", "--async", "--format", "jsonl", env={"APIFY_TOKEN": "t"})
        self.assertEqual(code, 0, err)
        self.assertEqual(len(out.splitlines()), 2)
        self.assertIn("status message: Done — 2 jobs delivered.", err)
        self.assertIn('per_board_status: {"glassdoor": "blocked or erroring: 403"}', err)
        self.assertNotIn("timeout", stub.seen[0]["query"])

    def test_a_failed_async_run_exits_1(self):
        run = {"id": "r1", "status": "FAILED", "defaultDatasetId": "d1", "defaultKeyValueStoreId": "k1"}
        routes = {
            "POST /v2/actors/flash_scraper~multi-jobboard-scraper/runs": (201, {"data": run}),
            "GET /v2/actor-runs/r1": (200, {"data": run}),
            "GET /v2/datasets/d1/items": (200, []),
        }
        with StubApify(routes) as stub, mock.patch.object(client, "API_BASE", stub.base):
            code, out, err = run_cli("nurse", "--async", env={"APIFY_TOKEN": "t"})
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out), [])
        self.assertIn("run r1: FAILED", err)

    def test_out_of_credit(self):
        body = {"error": {"type": "not-enough-usage-to-run-paid-actor", "message": "Not enough credit"}}
        with StubApify({RUN_SYNC: (402, body)}) as stub, mock.patch.object(client, "API_BASE", stub.base):
            code, out, err = run_cli("nurse", env={"APIFY_TOKEN": "t"})
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("HTTP 402 not-enough-usage-to-run-paid-actor", err)
        self.assertIn("out of credit", err)

    def test_zero_rows_is_not_an_error(self):
        with StubApify({RUN_SYNC: (201, [])}) as stub, mock.patch.object(client, "API_BASE", stub.base):
            code, out, err = run_cli("underwater welder", "-l", "Fargo, ND", env={"APIFY_TOKEN": "t"})
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), [])
        self.assertIn("0 rows", err)


class WindowsStdoutTests(unittest.TestCase):
    """Rows written to a cp1252, text-mode stdout: no crash, valid UTF-8, one line ending per row."""

    def rows(self):
        rows = example_rows()  # each example row with a salary has "–" in salary_text
        rows[0] = dict(rows[0], title="Barista ☕ – Café Crème")  # an emoji cp1252 cannot encode
        return rows

    def test_json_rows_are_utf8(self):
        rows = self.rows()
        raw, stdout = windows_stdout()
        with StubApify({RUN_SYNC: (201, rows)}) as stub, mock.patch.object(client, "API_BASE", stub.base):
            code, _, err = run_cli("barista", env={"APIFY_TOKEN": "t"}, out=stdout)
        stdout.flush()
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(raw.getvalue().decode("utf-8")), rows)

    def test_csv_rows_are_utf8_with_one_line_break_each(self):
        rows = self.rows()
        raw, stdout = windows_stdout()
        with StubApify({RUN_SYNC: (201, rows)}) as stub, mock.patch.object(client, "API_BASE", stub.base):
            code, _, err = run_cli("barista", "--format", "csv", env={"APIFY_TOKEN": "t"}, out=stdout)
        stdout.flush()
        self.assertEqual(code, 0, err)
        table = list(csv.reader(io.StringIO(raw.getvalue().decode("utf-8"), newline="")))
        self.assertEqual(len(table), len(rows) + 1)  # "\r\r\n" row ends would read as blank rows
        self.assertEqual(table[1][table[0].index("title")], "Barista ☕ – Café Crème")

    def test_csv_bytes_on_a_windows_stdout(self):
        raw, stdout = windows_stdout()
        cli.prefer_utf8(stdout)
        cli.write_rows([{"title": "Barista ☕", "salary_text": "$1–$2"}], "csv", stdout)
        stdout.flush()
        self.assertEqual(raw.getvalue(), "title,salary_text\r\nBarista ☕,$1–$2\r\n".encode("utf-8"))

    def test_dry_run_preview_is_utf8(self):
        raw, stdout = windows_stdout()
        code, _, err = run_cli("barista ☕", "-l", "Zürich", "--dry-run", out=stdout)
        stdout.flush()
        self.assertEqual(code, 0, err)
        preview = json.loads(raw.getvalue().decode("utf-8"))
        self.assertEqual(preview["input"], {"searchTerm": "barista ☕", "location": "Zürich"})

    def test_csv_file_rows_end_with_a_single_newline(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp, "jobs.csv")
            with open(path, "w", encoding="utf-8", newline="") as handle:
                cli.write_rows([{"a": "x"}, {"a": "y"}], "csv", handle)
            self.assertEqual(path.read_bytes(), b"a\nx\ny\n")


if __name__ == "__main__":
    unittest.main()
