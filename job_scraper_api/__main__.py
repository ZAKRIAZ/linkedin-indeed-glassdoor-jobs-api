"""Allow ``python -m job_scraper_api``."""
from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
