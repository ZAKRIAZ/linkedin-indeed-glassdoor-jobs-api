"""A small, dependency-free client for the Job Board Scraper actor on Apify.

The actor (https://apify.com/flash_scraper/multi-jobboard-scraper) searches LinkedIn, Indeed and
Glassdoor (plus opt-in keyless boards) and returns one deduplicated row per job. Every run executes
in YOUR Apify account and is billed to it. This module only sends HTTPS requests to the Apify API
(https://docs.apify.com/api/v2) with the token you give it; it stores nothing.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

__all__ = [
    "ACTOR_ID",
    "API_BASE",
    "TOKEN_ENV",
    "RUN_SYNC_TIMEOUT_SECS",
    "ApifyError",
    "JobsClient",
    "build_input",
]

#: The actor this client calls, as ``username~actor-name``.
ACTOR_ID = "flash_scraper~multi-jobboard-scraper"
#: Base URL of the Apify API, version 2.
API_BASE = "https://api.apify.com/v2"
#: Environment variable the token is read from when none is passed in.
TOKEN_ENV = "APIFY_TOKEN"
#: Apify's run-sync endpoints answer HTTP 408 once a run passes 300 s. The actor's README
#: recommends ``timeout=280`` so the run stops waiting on a slow board in time and still
#: delivers what the other boards returned.
RUN_SYNC_TIMEOUT_SECS = 280
#: Statuses after which a run no longer changes.
TERMINAL_STATUSES = frozenset({"SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"})

USER_AGENT = "linkedin-indeed-glassdoor-jobs-api/0.1.0 (Python urllib)"

Row = Dict[str, Any]


class ApifyError(Exception):
    """The Apify API answered with an error status (bad token, no credit left, HTTP 408, ...)."""

    def __init__(self, status: Optional[int], error_type: Optional[str], message: str):
        self.status = status
        self.error_type = error_type
        self.message = message
        label = " ".join(part for part in (f"HTTP {status}" if status else "", error_type or "") if part)
        super().__init__(f"{label}: {message}" if label else message)


def build_input(
    search_term: Optional[str] = None,
    location: Optional[str] = None,
    *,
    sites: Optional[Iterable[str]] = None,
    max_results: Optional[int] = None,
    **fields: Any,
) -> Dict[str, Any]:
    """Build a run input for the actor.

    Only what you pass is sent; every field you leave out keeps the actor's own default (for
    example ``maxResults`` 20 per board). ``fields`` takes any other input field by its actor
    name, e.g. ``requireSalary=True`` or ``excludeTitleKeywords=["senior"]``. ``None`` values
    are dropped.
    """
    run_input: Dict[str, Any] = {}
    if search_term is not None:
        run_input["searchTerm"] = search_term
    if location is not None:
        run_input["location"] = location
    if sites is not None:
        run_input["sites"] = [sites] if isinstance(sites, str) else list(sites)
    if max_results is not None:
        run_input["maxResults"] = int(max_results)
    run_input.update({name: value for name, value in fields.items() if value is not None})
    return run_input


def _query_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return ",".join(str(v) for v in value)
    return str(value)


def _parse_error(body: bytes) -> Tuple[Optional[str], str]:
    """Return (type, message) from an Apify error body; fall back to the raw text."""
    text = body.decode("utf-8", "replace").strip()
    try:
        error = json.loads(text).get("error") or {}
        return error.get("type"), error.get("message") or text[:300]
    except (ValueError, AttributeError):
        return None, text[:300] or "no response body"


class JobsClient:
    """Run the Job Board Scraper actor and read its rows.

    >>> client = JobsClient()                     # token from the APIFY_TOKEN env var
    >>> rows = client.search("data analyst", "Austin, TX", max_results=5)

    ``run_sync`` / ``search`` wait for the rows in one HTTP request (runs up to ~280 s).
    ``run`` starts the run, polls it and then reads the dataset: use it for bigger searches.
    A POST that starts a run is never retried, so the client never starts a run twice.
    """

    def __init__(
        self,
        token: Optional[str] = None,
        *,
        actor_id: str = ACTOR_ID,
        api_base: Optional[str] = None,
        http_timeout: float = 330.0,
        retries: int = 3,
        opener: Optional[Callable[..., Any]] = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        token = (token or os.environ.get(TOKEN_ENV, "")).strip()
        if not token:
            raise ValueError(
                f"No Apify API token. Set the {TOKEN_ENV} environment variable to the token from "
                "Apify Console > Settings > API & Integrations (https://console.apify.com/settings/integrations)."
            )
        self._token = token
        self.actor_id = actor_id.strip().replace("/", "~")
        self.api_base = (api_base or API_BASE).rstrip("/")
        self.http_timeout = http_timeout
        self.retries = max(0, int(retries))
        self._open = opener or urllib.request.urlopen
        self._sleep = sleep

    def __repr__(self) -> str:  # never show the token
        return f"JobsClient(actor_id={self.actor_id!r}, api_base={self.api_base!r})"

    # ------------------------------------------------------------------ HTTP
    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        body: Any = None,
        timeout: Optional[float] = None,
    ) -> Any:
        url = self.api_base + path
        query = {k: _query_value(v) for k, v in (params or {}).items() if v is not None}
        if query:
            url += "?" + urllib.parse.urlencode(query)
        headers = {
            # The token travels in a header, never in the URL (URLs end up in logs).
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        # Only reads are retried. A POST starts a run (and costs money): it is sent exactly once.
        attempts = 1 + (self.retries if method == "GET" else 0)
        for attempt in range(1, attempts + 1):
            request = urllib.request.Request(url, data=data, method=method, headers=headers)
            try:
                with self._open(request, timeout=timeout or self.http_timeout) as response:
                    raw = response.read()
                return json.loads(raw.decode("utf-8")) if raw.strip() else None
            except urllib.error.HTTPError as exc:
                try:
                    body = exc.read() or b""
                except Exception:  # an error response without a readable body
                    body = b""
                error_type, message = _parse_error(body)
                exc.close()
                retryable = exc.code == 429 or exc.code >= 500
                if retryable and attempt < attempts:
                    self._sleep(2.0 * attempt)
                    continue
                raise ApifyError(exc.code, error_type, message) from None
            except (urllib.error.URLError, OSError):
                if attempt < attempts:
                    self._sleep(2.0 * attempt)
                    continue
                raise
        raise AssertionError("unreachable")  # pragma: no cover

    # ------------------------------------------------------- one-request mode
    def run_sync(
        self,
        run_input: Optional[Dict[str, Any]] = None,
        *,
        timeout_secs: Optional[int] = RUN_SYNC_TIMEOUT_SECS,
        memory_mbytes: Optional[int] = None,
        max_total_charge_usd: Optional[float] = None,
        fields: Optional[Iterable[str]] = None,
        build: Optional[str] = None,
    ) -> List[Row]:
        """Run the actor and return its rows in ONE request.

        Calls ``POST /v2/actors/{actor}/run-sync-get-dataset-items``. Apify holds that request open
        for at most 300 s, so the run's own timeout defaults to 280 s. ``fields`` limits the
        columns returned (every row has the same 65 columns by default).
        """
        params = {
            "timeout": timeout_secs,
            "memory": memory_mbytes,
            "maxTotalChargeUsd": max_total_charge_usd,
            "build": build,
            "fields": list(fields) if fields else None,
        }
        rows = self._request(
            "POST",
            f"/actors/{self.actor_id}/run-sync-get-dataset-items",
            params=params,
            body=run_input or {},
        )
        if not isinstance(rows, list):
            raise ApifyError(None, "unexpected-response", "expected a JSON array of rows")
        return rows

    def search(
        self,
        search_term: str,
        location: Optional[str] = None,
        *,
        sites: Optional[Iterable[str]] = None,
        max_results: Optional[int] = None,
        timeout_secs: Optional[int] = RUN_SYNC_TIMEOUT_SECS,
        max_total_charge_usd: Optional[float] = None,
        **fields: Any,
    ) -> List[Row]:
        """Search the boards and return the rows (run-sync). Extra actor fields go in ``fields``."""
        run_input = build_input(search_term, location, sites=sites, max_results=max_results, **fields)
        return self.run_sync(
            run_input, timeout_secs=timeout_secs, max_total_charge_usd=max_total_charge_usd
        )

    # ------------------------------------------------------ start-and-poll mode
    def start(
        self,
        run_input: Optional[Dict[str, Any]] = None,
        *,
        timeout_secs: Optional[int] = None,
        memory_mbytes: Optional[int] = None,
        max_total_charge_usd: Optional[float] = None,
        build: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Start a run (``POST /v2/actors/{actor}/runs``) and return the run object at once."""
        params = {
            "timeout": timeout_secs,
            "memory": memory_mbytes,
            "maxTotalChargeUsd": max_total_charge_usd,
            "build": build,
        }
        reply = self._request("POST", f"/actors/{self.actor_id}/runs", params=params, body=run_input or {})
        return reply["data"]

    def wait_for_finish(self, run_id: str, *, max_wait_secs: Optional[float] = None) -> Dict[str, Any]:
        """Poll ``GET /v2/actor-runs/{id}`` (60 s server-side waits) until the run has ended.

        With ``max_wait_secs`` it returns the run as it is when that time is up, still running.
        """
        deadline = None if max_wait_secs is None else time.monotonic() + max_wait_secs
        while True:
            wait = 60
            if deadline is not None:
                wait = int(max(0, min(60, deadline - time.monotonic())))
            run = self._request("GET", f"/actor-runs/{run_id}", params={"waitForFinish": wait})["data"]
            if run.get("status") in TERMINAL_STATUSES:
                return run
            if deadline is not None and time.monotonic() >= deadline:
                return run

    def dataset_items(
        self,
        dataset_id: str,
        *,
        fields: Optional[Iterable[str]] = None,
        page_size: int = 1000,
    ) -> List[Row]:
        """Read every row of a dataset, ``page_size`` rows per request."""
        rows: List[Row] = []
        offset = 0
        while True:
            page = self._request(
                "GET",
                f"/datasets/{dataset_id}/items",
                params={
                    "offset": offset,
                    "limit": page_size,
                    "fields": list(fields) if fields else None,
                },
            )
            rows.extend(page)
            if len(page) < page_size:
                return rows
            offset += len(page)

    def run_summary(self, run: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """The run's ``RUN_SUMMARY`` record (rows per board, why a board returned nothing), if any."""
        store_id = run.get("defaultKeyValueStoreId")
        if not store_id:
            return None
        try:
            return self._request("GET", f"/key-value-stores/{store_id}/records/RUN_SUMMARY")
        except ApifyError as exc:
            if exc.status == 404:
                return None
            raise

    def run(
        self,
        run_input: Optional[Dict[str, Any]] = None,
        *,
        timeout_secs: Optional[int] = None,
        memory_mbytes: Optional[int] = None,
        max_total_charge_usd: Optional[float] = None,
        build: Optional[str] = None,
        max_wait_secs: Optional[float] = None,
        fields: Optional[Iterable[str]] = None,
    ) -> Tuple[Dict[str, Any], List[Row]]:
        """Start a run, wait for it, then read its rows. Returns ``(run, rows)``.

        No 300 s limit here: ``timeout_secs`` defaults to the actor's own run timeout. Check
        ``run["status"]`` and ``run["statusMessage"]``: the status message names any board that
        was blocked or cut short.
        """
        started = self.start(
            run_input,
            timeout_secs=timeout_secs,
            memory_mbytes=memory_mbytes,
            max_total_charge_usd=max_total_charge_usd,
            build=build,
        )
        finished = self.wait_for_finish(started["id"], max_wait_secs=max_wait_secs)
        rows = self.dataset_items(finished["defaultDatasetId"], fields=fields)
        return finished, rows
