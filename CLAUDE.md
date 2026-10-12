# Job Search Agent — context for Claude

This project was designed and built in a claude.ai conversation; this file carries
that context over. Read README.md for setup and usage.

## The goal
A personal job-search agent for an **Application Security individual-contributor role,
fully remote in the US**. Each run it:
1. Finds new postings on major job boards (`sources.py`): JSearch on RapidAPI
   (aggregates LinkedIn, Indeed, Glassdoor, ZipRecruiter via Google for Jobs) plus
   optional Adzuna. No scraping of sites whose terms forbid it.
2. Verifies each posting on the company's own careers site (`verifier.py`): a fast
   check of Greenhouse/Lever/Ashby public JSON boards first, then a Claude tool-use
   agent (tools: `check_ats_board`, `fetch_page`, `report`) when that misses.
3. Gets resume-tailoring suggestions from Claude (`tailor.py`): fit score, red flags
   against `candidate_requirements`, tweaks, missing keywords, gaps. Must never invent
   experience. Full notes go to `tailoring/*.md`.
4. Appends a row per job to the tracker (`tracker.py` for Excel and shared logic,
   `tracker_google.py` for Google Sheets via a gspread service account).

## Decisions already made
- Tracker is **Google Sheets** (`tracker: "google"` in config.yaml); Excel is the fallback.
- The user's "applied" tracking field is the **Date Applied** column (not "Posted",
  which would be confused with the posting dates). Rows turn green when it's filled.
- Existing rows are **never overwritten**; dedup uses the hidden `Key` column
  (normalized company|title). Don't break this — the user edits Date Applied,
  Status and My Notes by hand.
- `exclude_companies` matches normalized names (Acme LP = Acme L.P. = Acme).
- `exclude_title_keywords` are whole-word, punctuation-insensitive matches.
- Model is set in config.yaml (`claude-sonnet-5-5`).

## Status
- Tested in a sandbox with mocked APIs (filters, dedup, ATS verification, agent loop,
  both trackers, tailoring notes). **Not yet run against the live APIs.**
- Next step: user adds `.env` keys, Google service-account JSON, sheet URL and resume,
  then runs `python main.py --limit 3`. Expect to adjust JSearch field parsing or
  gspread calls if live responses differ from what was assumed.

## Conventions
- Secrets live in `.env` and `google-service-account.json`; never commit or print them.
- Keep the per-job save behavior so a crash mid-run loses nothing.
