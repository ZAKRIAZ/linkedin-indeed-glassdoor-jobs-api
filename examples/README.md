# Examples

| File | What it is |
|---|---|
| [input.json](input.json) | The run input used for the sample: `data analyst` in `Austin, TX`, 5 jobs per board. |
| [output.json](output.json) | The rows that run returned (13), all 65 columns of each, in the order they arrived. |
| [quickstart.py](quickstart.py) | The README's quick start with the official `apify-client` (version 3, Python 3.11+). |

## Where output.json comes from

It was fetched on 2026-12-04 by this repository's client, with the same request this command sends:

```bash
python -m job_scraper_api "data analyst" --location "Austin, TX" --max-results 5 --memory 1024 -o output.json
```

that is, one `run-sync` call with `timeout=280` and 1024 MB, but pointed at a private test copy of the
actor built from the same source as the live
[Job Board Scraper](https://apify.com/flash_scraper/multi-jobboard-scraper) build. It took 144 s and returned
15 listings, delivered as 13 rows: LinkedIn 5, Indeed 5 and Glassdoor 3, because two Glassdoor jobs were the
same jobs as Indeed rows and were merged into them (those two rows show
`"found_on_sites": "glassdoor, indeed"`).

## What was changed before publishing

The rows are real; only these edits were made, so the sample carries no personal details:

- `description` cut to about 300 characters and `company_description` to about 200, each ending in `[…]`.
- `company_ceo` set to `null` on the three rows that named a person.
- `street_address` and `postal_code` set to `null` on one row (the "Paywall Bypass" listing), whose
  employer published no company details, so the address could not be confirmed as a business address.
- Email addresses: the one present (`usaccommodations@gf.com`) is an employer's role address and was kept.

Every other value is exactly what the actor returned, including oddities that come from the boards
themselves, such as an Indeed `date_posted` of `2016-06-15` on a listing Indeed first saw on `2026-02-26`.

The rows are public job postings from LinkedIn, Indeed and Glassdoor, included only to show the output
format. The repository's MIT license covers its code, not this data.
