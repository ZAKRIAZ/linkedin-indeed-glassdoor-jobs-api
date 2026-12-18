# Job Scraper API for LinkedIn, Indeed and Glassdoor

**A jobs API for LinkedIn, Indeed and Glassdoor: send a job title and a location, get back one deduplicated JSON row per job.** It is a hosted job board scraper and, for those three boards, a ready-made JobSpy API: the open-source [JobSpy](https://github.com/speedyapply/JobSpy) engine runs on Apify for you, so there are no proxies, logins or servers to look after.

> **What this repository is.** A small Python client, a command-line tool and examples for the
> [Job Scraper API: LinkedIn Jobs, Indeed Jobs, Glassdoor Jobs](https://apify.com/flash_scraper/multi-jobboard-scraper) actor on Apify, which we
> (Flash Scrape) publish. Every call runs that actor **in your own Apify account, with your own Apify API
> token**, and **Apify bills that account**: from **$5.00 per 1,000 jobs on the Free plan** (read 2026-12-18)
> ([pricing](#pricing)). The code in this repo talks only to the Apify API and keeps no data of its own.

- **One row per job, across boards.** Copies of a job found on LinkedIn, Indeed and Glassdoor in the same search are merged into one row (matched on title and company) and billed once; `found_on_sites` lists every board it came from.
- **The same 65 columns on every row** (68 with `findCompanyEmails`): title, company, location, `job_url`, posting date, salary (min, max, currency, interval, plus yearly-normalized columns), company size, rating, website and more. A value a board did not publish is `null` (the readable `salary_text` is an empty string instead).
- **More than three boards**: seven remote-only boards, DevITjobs US/UK, Naukri, BDJobs and company careers pages on Greenhouse, Lever, Ashby, Recruitee, BambooHR, Workable and Workday ([boards](#boards)).
- **Schedules that only deliver new jobs** (`onlyNewJobs`), with an optional Slack, Discord or webhook digest.

## Quick start (Python)

```bash
pip install "apify-client>=3"          # the official Apify client; version 3 needs Python 3.11+
export APIFY_TOKEN="<your Apify API token>"   # Apify Console > Settings > API & Integrations
```

```python
import os
from apify_client import ApifyClient

client = ApifyClient(os.environ["APIFY_TOKEN"])
run = client.actor("flash_scraper/multi-jobboard-scraper").call(
    run_input={"searchTerm": "data analyst", "location": "Austin, TX", "maxResults": 5}
)
for job in client.dataset(run.default_dataset_id).iterate_items():
    print(job["site"], "|", job["title"], "|", job["company"], "|", job["salary_text"])
```

`maxResults` is per board, so this asks LinkedIn, Indeed and Glassdoor for up to 5 jobs each: at most 15 rows, which is at most $0.075 plus the $0.00005 run start at the Free-plan rate. The same script is in [examples/quickstart.py](examples/quickstart.py). On Python 3.9 or 3.10, use the dependency-free client in this repo instead ([below](#the-client-and-cli-in-this-repo)).

## Quick start (curl, one request)

`run-sync-get-dataset-items` starts the run, waits for it and returns the rows in the same HTTP response:

```bash
curl -X POST "https://api.apify.com/v2/actors/flash_scraper~multi-jobboard-scraper/run-sync-get-dataset-items?timeout=280" \
  -H "Authorization: Bearer $APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"searchTerm": "data analyst", "location": "Austin, TX", "maxResults": 5}'
```

Apify holds this request open for at most 300 seconds and answers HTTP 408 after that, so keep `timeout=280`, as the actor's README recommends: the run then stops waiting on a slow board in time and delivers what the boards returned by then. For bigger searches, start the run and poll it instead (`--async` below). Endpoint reference: [Run Actor synchronously and get dataset items](https://docs.apify.com/api/v2/actor-run-sync-get-dataset-items-post).

## The client and CLI in this repo

Python 3.9+, standard library only. From a clone of this repository:

```bash
export APIFY_TOKEN="<your Apify API token>"
python -m job_scraper_api "data analyst" --location "Austin, TX" --max-results 5 -o jobs.json
python -m job_scraper_api "nurse" -l "Dallas, TX" --require-salary --format csv -o jobs.csv
python -m job_scraper_api "python developer" --remote --sites remotive remoteok himalayas
python -m job_scraper_api --help
```

- Rows go to stdout or `-o FILE` as `json`, `jsonl` or `csv`; a per-board count goes to stderr (`13 rows (indeed 5, linkedin 5, glassdoor 3)`).
- By default it makes one `run-sync` request with `timeout=280`. `--async` starts the run and polls it instead (no 300-second limit) and prints the run's status message and per-board summary.
- `--set FIELD=VALUE` passes any other actor input, e.g. `--set excludeTitleKeywords='["senior"]'`; `--input FILE` loads a whole input object.
- `--max-charge-usd 0.50` caps what one run may charge your account (Apify's `maxTotalChargeUsd`).
- `--dry-run` prints the exact request and sends nothing.
- The token is read from `APIFY_TOKEN` and sent in an `Authorization` header, never in a URL. A POST that starts a run is never retried, so a network error cannot start (and bill) a second run.

As a library:

```python
from job_scraper_api import JobsClient

client = JobsClient()  # reads APIFY_TOKEN
rows = client.search("data analyst", "Austin, TX", max_results=5, requireSalary=True)

run, rows = client.run({"searchTerm": "nurse", "location": "Dallas, TX", "maxResults": 100})
print(run["status"], run["statusMessage"])
summary = client.run_summary(run) or {}
print(summary.get("jobs_per_board"))  # rows per board, e.g. {"indeed": 5, "linkedin": 5, "glassdoor": 3}
```

`pip install .` in the clone also adds a `job-scraper-api` command. Tests: `python -m unittest` (all HTTP is mocked; no test calls Apify).

## Inputs

The actor takes 47 input fields; these are the ones most searches use. Defaults are the actor's own, from its input schema on 2026-12-04. All of them: the [Input tab](https://apify.com/flash_scraper/multi-jobboard-scraper/input-schema).

| Field | Type | Default | What it does |
|---|---|---|---|
| `searchTerm` | string | `"software engineer"` | Job title or keywords, sent to every board. |
| `searchTerms` | array | `[]` | Up to 5 searches in one run, merged and deduplicated; overrides `searchTerm`. |
| `location` | string | none | City, state or country, e.g. `"Austin, TX"`. Empty: Indeed (and Glassdoor where supported) search the whole `countryIndeed` country, the other boards anywhere. |
| `locations` | array | `[]` | Several places; every term runs against every place (up to 10 places and 50 term × place searches). |
| `sites` | array | `["linkedin", "indeed", "glassdoor", "muse"]` | Boards to search ([boards](#boards)). `muse` is accepted but never searched or billed. |
| `maxResults` | integer | `20` | Jobs asked from each board per search, 1 to 500. |
| `isRemote` | boolean | `false` | Remote jobs only. With `sites` left out it also adds the seven remote-only boards. |
| `hoursOld` | integer | none | Only postings from the last N hours (filtered by the boards). |
| `maxAgeDays` | integer | none | Drop postings older than N days, on every board. |
| `jobType` | string | `""` | `fulltime`, `parttime`, `internship` or `contract`. |
| `requireSalary` | boolean | `false` | Keep only rows with a salary figure. |
| `excludeTitleKeywords` / `requireTitleKeywords` | array | `[]` | Drop titles containing any of these words / keep only titles containing one of them. |
| `excludeCompanies` / `targetCompanies` | array | `[]` | Drop these employers / keep only these employers. |
| `onlyNewJobs` | boolean | `false` | For schedules: deliver and bill only postings not in this search's memory of earlier deliveries (kept in your own Apify account). |
| `webhookUrl` | string | none | POST a digest to Slack, Discord or any URL when a run delivers rows. |
| `atsCompanies` | array | none | Company careers boards to read directly, up to 200 companies a run. |
| `searchUrls` | array | `[]` | Paste LinkedIn, Indeed or Glassdoor search URLs instead of a term and location. |
| `countryIndeed` | string | `"usa"` | Country site for Indeed and Glassdoor, e.g. `uk`. |
| `linkedinFetchDescription` | boolean | `true` | Opens each LinkedIn job page for the description, job type and level; off is faster, same price. |
| `proxyConfiguration` | object | `{"useApifyProxy": true}` | Apify's datacenter proxy. The price per row does not depend on the proxy. |

Rows removed by `isRemote`, `jobType`, `maxAgeDays`, `requireSalary` or the title and company filters are dropped before billing, so they cost nothing.

The actor also reads JobSpy's own parameter names (`search_term`, `site_name`, `results_wanted` per board, `hours_old`, `is_remote`, `job_type`, `country_indeed`, `location`, `distance` and the rest), except `proxies` and `verbose`.

## Boards

Board status as stated in the actor's README on 2026-12-04:

| Boards | How to turn them on | Notes |
|---|---|---|
| LinkedIn, Indeed, Glassdoor | default | Read logged out through JobSpy. Glassdoor blocks some runs entirely (HTTP 403, upstream); that board then bills nothing. |
| Remotive, Jobicy, Himalayas, HN "Who is hiring?", Remote OK, We Work Remotely, Working Nomads | add them to `sites`, or set `isRemote: true` and leave `sites` out | Remote jobs only. See the licensing notes under [Limits](#limits). |
| DevITjobs US, DevITjobs UK | `devitjobs_us`, `devitjobs_uk` in `sites` | Tech jobs; DevITjobs US carries a salary on nearly every row. |
| Naukri (India), BDJobs (Bangladesh) | `naukri`, `bdjobs` in `sites` | Searched only for a place in that country; any other location bills nothing on that board. |
| Company careers boards | `atsCompanies` | Greenhouse, Lever, Ashby, Recruitee, BambooHR, Workable and Workday. |
| Google Jobs, ZipRecruiter, Bayt | still selectable | Blocked at the source today: they return nothing and bill nothing. |
| The Muse | still accepted | Closed its public jobs API in November 2026: never searched, never billed. |

## Example output

A real row from a test run on 2026-12-04 of the input in [examples/input.json](examples/input.json) (`data analyst`, `Austin, TX`, 5 per board), fetched with this repo's client through `run-sync` against a private test copy of the actor built from the same source as its live build. Selected columns; the full row has 65:

```json
{
  "id": "gd-1010316364465",
  "title": "Americas Logistics - Distribution Center (DC) Data Operations Analyst",
  "company": "Apple",
  "location": "Austin, TX",
  "job_url": "https://www.glassdoor.com/job-listing/j?jl=1010316364465",
  "site": "glassdoor",
  "job_type": "fulltime",
  "is_remote": false,
  "date_posted": "2026-11-04",
  "salary_min": 92481,
  "salary_max": 148193,
  "salary_currency": "USD",
  "salary_interval": "yearly",
  "salary_min_annual": 92481,
  "salary_max_annual": 148193,
  "salary_text": "$92,481–$148,193 / year",
  "salary_is_estimate": true,
  "company_industry": "Computer Hardware Development",
  "company_url_direct": "https://www.apple.com",
  "company_num_employees": "10000+ Employees",
  "company_revenue": "$10+ billion (USD)",
  "company_rating": 4.1,
  "found_on_sites": "glassdoor",
  "duplicate_count": 1,
  "matched_search_term": "data analyst",
  "scraped_at": "2026-12-04T16:27:36.518431+00:00"
}
```

That run returned 15 listings and delivered 13 rows (LinkedIn 5, Indeed 5, Glassdoor 3): two Glassdoor jobs were the same jobs as Indeed rows, so each pair became one row with `"found_on_sites": "glassdoor, indeed"` and `"duplicate_count": 2`, and one of those rows had its empty cells (salary, rating, company size, website) filled from its Glassdoor copy. 8 of the 13 rows carried a salary.

All 13 rows, with long descriptions shortened and personal details removed ([what was changed](examples/README.md)): [examples/output.json](examples/output.json).

## Pricing

Pay per event, charged by Apify to the account whose token starts the run. These are the live prices, read 2026-12-18 from the public Apify Store API, as the actor's [Pricing tab](https://apify.com/flash_scraper/multi-jobboard-scraper/pricing) shows them per Apify plan; that tab is always authoritative, and the plans themselves are described at [apify.com/pricing](https://apify.com/pricing).

| Apify plan | Per job delivered | Per 1,000 jobs |
|---|---|---|
| Free | $0.005 | $5.00 |
| Starter | $0.005 | $5.00 |
| Scale | $0.00475 | $4.75 |
| Business | $0.004 | $4.00 |

Each run also has an Actor start event of $0.00005 (one per GB of memory; the default 1 GB is one event). Platform usage is included in these prices.

- A job found on several boards in one search becomes one row and is billed once.
- Rows removed by a filter are never billed, and a board that returns nothing bills nothing.
- A run that fails or delivers nothing bills only the start event.
- With a maximum total charge set (`maxTotalChargeUsd`, or `--max-charge-usd` in the CLI), the actor delivers as many rows as the budget allows and says so in its status.

## Limits

- **Public listings only.** The actor never logs in and never applies to jobs, so nothing behind a login wall is reachable. It is not an archive: every run reads the boards' current listings.
- **Glassdoor is intermittent.** It blocks some runs entirely (HTTP 403, upstream) and comes back on its own; the missing board bills nothing.
- **Blocked or closed boards:** Google Jobs, ZipRecruiter and Bayt are blocked at the source, and The Muse closed its public API in November 2026.
- **Empty cells are normal.** Boards publish different fields, so many columns are `null` on some boards (company size and revenue come mostly from Indeed and Glassdoor; LinkedIn rows carry a salary less often than Glassdoor rows).
- **Deduplication matches title plus a normalized company name.** When two boards name the employer differently, the same posting stays two rows and bills twice: in both of our 2026-12-04 test runs one posting came back as "State of Texas" on Indeed and "Texas Workforce Commission" on Glassdoor. Within one board, two rows merge only when they are the same listing.
- **Run time varies with the boards.** Two runs of the example input on 2026-12-04 took 36 s and 144 s (in the second, Indeed took about 140 s to answer). `run-sync` requests end at 300 s with HTTP 408: keep `timeout=280`, or use the async mode for big searches.
- **Caps:** `maxResults` up to 500 per board per search, `searchTerms` up to 5, `locations` up to 10 and 50 term × place searches, `atsCompanies` up to 200.
- **Filters are best-effort where boards are vague.** LinkedIn's guest search ignores its own remote and job-type filters, so the actor drops contradicting rows itself, before billing. `experienceLevel` keeps a job whose level it cannot determine.
- **`onlyNewJobs` remembers postings by URL.** A job re-listed under a new URL or found on another board can be delivered, and billed, again.
- **Licensing passes through for the keyless boards.** Remotive rows must not be re-posted on other job boards; Remote OK rows need a visible, dofollow link back that names Remote OK; Jobicy needs credit and the original apply links; Himalayas needs a link back. Details: the actor README's licensing table.

## FAQ

### Is there a JobSpy API I can call without hosting JobSpy?

Yes. This actor runs the open-source JobSpy engine for LinkedIn, Indeed and Glassdoor on Apify, with proxies already set up, and you call it over HTTPS with your Apify token. It also reads JobSpy's parameter names, so `{"search_term": "nurse", "site_name": ["indeed"], "results_wanted": 5, "location": "Dallas, TX"}` works as input. It is not the JobSpy project itself.

### How much does it cost to scrape 1,000 jobs from LinkedIn, Indeed and Glassdoor?

$5.00 per 1,000 delivered jobs on Apify's Free plan ($0.005 each) and $4.00 to $5.00 on paid plans, plus $0.00005 per run start. A job merged across boards bills once, filtered rows bill nothing, and a run that delivers nothing bills only the start. Apify charges your own account; the Free plan's $5 of monthly credit covers just under 1,000 jobs at that rate.

### Do I need a LinkedIn, Indeed or Glassdoor API key or login?

No. The actor reads public job listings without logging in, so you need no account or key on any board. You need an Apify account and its API token: the token starts the runs, and the same account is billed for them. This repo's client reads the token from the `APIFY_TOKEN` environment variable.

### Will I pay twice for a job posted on LinkedIn, Indeed and Glassdoor?

Not within one search. Copies of the same job on several boards are merged into one row before billing, and `found_on_sites` lists every board it was found on. Copies are matched on title plus a normalized company name, so a copy listed under a different employer name stays a separate row (see [Limits](#limits)).

### How do I get only new job postings every day?

Set `onlyNewJobs: true`, optionally add a Slack, Discord or other `webhookUrl`, and schedule the actor daily in Apify Console (or run `python -m job_scraper_api "data analyst" -l "Austin, TX" --only-new` from your own cron). Each run delivers and bills only postings not in that search's memory of earlier deliveries, which lives in your own Apify account and forgets postings that no delivering run has found in 90 days. A run with nothing new delivers no rows and bills only the $0.00005 start. A job re-listed under a new URL, or found on another board, can be delivered and billed again.

### How many jobs can one call return, and how fast is it?

Up to 500 per board per search (`maxResults`), and up to 5 search terms and 10 locations per run. Our two runs of the example input (5 per board, three boards) on 2026-12-04 took 36 s and 144 s. For searches that may pass 280 s, use the async mode instead of `run-sync`.

## More ways to call it

- **n8n (no code, on a schedule):** import the ready-made workflow in [`n8n/`](n8n/): it runs the actor and writes new rows to Google Sheets ([setup](n8n/README.md)).
- **Other languages and no-code tools:** the actor's [API tab](https://apify.com/flash_scraper/multi-jobboard-scraper/api) has ready-made code, and n8n, Make and Zapier run it through their Apify integrations; the input is the same JSON.
- **AI agents (MCP):** point an MCP client at `https://mcp.apify.com?tools=flash_scraper/multi-jobboard-scraper` and the actor appears as a tool that takes this input.
- **Per-run diagnostics:** a run that ends normally with rows writes a `RUN_SUMMARY` record (rows per board, and why a board returned nothing) to its key-value store; `JobsClient.run_summary(run)` reads it.

## Links

- Actor page: <https://apify.com/flash_scraper/multi-jobboard-scraper>
- Pricing: <https://apify.com/flash_scraper/multi-jobboard-scraper/pricing>
- All input fields: <https://apify.com/flash_scraper/multi-jobboard-scraper/input-schema>
- Apify API: <https://docs.apify.com/api/v2>
- JobSpy (the open-source library used for LinkedIn, Indeed and Glassdoor): <https://github.com/speedyapply/JobSpy>

## Guides

- [LinkedIn, Indeed and Glassdoor Jobs in One CSV or API](https://zakriaz.github.io/flash-scrape-blog/linkedin-indeed-glassdoor-jobs-one-csv/): one deduplicated table of LinkedIn, Indeed and Glassdoor jobs, by CSV, API or MCP.
- [Best Job Scraping APIs on Apify in 2026, Compared](https://zakriaz.github.io/flash-scrape-blog/best-job-scraping-apis-apify-2026/): a dated comparison of job scraping APIs on the Apify Store.

## License and disclaimer

The code in this repository is MIT-licensed ([LICENSE](LICENSE)). The sample rows in `examples/` are public job postings, included only to show the output format; the license does not cover them. LinkedIn, Indeed and Glassdoor are trademarks of their owners, and this project is not affiliated with or endorsed by them or by the JobSpy project. You are responsible for using the data in line with the laws and site terms that apply to you.
