# Job Search Agent

Finds new postings that match your criteria, checks each one against the company's
own careers site, asks Claude for resume edits specific to that job, and logs it all
in a Google Sheet (or a local Excel file, if you set `tracker: "excel"`).

## How it works

1. **Find** (`sources.py`): runs each search in `config.yaml` through JSearch (which
   aggregates LinkedIn, Indeed, Glassdoor, ZipRecruiter and others via Google for Jobs)
   and optionally Adzuna. Results are filtered and de-duplicated by company + title, and
   anything already in your spreadsheet is skipped.
2. **Verify** (`verifier.py`): first a fast, free check of the company's Greenhouse,
   Lever or Ashby board. If that finds nothing, a Claude agent takes over with tools to
   look up ATS boards and fetch web pages, finds the company's own posting, and reports
   status, URL, the company's posted date and any differences.
3. **Tailor** (`tailor.py`): Claude compares your resume with the description and
   returns a fit score, red flags against your `candidate_requirements` (e.g. "requires
   office days", "manages a team"), concrete edits, missing keywords and honest gaps. A
   full note per job is saved in `tailoring/`.
4. **Track** (`tracker.py`, `tracker_google.py`): appends a row per job. Existing rows
   are never overwritten, so your **Date Applied**, **Status** and **My Notes** entries
   are safe between runs. Rows with a Date Applied turn green.

## Setup

```bash
cd job_agent
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env    # then add your keys
```

Keys you need:
- **Anthropic API key**: https://console.anthropic.com
- **JSearch**: subscribe on RapidAPI (has a free tier), copy your `X-RapidAPI-Key`
- **Adzuna** (optional): free at https://developer.adzuna.com

Put your resume next to `main.py` and set `resume_path` in `config.yaml`, along with your
searches and filters. To keep the resume in Google Drive instead, see "Resume in Google
Drive" below.

## Google Sheets setup (one time, about 10 minutes)

The script signs in to Google as a **service account**, a robot Google account that can
only touch sheets you explicitly share with it.

1. Go to https://console.cloud.google.com and create a project (any name).
2. In **APIs & Services → Library**, enable the **Google Sheets API** and the
   **Google Drive API**.
3. In **APIs & Services → Credentials**, choose **Create credentials → Service account**,
   give it a name, and finish (no roles needed).
4. Open the new service account, go to **Keys → Add key → Create new key → JSON**. Save the
   downloaded file in this folder as `google-service-account.json`. Treat it like a
   password and never commit it.
5. Create a blank Google Sheet in your Drive. Click **Share** and add the service account's
   email (it ends in `iam.gserviceaccount.com`, and is also in the JSON file as
   `client_email`) as an **Editor**.
6. Paste the sheet's URL into `google_sheet` in `config.yaml`.

On the first run the script adds a **Jobs** tab with headers, filters, a Status dropdown
and formatting. After that you can sort, filter and edit it from your phone or browser.
Avoid renaming the **Jobs** tab, and leave the hidden **Key** column alone; it's how the
script knows which jobs it has already added.

## Resume in Google Drive (optional)

`resume_path` can be a Google Drive or Google Docs link instead of a local file. Each run
then reads the current version, so edits you make in Drive are picked up automatically.

1. Finish the Google Sheets setup above (the same service account and the Google Drive
   API are used).
2. Open the resume in Drive, click **Share**, and add the service account's email as a
   **Viewer**.
3. Paste the file's link into `resume_path` in `config.yaml`.

A Google Doc, or a .docx, .pdf, .md or .txt file stored in Drive, all work.

## Run

```bash
python main.py --limit 3     # first test: just 3 jobs
python main.py               # full run
```

With the Excel option, close the spreadsheet before running or the save will fail. The
Google Sheet can stay open; new rows appear as they're added.

### Run it every morning
macOS/Linux, `crontab -e`:
```
0 7 * * 1-5 cd /path/to/job_agent && .venv/bin/python main.py >> run.log 2>&1
```
Windows: use Task Scheduler to run `.venv\Scripts\python.exe main.py` in this folder.

## Cost and tuning

- Each job uses one Claude call for tailoring, and 0 to ~7 for verification (zero when
  the ATS check succeeds). Use `--limit` while tuning, and narrow your searches before
  widening them.
- Set `model` in `config.yaml` to a smaller Claude model to cut cost.
- `--no-verify` skips verification entirely.

## Known limits

- Verification can't see career sites that load jobs entirely with JavaScript (Workday
  and some others). Those come back as "Couldn't check", which is a prompt to look by hand,
  not a sign the job is fake.
- "Not found on company site" usually means the role was filled or the board is showing a
  stale repost, which is exactly what you want flagged.
- Job boards' dates often reflect when *they* indexed a post, which is why the company's
  date is used for "Age" when one is found.
