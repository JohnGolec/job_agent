# Job Search Agent — context for Claude

A personal job-search agent for an **Application Security individual-contributor role, fully
remote in the US**, built on the Claude API, and a portfolio project for AI-focused security
engineering. README.md covers usage and the design decisions; this file covers what to keep
in mind when changing the code. Personal context (real exclusions, the user's own data and
to-dos) lives in the gitignored CLAUDE.local.md.

## Pipeline (`main.py`, the default)
1. **Find** (`sources.py`): JSearch on RapidAPI (LinkedIn, Indeed, Glassdoor, ZipRecruiter
   via Google for Jobs) plus optional Adzuna, or a JSON Lines `postings_file` (the sample).
   Filters and dedup by normalized company|title. No scraping of sites whose terms forbid it.
   `watchlist.py` also searches `watch_companies` boards (Greenhouse/Lever/Ashby public APIs)
   directly; those jobs come pre-verified, win the dedup, and can have `watch_max_age_days`.
   With `country: us` it drops roles located only abroad (remote roles abroad would otherwise
   score as remote).
   Pipeline only, not `--agent`.
2. **Verify** (`verifier.py`): the Greenhouse/Lever/Ashby public JSON boards first, then a
   Claude tool-use agent (`check_ats_board`, `fetch_page`, `report`) when that misses.
3. **Extract** (`extraction.py`): quarantined Claude call to the strict `PostingRequirements`.
4. **Score** (`scoring.py`): deterministic rules give the fit, verdict and red flags.
5. **Tailor** (`tailor.py` + `grounding.py`): grounded resume suggestions; skipped for jobs
   scored skip. Notes go to `tailoring/*.md`.
6. **Track** (`tracker.py` Excel and shared logic, `tracker_google.py` Google Sheets).

`main.py --agent` runs the same steps as tools under a Claude orchestrator (`agent.py`).

## Invariants: don't break these
- **Spreadsheet output stays inert.** Only http(s) URLs become links (`tracker.safe_link`);
  formula-like text is stored as text in both backends.
- **Tracker is append-only.** Existing rows are never overwritten, and dedup uses the hidden
  `Key` column. The user edits Date Applied (their "applied" field; rows turn green), Status
  and My Notes by hand. A saved row is never redone unless the user deletes it, so never save
  a job whose extraction or tailoring failed. Keep the per-job save, so a crash loses nothing.
  Column order is positional: adding a column misaligns the existing sheet.
- **No personal data in committed files.** Committed `config.yaml` runs the fictional sample
  in `examples/`. Real settings go in gitignored `config.local.yaml`, deep-merged on top by
  `settings.load_config`. `facts.yaml`, `CLAUDE.local.md`, `tailoring/`, `output/`, `logs/`,
  `.cache/`, `evals/runs/` and `evals/labeled_postings.local.jsonl` are gitignored.
  `tests/test_settings.py` guards config.yaml.
- **Raw posting text reaches only the extraction call.** `extraction.extract_requirements`
  has no tools and no personal data. Tailoring and the agent orchestrator get only the
  validated `PostingRequirements`, wrapped with a nonce (`untrusted.wrap`), never
  `job.description`.
- **The agent orchestrator never sees facts, resume text or suggestions.** Tools return
  handles, counts and wrapped data. `tracker.add` happens only in `save_job`, behind code checks.
- **Suggestions must be grounded.** `grounding.Grounder` fails closed. Don't loosen it to
  make more suggestions pass.
- **Scoring stays a pure function** of extraction, facts and weights. Its rule effects must
  sum to the score. The LLM doesn't score.
- **All web access from model-chosen URLs goes through `safe_fetch.SafeFetcher`**
  (allowlist, blocked job boards, public IPs per redirect hop, robots.txt, honest UA). The
  agent's `fetch_posting` uses only the fixed ATS API hosts (`ats.py`).
- **Secrets** live in `.env` and `google-service-account.json`; never commit or print them.
  Pass exception text through `redact.redact()` before printing. Never put credentials into
  cache keys or logs.

## Design decisions
- **Structured outputs everywhere.** Extraction and tailoring use `client.messages.parse` with
  Pydantic models. Pydantic re-validates; out-of-schema output raises, and the job is skipped.
- **Grounding.** Every suggestion and keyword cites fact IDs from `facts_path`. Rejected:
  uncited, unknown ID, do_not_claim (anywhere in the suggestion), a skill not in the facts
  (declared or found via `skills_lexicon.yaml`), a number not in the cited facts. A job whose
  suggestions were all rejected is still saved, and its Resume Tweaks cell says so.
  `main.py` exits while the facts file has no experience entries.
- **Scoring.** Weights are under `scoring:` in config.yaml, and the user overrides them in
  config.local.yaml. Dealbreakers (hybrid/onsite, manager and above) cap the score at 3.
  Generic soft-skill requirements that name no skill or tool are marked `ignored` and left
  out of coverage (`ignore_generic`, `generic_phrases`).
  `seniority: manager` means direct reports, whatever the title. `facts.years_experience`
  drives "N+ years" checks. Jobs scored skip get a row but no tailoring call
  (`tailor_skipped_jobs: false`, the user's choice).
- **Prompt versions.** Bump `tailor.PROMPT_VERSION`, `extraction.EXTRACTION_VERSION` or
  `agent.AGENT_PROMPT_VERSION` whenever that prompt changes; eval runs and the usage log
  record them.
- **Evals** (`evals/`). `add_label` and `run_eval` (matcher `rules`; `--history`, `--diff`).
  Committed seeds are synthetic, for the sample candidate; the user's labels are
  `evals/labeled_postings.local.jsonl` (`--mine`). Seeds: the old LLM fit score got 4/5, the
  rules 5/5. The seeds were in view while the rules were written, so real labels are the
  real test.
- **Agent mode** is opt-in. Limits (`max_steps`, `token_budget`, `max_searches`, `max_jobs`)
  are under `agent:`. The token budget covers every Claude call in the run through
  `budget.BudgetedClient`. The fixed pipeline stays the default for daily runs.
- **Cost and caching.** Every Claude call goes through `BudgetedClient`, which prints
  per-job and per-run tokens and estimated cost (`pricing:` in config) and appends to
  `logs/usage.jsonl`. `cache.py` caches search, ATS posting and ATS board JSON in `.cache/`.
- **Model** is set in config.yaml (`claude-sonnet-5-5`). Haiku 5.5 was considered and
  rejected for now: the saving is a few dollars a month, and tailoring quality matters most.
  Extraction runs at `effort: low`.

## Learned from live runs
- **JSearch** lives at `/search-v2`, and the job list is nested under `data.jobs`. The old
  `/search` path returns 404. The free plan is 200 requests a month; each search uses 2
  requests at `max_results_per_query: 20`, so a full run (7 searches) costs about 14. v2
  appears to ignore `remote_jobs_only`, so the local `remote_only` filter applies. City and state are often
  empty, so location falls back to `job_location`.
- **Adzuna** descriptions are truncated to about 500 characters, and its remote flag is just a
  keyword match. Its salary sometimes has min = max, probably an estimate.
- **Claude output caps.** Sonnet 5.5 thinks by default, and thinking counts against
  `max_tokens`. At 1500, every tailoring reply was all thinking and no text. The caps are now
  16000 for tailoring, 8000 for extraction and for each verification step. No parsed output
  raises, and main.py's per-job `except` then skips the job without saving it.
- **Output buffering.** main.py line-buffers stdout so progress shows when piped. The user
  sometimes runs `python main.py --limit 3 2>&1 | tee run.log` (`run.log` is gitignored), so
  read `run.log` when asked to review a run. `logs/usage.jsonl` also records every run.
- Many career sites render jobs with JavaScript, so "Couldn't check" is common.
- **Watched boards.** Companies keep roles listed for months (Anthropic's security roles had a
  median age of 86 days), so `max_age_days: 21` drops most of them; `watch_max_age_days` is
  separate for that reason. The broad `security` search matches GRC, sales, legal and
  physical-security titles, so the user narrows watched boards with `watch_title_keywords`
  and excludes `grc`, `sales`, `compliance` and `physical` by title. Most big employers
  (Microsoft, Google, Amazon, CrowdStrike, defense contractors) aren't on these ATSs.
- A real one-job run costs about $0.04 (extraction, tailoring and verification calls).

## Status (as of 2026-12-04)
- `main` holds the seven hardening stages (each committed after the user's review) and the
  follow-ups since, including the watched-company source. The real pipeline was confirmed
  end to end against the live APIs after the stages.
- Checks: 205 tests (coverage 77%, floor 70%), ruff, mypy and pip-audit, all clean and run in
  CI (`.github/workflows/ci.yml`: read-only, no secrets, actions pinned to SHAs).
- THREAT_MODEL.md lists every threat with its mitigation and test; update it when a control
  changes. `examples/sample_output/` holds a generated sample run, plus a guardrail demo built
  from the test fixture; regenerate both if note formats change.
- Open ideas, not done:
  - narrow the gspread scopes to `spreadsheets` (THREAT_MODEL T17)
  - a lockfile for reproducible installs (THREAT_MODEL T16)
  - `max_results_per_query: 10` to halve JSearch usage
  - caching extractions by description hash, to make eval re-runs cheaper
  - excluding companies that repost endlessly and never verify

## Conventions
- Ask before adding a dependency, deleting files, or changing behavior the user relies on.
  The user reviews changes before they're committed; commit or push only when asked.
- Before committing: `.venv/bin/python -m pytest -q --cov && .venv/bin/ruff check . && .venv/bin/mypy`.
- `.env.example` was shipped read-only; `chmod u+w` before editing it.
