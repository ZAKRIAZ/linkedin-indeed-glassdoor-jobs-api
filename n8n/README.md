# n8n workflow: new LinkedIn, Indeed and Glassdoor jobs to Google Sheets, every day

A ready-to-import [n8n](https://n8n.io) workflow that runs [Job Board Scraper](https://apify.com/flash_scraper/multi-jobboard-scraper) on a schedule and keeps the results in a Google Sheet.

**Import:** in n8n, open *Workflows → Import from File* and pick [`daily_new_jobs_to_google_sheets.json`](daily_new_jobs_to_google_sheets.json), or copy the file's contents and paste them onto the canvas.

## Quick overview
For job seekers and recruiters: every day, this workflow runs the Job Board Scraper Actor on Apify to search LinkedIn, Indeed and Glassdoor for one role in one place, then adds the postings this search has not delivered before to a Google Sheet, one row per job link.

## How it works
1. A Schedule Trigger starts the workflow every day at 08:00. The Set job search settings node holds the search term, the location, the job boards, the number of jobs to read per board and the posting window in hours.
2. An HTTP Request node runs the Job Board Scraper Actor through Apify's run-sync-get-dataset-items endpoint and waits for its rows. The run is capped at 4 minutes. The Actor asks each board for postings from the last hoursOld hours (24 by default) and merges a role that several boards list into one row. With onlyNewJobs on, it drops jobs this search has already delivered, before billing.
3. A Set node maps each job to 12 columns: Job URL, Title, Company, Location, Board (the board the link opens), Listed on (every board that listed the role in that run), Posted, Salary, Job type, Remote, Description excerpt (the first 300 characters) and Delivered on.
4. The Google Sheets node appends new job links to the Jobs tab and updates rows whose link is already there. Columns you add to the right of these 12 are left untouched.
5. A day with nothing new returns no rows, so nothing is written. If Apify answers with an error, the workflow stops with Apify's message and the steps to recover.

## Setup
1. Create a free Apify account. Under Settings > API & Integrations, create a personal API token and copy it. Apify shows it only once.
2. In n8n, create a Header Auth credential with Name `Authorization` and Value `Bearer <your token>`. Select it in the "Get new jobs from Apify" node.
3. In your spreadsheet, add a tab named Jobs and type these 12 column names into row 1: Job URL, Title, Company, Location, Board, Listed on, Posted, Salary, Job type, Remote, Description excerpt, Delivered on. Put any columns of your own to the right of them. Then open the "Add or update jobs in Google Sheets" node, connect your Google account and pick the spreadsheet. Picking a spreadsheet clears the node's tab, column and option settings, so set Sheet to Jobs, Mapping Column Mode to Map Automatically and Column to match on to Job URL, then add the option Cell Format: Let n8n format, which writes the job text exactly as delivered.
4. In "Set job search settings", fill in searchTerm (required), location (US cities as City, ST, for example Austin, TX; leave it empty to search without a place), sites (comma-separated: linkedin, indeed, glassdoor), maxResults (jobs read per board, 1-20) and hoursOld (the posting window in hours; 24 suits a daily run).
5. Click Execute workflow once. This is a real Apify run: it is billed, and the search memory starts with the jobs it delivers. A first run delivers every job it finds, up to 60 with the defaults. Check the rows in the sheet, then publish the workflow so the schedule runs.

## Requirements
- An Apify account (the free plan works) and a personal API token.
- A Google account with a Google Sheets spreadsheet.
- The Job Board Scraper uses pay-per-event pricing: $0.005 per job delivered on the Free and Starter plans, $0.00475 on Scale and $0.004 on Business and higher, plus $0.00005 per run start. Apify platform usage is not charged on top. With the defaults a run delivers at most 60 jobs ($0.30 on the Free plan), and a day with nothing new costs $0.00005. This is the pricing read on 2026-12-01; the Actor's Store page is authoritative.

## Customization
- Change the hour in the Schedule Trigger.
- Set hoursOld to 48 to give a day whose run failed, or whose board was blocked, a second chance. Like any change to hoursOld, this starts a new search memory, so the next run bills every job it finds again; set it before your first run to avoid that. After that, jobs already delivered are dropped without billing, but they still use some of the maxResults slots.
- Track another role or city with a copy of the workflow set to a different hour. Each search keeps its own memory, so a job that both searches find is billed by each. The copies can share the Jobs tab, which still keeps one row per Job URL.
- Add Actor options to the JSON body of the Apify node. For example, "strictKeywordMatch": true drops postings that never mention your search words (LinkedIn adds loosely related titles), and "excludeCompanies": ["Example Staffing"] drops an employer. Rows these filters drop are never billed.
- Add columns from the Actor's other fields, such as job_url_direct (the employer's own apply link, on Indeed rows), company_url_direct (the company website) or salary_min_annual. Add each one to the Set node and to row 1 of the sheet, to the right of the existing columns.

## Additional info
- Limits:
  - "New" means not delivered before by this search. Each run reads only the top maxResults postings per board, in the board's own order, so on a busy search some new postings are never delivered.
  - The same job can arrive twice. Within one run, boards that list the same title and company share one row, but a later run can deliver the same role from another board under a different link. It is billed again and gets its own row.
  - The first run, and the first run after you change searchTerm or location (even the letter case), sites or hoursOld, delivers and bills every job it finds. A job that no delivering run has found for 90 days is forgotten.
  - Glassdoor sometimes answers HTTP 403 for a whole run. That board then delivers and bills nothing that day. When the run delivers jobs, its status message in Apify Console names it.
  - A run that returns no jobs writes nothing. That can be a day with nothing new, every board blocked, or a search memory the Actor could not read; the run's status message in Apify Console says which.
  - Jobs are billed and remembered once the Apify run delivers them, not when they reach the sheet. If the sheet write fails, later runs do not send those jobs again; export them soon from that run's dataset in Apify Console, because Apify deletes older run data after your plan's retention period.
  - Locations: LinkedIn also returns nearby places. For US cities, type City, ST (Austin, TX). The Actor knows 158 US cities in that form for Glassdoor; other places need a live lookup that can fail, and Glassdoor then searches a wider area. When the run delivers jobs, its status message mentions that. An empty location searches the whole country on Indeed and Glassdoor and anywhere on LinkedIn.
  - On Indeed, the hoursOld window uses the date Indeed first listed the job, while Posted shows the employer's own date, so an Indeed row can show an older date.
  - LinkedIn rows often have no salary. Remote is a keyword check of the title, description and location, so compare it with the Location column.
- The run is capped at 4 minutes (timeout=240) to stay inside the 5-minute limit of Apify's sync endpoint. Two test runs of the default search on a paid Apify plan took 124 and 151 seconds, most of it reading LinkedIn job pages. On a paid plan the Actor reads LinkedIn pages on two sessions; on the free plan it reads them one at a time, which is slower on average. In the 124-second run the second session switched off after two failed reads, so almost all of its pages were read one at a time too. If a board is still loading about a minute before the cap, the Actor stops waiting for it and delivers what the boards returned by then. When the run delivers jobs, its status message in Apify Console names the board it cut short. Lower maxResults if that happens often.
- Built and import-tested on n8n 2.4.8 (self-hosted).
- LinkedIn, Indeed, Glassdoor and Google Sheets are trademarks of their respective owners. This template and the Actor are not affiliated with, endorsed by, or sponsored by them.
- The Job Board Scraper Actor is built and maintained by the author of this template.
