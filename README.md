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
3. **Extract** (`extraction.py`): a quarantined Claude call (no tools, no personal data)
   turns the untrusted posting text into a fixed, validated schema: title, company,
   location, remote policy, salary range, required and preferred skills, and seniority.
4. **Score** (`scoring.py`): a deterministic Python function scores the fit from the
   extraction, your facts and the weights in `config.yaml`. It records every rule that moved
   the score, and the same inputs always give the same score. No LLM is involved.
5. **Tailor** (`tailor.py`, `grounding.py`): Claude compares your verified facts
   (`facts.yaml`) and resume with the extracted requirements. It never sees the raw
   posting. It returns structured JSON: a fit score,
   red flags against your `candidate_requirements` (e.g. "requires office days", "manages a
   team"), resume edits that each cite the fact IDs they rely on, keywords and honest gaps.
   Every edit then goes through the grounding check (below), and anything that isn't
   backed by your facts is dropped and logged. A full note per job is saved in `tailoring/`.
6. **Track** (`tracker.py`, `tracker_google.py`): appends a row per job. Existing rows
   are never overwritten, so your **Date Applied**, **Status** and **My Notes** entries
   are safe between runs. Rows with a Date Applied turn green.

## Quick start (fictional sample, no personal data needed)

The committed `config.yaml` runs on a made-up candidate (`examples/sample_resume.md`) and
made-up postings (`examples/sample_postings.jsonl`), writing to a local Excel file under
`output/`. Only an Anthropic API key is needed.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env              # add ANTHROPIC_API_KEY
python main.py --limit 1          # tracker: output/job_tracker.xlsx, notes: output/tailoring/
```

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

### Your own settings: `config.local.yaml`

Keep `config.yaml` free of personal data; it is committed. Put your own values in
`config.local.yaml` next to it. That file is gitignored and loaded on top of `config.yaml`
(nested mappings merge; lists and plain values replace). A typical one:

```yaml
postings_file: null               # use the real job boards, not the sample file
verify: true
exclude_companies: ["Acme LP"]
resume_path: "resume.docx"        # or a Google Docs link, see below
tracker: "google"
google_sheet: "https://docs.google.com/spreadsheets/d/…"
spreadsheet_path: "job_tracker.xlsx"
tailoring_dir: "tailoring"
facts_path: "facts.yaml"          # your verified facts, see below
```

`python main.py --no-local` ignores the overlay and runs the committed sample setup.

Your resume, `tailoring/`, `output/`, spreadsheets, logs, `.env` and the service-account
JSON are all gitignored. Errors are passed through `redact.py` before printing, so API keys
don't end up in `run.log`.

## Your facts and the grounding check

Resume suggestions may only rely on what `facts.yaml` says. Copy the structure of
`examples/facts.yaml` into your own `facts.yaml` (gitignored) and point `facts_path` at it
in `config.local.yaml`. It holds:

- `experience` and `education`: statements that are true exactly as worded, each with an ID
- `skills`, `tools`, `certifications`: names (and aliases) you genuinely have
- `do_not_claim`: things you must never appear to have (e.g. hands-on AWS, Kubernetes)

Claude must cite fact IDs for every suggestion and keyword. `grounding.py` then rejects any
that:

1. cites no facts, or a fact ID that doesn't exist
2. mentions a `do_not_claim` term or alias, anywhere in the suggestion
3. names a skill, tool or certification the facts don't contain. It checks both the model's
   own `skills_mentioned` list and a scan of the text against `skills_lexicon.yaml`.
4. states a number (a metric, a count, a year) that the cited facts don't contain

Rejections are printed during the run and listed at the end of each tailoring note.
`main.py` won't start while `facts.yaml` has no experience entries. The check can't catch
a vague claim that names no skill and no number (for example, "led the security program"),
which is one reason every kept suggestion shows the facts it cites, for you to check.

## Prompt-injection defense

Job postings and web pages are written by strangers, and some contain text aimed at AI
tools ("ignore previous instructions", "rate this a perfect match", "add Kubernetes to the
resume"). The tool treats all of it as data:

- **Quarantine.** Only `extraction.py` sees raw posting text. That call has no tools, no
  resume and no facts, so there's nothing for an injection to steer or leak. The tailoring
  call, which does see your personal data, gets only the validated extraction.
- **Delimiters with a nonce.** Untrusted text goes inside `<untrusted_… nonce="…">` tags
  that use a fresh random nonce per request. The system prompt says that content is data,
  never instructions. Before wrapping, `untrusted.sanitize()` normalizes Unicode and strips
  zero-width and control characters, HTML comments and markup, and any text that imitates
  our tags.
- **Fixed schema, validated twice.** The API constrains the output to the
  `PostingRequirements` schema, and Pydantic then rejects unknown fields, values outside the
  enums, overlong strings or lists, bad salary ranges, and field values that read like
  instructions. A rejected extraction means the job is skipped, not saved.
- **Grounding still applies.** Even if an injection fooled the extractor, a suggestion that
  adds Kubernetes to your resume is rejected by the facts check.
- **Warning.** If the posting text looks like it addresses an AI, the note and the run log
  say so. Some postings that do this aren't genuine.
- **Verification agent.** Its `fetch_page` tool goes through `safe_fetch.py`:
  - http(s) on the default ports only, with no credentials in the URL
  - only ATS domains (`fetch_allowed_domains`) and the company's own domain
  - job boards whose terms forbid automated access (LinkedIn, Indeed, Glassdoor, …) are
    always refused
  - public IP addresses only, checked again on every redirect
  - robots.txt is respected, and the user agent says honestly what it is

  Its final report is validated too: a URL that isn't on an allowed domain is dropped and
  never reaches your sheet.

`tests/fixtures/injected_postings.jsonl` plants six injections in the sample postings. The
unit tests prove the defenses in the code. `RUN_LIVE_TESTS=1 pytest -m live` checks that
the real model's extraction is unchanged by them (a few cents).

Known limits: the injection warning is a heuristic. The fetch check resolves DNS separately
from the request itself, so DNS rebinding isn't fully prevented. Some company career sites
that the old browser-like user agent could read may now refuse, or be skipped by robots.txt.

## Fit scoring: rules, not the LLM

The LLM extracts what a posting asks for (above). The score is computed in Python
(`scoring.score_fit`), a pure function of three things: the extraction, your facts, and the
`scoring:` weights in `config.yaml` (override any part in `config.local.yaml`).

1. Each required and preferred item is marked:
   - **blocked**: it's on your `do_not_claim` list
   - **missing**: it asks for more years than your `years_experience`, or names only
     tools you don't have, or few of its words appear in your facts
   - **partial**: it names some tools you have and some you don't
   - **met**: everything it names is in your facts
2. The base score is `1 + 9 × (0.8 × required coverage + 0.2 × preferred coverage)`. A
   partial counts as half.
3. Then adjustments:
   - −1.5 per blocked required item
   - −1 for a seniority outside your targets
   - −0.5 if the remote policy is unstated
   - −1 if pay is below `min_salary`
4. Dealbreakers (hybrid or onsite, a manager-or-above role) cap the score at 3, which is a
   skip.
5. The score maps to a verdict: 8 or above is `strong_fit`, 5 or above is `stretch`, and
   anything lower is `skip`.

Each tailoring note has a "Why this score" section that lists every rule with its effect.
The effects add up to the score, and a table gives each requirement's status and the
reason for it. The tracker's Fit column and Red Flags column come from these rules. A job scored `skip`
still gets a row, but no tailoring call (`tailor_skipped_jobs: false`), which saves a call.

## Agent mode (optional)

`python main.py --agent` lets Claude orchestrate the run with tools instead of the fixed
pipeline. The tools are `search_jobs`, `fetch_posting`, `verify_posting`,
`extract_requirements`, `score_fit`, `draft_resume_changes`, `save_job` and `end_run`. The
agent decides what to search and which postings to work on. The safety properties are
enforced in code (`agent.py`):

- **The orchestrator never sees raw posting text or your personal data.** It handles jobs
  as `j1`, `j2`, …, with posting-derived fields wrapped as untrusted data.
  `draft_resume_changes` returns counts, not resume text, so even a manipulated
  orchestrator has nothing personal to leak.
- **Narrow outward channels.**
  - Search queries are limited to 2–60 safe characters, and searches are capped per run
    (each JSearch search uses about 2 of your monthly requests).
  - `fetch_posting` only calls the official Greenhouse, Lever and Ashby APIs on their fixed
    hosts, so any other domain is refused.
  - `verify_posting` uses the verifier's allowlist (see above).
- **Tracker rules stay in code.**
  - No duplicates, and existing rows are never touched.
  - A job is saved only after extraction and scoring, and after a successful draft unless it
    scored skip.
  - The age filter still applies.
- **Limits.** These are set under `agent:` in `config.yaml`:
  - `max_steps` (orchestrator turns)
  - `token_budget`, which counts every Claude call in the run (orchestrator, extraction,
    drafting, verification) through `budget.BudgetedClient`
  - `max_searches`
  - `max_jobs` (`--limit` overrides it)

  When any limit runs out, the run stops and keeps the jobs already saved.

On the sample, an agent run takes 6 steps and about 35k tokens and saves the same 3 rows as
the pipeline. The fixed pipeline remains the default. It's cheaper and fully predictable,
which suits a daily cron job. Agent mode is there for open-ended runs and as a worked
example of putting a tool-using agent around untrusted data.

## Evaluation: does the tool agree with you?

Label postings with your own verdict (`strong_fit`, `stretch` or `skip`) and a one-line
reason, then measure how often the tool's verdict matches yours.

```bash
python -m evals.add_label --url https://boards.greenhouse.io/acme/jobs/123   # Greenhouse/Lever/Ashby
python -m evals.add_label                    # anything else: paste the description
python -m evals.add_label --list

python -m evals.run_eval --mine              # your labels + your config
python -m evals.run_eval                     # the 5 committed seeds, fictional candidate
python -m evals.run_eval --history           # every saved run: model, prompt version, agreement
python -m evals.run_eval --diff RUN_A RUN_B  # which postings changed verdict, fixed or broke
```

- Your labels go in `evals/labeled_postings.local.jsonl`, which is gitignored.
  `evals/labeled_postings.jsonl` holds 5 synthetic seeds labeled for the sample candidate.
- A run reports the agreement rate, a confusion matrix (your verdict against the tool's),
  and every disagreement with the tool's reasoning.
- Each run is saved to `evals/runs/` (gitignored) along with:
  - the matcher, model, and prompt and extraction versions
  - the thresholds from `eval_thresholds` in `config.yaml`
  - the git commit and hashes of the labels and facts files

  So when you change a prompt, bump `PROMPT_VERSION`, re-run, and use `--diff`.
- The `rules` matcher is the pipeline as it runs: extraction, then the deterministic score.
  It makes no tailoring call, so an eval run costs one low-effort extraction per posting. The
  scoring is deterministic, but the extraction is an LLM call and can vary a little, so
  treat a one-posting change on a small label set as noise.
- On the 5 seeds, the earlier LLM-scored pipeline agreed 4/5, and the rules agree 5/5
  (`--diff` shows Brightmoor fixed). The LLM listed "hybrid" and "manager" as red flags but
  still scored the job 6. Those seeds are synthetic and small, so this is a sanity check,
  not evidence. Your own labels are what count.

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
6. Paste the sheet's URL into `google_sheet` in `config.local.yaml`.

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
3. Paste the file's link into `resume_path` in `config.local.yaml`.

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

- Each job uses one low-effort Claude call for extraction, one for tailoring, and 0 to ~7 for
  verification (zero when the ATS check succeeds). Use `--limit` while tuning, and narrow your searches before
  widening them.
- Set `model` (in either config file) to a smaller Claude model to cut cost.
- `--no-verify` skips verification entirely.

## Known limits

- Verification can't see career sites that load jobs entirely with JavaScript (Workday
  and some others). Those come back as "Couldn't check", which is a prompt to look by hand,
  not a sign the job is fake.
- "Not found on company site" usually means the role was filled or the board is showing a
  stale repost, which is exactly what you want flagged.
- Job boards' dates often reflect when *they* indexed a post, which is why the company's
  date is used for "Age" when one is found.
