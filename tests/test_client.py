import os
import unittest
import urllib.error
from unittest import mock

from job_scraper_api import ACTOR_ID, ApifyError, JobsClient, build_input
from tests.helpers import FakeOpener, example_rows, http_error

RUN_SYNC_PATH = "/v2/actors/flash_scraper~multi-jobboard-scraper/run-sync-get-dataset-items"


def make_client(*answers, **kwargs):
    opener = FakeOpener(*answers)
    sleeps = []
    client = JobsClient(token="test-token", opener=opener, sleep=sleeps.append, **kwargs)
    return client, opener, sleeps


class BuildInputTests(unittest.TestCase):
    def test_only_given_fields_are_sent(self):
        self.assertEqual(build_input("data analyst"), {"searchTerm": "data analyst"})
        self.assertEqual(build_input(), {})

    def test_all_shortcuts_and_extra_fields(self):
        run_input = build_input(
            "data analyst", "Austin, TX", sites=("linkedin", "indeed"), max_results="5",
            requireSalary=True, hoursOld=None,
        )
        self.assertEqual(run_input, {
            "searchTerm": "data analyst",
            "location": "Austin, TX",
            "sites": ["linkedin", "indeed"],
            "maxResults": 5,
            "requireSalary": True,
        })

    def test_single_site_string_becomes_a_list(self):
        self.assertEqual(build_input(sites="glassdoor"), {"sites": ["glassdoor"]})


class TokenTests(unittest.TestCase):
    def test_missing_token_is_a_clear_error(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError) as caught:
                JobsClient()
        self.assertIn("APIFY_TOKEN", str(caught.exception))

    def test_token_comes_from_the_environment(self):
        opener = FakeOpener([])
        with mock.patch.dict(os.environ, {"APIFY_TOKEN": "env-token"}, clear=True):
            JobsClient(opener=opener).run_sync({"searchTerm": "x"})
        self.assertEqual(opener.requests[0].get_header("Authorization"), "Bearer env-token")

    def test_repr_never_shows_the_token(self):
        client = JobsClient(token="secret-value")
        self.assertNotIn("secret-value", repr(client))


class RunSyncTests(unittest.TestCase):
    def test_request_shape(self):
        rows = [{"title": "Data Analyst", "site": "indeed"}]
        client, opener, _ = make_client(rows)
        got = client.run_sync({"searchTerm": "data analyst", "location": "Austin, TX", "maxResults": 5})
        self.assertEqual(got, rows)
        request = opener.requests[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(opener.url().netloc, "api.apify.com")
        self.assertEqual(opener.url().path, RUN_SYNC_PATH)
        self.assertEqual(opener.query(), {"timeout": "280"})
        self.assertEqual(request.get_header("Authorization"), "Bearer test-token")
        self.assertNotIn("test-token", request.full_url)
        self.assertEqual(request.get_header("Content-type"), "application/json; charset=utf-8")
        self.assertEqual(opener.body(), {"searchTerm": "data analyst", "location": "Austin, TX", "maxResults": 5})
        self.assertGreater(opener.timeouts[0], 300)  # the socket outlives Apify's 300 s window

    def test_run_options_go_in_the_query(self):
        client, opener, _ = make_client([])
        client.run_sync({"searchTerm": "x"}, timeout_secs=120, memory_mbytes=1024,
                        max_total_charge_usd=0.5, fields=["title", "company"])
        self.assertEqual(opener.query(), {
            "timeout": "120", "memory": "1024", "maxTotalChargeUsd": "0.5", "fields": "title,company",
        })

    def test_actor_name_with_a_slash_is_accepted(self):
        client, opener, _ = make_client([], actor_id="flash_scraper/multi-jobboard-scraper")
        client.run_sync({"searchTerm": "x"})
        self.assertEqual(opener.url().path, RUN_SYNC_PATH)
        self.assertEqual(ACTOR_ID, "flash_scraper~multi-jobboard-scraper")

    def test_api_error_is_raised_with_its_type(self):
        client, _, _ = make_client(http_error(401, "user-or-token-not-found", "User was not found"))
        with self.assertRaises(ApifyError) as caught:
            client.run_sync({"searchTerm": "x"})
        self.assertEqual(caught.exception.status, 401)
        self.assertEqual(caught.exception.error_type, "user-or-token-not-found")
        self.assertIn("User was not found", str(caught.exception))

    def test_run_sync_timeout_408(self):
        client, _, _ = make_client(http_error(
            408, "run-timeout-exceeded", "Actor run exceeded the timeout of 300 seconds for this API endpoint"))
        with self.assertRaises(ApifyError) as caught:
            client.run_sync({"searchTerm": "x"})
        self.assertEqual(caught.exception.status, 408)

    def test_error_body_that_is_not_json(self):
        client, _, _ = make_client(http_error(502, raw=b"Bad Gateway"))
        with self.assertRaises(ApifyError) as caught:
            client.run_sync({"searchTerm": "x"})
        self.assertEqual(caught.exception.message, "Bad Gateway")

    def test_a_post_is_never_retried(self):
        client, opener, sleeps = make_client(http_error(503, "server-error"), [])
        with self.assertRaises(ApifyError):
            client.run_sync({"searchTerm": "x"})
        self.assertEqual(len(opener.requests), 1)
        self.assertEqual(sleeps, [])

    def test_network_error_on_a_post_is_not_retried(self):
        client, opener, _ = make_client(urllib.error.URLError("connection reset"), [])
        with self.assertRaises(OSError):
            client.run_sync({"searchTerm": "x"})
        self.assertEqual(len(opener.requests), 1)

    def test_a_reply_that_is_not_a_list_is_an_error(self):
        client, _, _ = make_client({"data": {}})
        with self.assertRaises(ApifyError):
            client.run_sync({"searchTerm": "x"})

    def test_search_builds_the_input(self):
        client, opener, _ = make_client([])
        client.search("nurse", "Dallas, TX", sites=["indeed"], max_results=5, requireSalary=True)
        self.assertEqual(opener.body(), {
            "searchTerm": "nurse", "location": "Dallas, TX", "sites": ["indeed"], "maxResults": 5,
            "requireSalary": True,
        })
        self.assertEqual(opener.query(), {"timeout": "280"})


class StartAndPollTests(unittest.TestCase):
    RUN = {"id": "run1", "status": "RUNNING", "defaultDatasetId": "ds1", "defaultKeyValueStoreId": "kv1"}

    def test_start(self):
        client, opener, _ = make_client({"data": self.RUN})
        run = client.start({"searchTerm": "x"}, memory_mbytes=1024, max_total_charge_usd=1)
        self.assertEqual(run["id"], "run1")
        self.assertEqual(opener.url().path, "/v2/actors/flash_scraper~multi-jobboard-scraper/runs")
        self.assertEqual(opener.query(), {"memory": "1024", "maxTotalChargeUsd": "1"})
        self.assertEqual(opener.body(), {"searchTerm": "x"})

    def test_wait_polls_until_the_run_ends(self):
        done = dict(self.RUN, status="SUCCEEDED")
        client, opener, sleeps = make_client({"data": self.RUN}, {"data": done})
        run = client.wait_for_finish("run1")
        self.assertEqual(run["status"], "SUCCEEDED")
        self.assertEqual(len(opener.requests), 2)
        self.assertEqual(opener.url(0).path, "/v2/actor-runs/run1")
        self.assertEqual(opener.query(0), {"waitForFinish": "60"})
        self.assertEqual(sleeps, [])  # the server does the waiting

    def test_wait_gives_back_a_running_run_when_time_is_up(self):
        client, opener, _ = make_client({"data": self.RUN})
        run = client.wait_for_finish("run1", max_wait_secs=0)
        self.assertEqual(run["status"], "RUNNING")
        self.assertEqual(opener.query(), {"waitForFinish": "0"})

    def test_reads_are_retried_on_server_errors_and_network_errors(self):
        done = dict(self.RUN, status="SUCCEEDED")
        client, opener, sleeps = make_client(
            http_error(503, "server-error"), urllib.error.URLError("reset"), {"data": done})
        self.assertEqual(client.wait_for_finish("run1")["status"], "SUCCEEDED")
        self.assertEqual(len(opener.requests), 3)
        self.assertEqual(sleeps, [2.0, 4.0])

    def test_reads_give_up_after_the_retries(self):
        client, opener, _ = make_client(*[http_error(429, "rate-limit-exceeded")] * 4)
        with self.assertRaises(ApifyError) as caught:
            client.wait_for_finish("run1")
        self.assertEqual(caught.exception.status, 429)
        self.assertEqual(len(opener.requests), 4)

    def test_client_errors_are_not_retried(self):
        client, opener, _ = make_client(http_error(404, "record-not-found"), {"data": self.RUN})
        with self.assertRaises(ApifyError):
            client.wait_for_finish("missing")
        self.assertEqual(len(opener.requests), 1)

    def test_dataset_items_are_paged(self):
        rows = [{"n": i} for i in range(5)]
        client, opener, _ = make_client(rows[0:2], rows[2:4], rows[4:5])
        self.assertEqual(client.dataset_items("ds1", page_size=2), rows)
        self.assertEqual([opener.query(i)["offset"] for i in range(3)], ["0", "2", "4"])
        self.assertEqual(opener.url(0).path, "/v2/datasets/ds1/items")

    def test_run_summary(self):
        summary = {"status": "ok", "jobs_per_board": {"indeed": 5}}
        client, opener, _ = make_client(summary)
        self.assertEqual(client.run_summary(self.RUN), summary)
        self.assertEqual(opener.url().path, "/v2/key-value-stores/kv1/records/RUN_SUMMARY")

    def test_run_summary_missing(self):
        client, _, _ = make_client(http_error(404, "record-not-found"))
        self.assertIsNone(client.run_summary(self.RUN))
        self.assertIsNone(client.run_summary({"id": "no-store"}))

    def test_run_starts_waits_and_reads(self):
        done = dict(self.RUN, status="SUCCEEDED", statusMessage="Done — 2 jobs delivered")
        rows = [{"title": "a"}, {"title": "b"}]
        client, opener, _ = make_client({"data": self.RUN}, {"data": done}, rows)
        run, got = client.run({"searchTerm": "x"}, fields=["title"])
        self.assertEqual(run["status"], "SUCCEEDED")
        self.assertEqual(got, rows)
        self.assertEqual([r.get_method() for r in opener.requests], ["POST", "GET", "GET"])
        self.assertEqual(opener.query(2), {"offset": "0", "limit": "1000", "fields": "title"})


class ExampleOutputTests(unittest.TestCase):
    """examples/output.json holds real rows; every row has the same columns in the same order."""

    def test_rows_share_one_column_tuple(self):
        rows = example_rows()
        self.assertTrue(rows)
        first = list(rows[0])
        self.assertEqual(len(first), 65)
        for row in rows:
            self.assertEqual(list(row), first)
        for column in ("title", "company", "location", "job_url", "site", "found_on_sites", "salary_text"):
            self.assertIn(column, first)


if __name__ == "__main__":
    unittest.main()
