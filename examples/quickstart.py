"""Quick start with the official Apify client: pip install apify-client, then set APIFY_TOKEN."""
import os

from apify_client import ApifyClient

client = ApifyClient(os.environ["APIFY_TOKEN"])
run = client.actor("flash_scraper/multi-jobboard-scraper").call(
    run_input={"searchTerm": "data analyst", "location": "Austin, TX", "maxResults": 5}
)
for job in client.dataset(run.default_dataset_id).iterate_items():
    print(job["site"], "|", job["title"], "|", job["company"], "|", job["salary_text"])
