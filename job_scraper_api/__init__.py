"""Job scraper API client: LinkedIn, Indeed and Glassdoor jobs through the Job Board Scraper actor on Apify.

Runs execute in your own Apify account (token from the APIFY_TOKEN environment variable) and are
billed there. Actor page: https://apify.com/flash_scraper/multi-jobboard-scraper
"""
from .client import (
    ACTOR_ID,
    API_BASE,
    RUN_SYNC_TIMEOUT_SECS,
    TOKEN_ENV,
    ApifyError,
    JobsClient,
    build_input,
)

__version__ = "0.1.0"

__all__ = [
    "ACTOR_ID",
    "API_BASE",
    "RUN_SYNC_TIMEOUT_SECS",
    "TOKEN_ENV",
    "ApifyError",
    "JobsClient",
    "build_input",
    "__version__",
]
