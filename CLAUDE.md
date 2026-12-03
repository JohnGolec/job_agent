# Job Search Agent — context for Claude

This project was designed and built in a claude.ai conversation and then brought up
against the live APIs in Claude Code. Read README.md for setup and usage.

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
- **Config split**: committed `config.yaml` runs the fictional sample in `examples/`
  (`postings_file`, Excel tracker under `output/`, `verify: false`). The user's real settings
  (resume link, sheet URL, exclusions, `postings_file: null`) live in gitignored
  `config.local.yaml`, deep-merged on top by `settings.load_config`. Never put personal data
  in config.yaml; `tests/test_settings.py` guards this.
- Tracker is **Google Sheets** (`tracker: "google"`, set in config.local.yaml); Excel is the fallback.
- The resume is read from **Google Drive**: `resume_path` is a Google Docs link, fetched
  each run with the same service account (read-only Drive scope). Local files still work.
- The user's "applied" tracking field is the **Date Applied** column (not "Posted",
  which would be confused with the posting dates). Rows turn green when it's filled.
- Existing rows are **never overwritten**; dedup uses the hidden `Key` column
  (normalized company|title). Don't break this — the user edits Date Applied,
  Status and My Notes by hand. Consequence: a row saved with bad data is never redone
  unless the user deletes it, so don't save a job whose tailoring failed.
- `exclude_companies` matches normalized names (Acme LP = Acme L.P. = Acme). The user's
  real exclusions are personal (see CLAUDE.local.md) and stay out of committed files.
- `exclude_title_keywords` are whole-word, punctuation-insensitive matches.
- **Grounding guardrail** (Stage 2): tailoring uses `client.messages.parse` with the
  `grounding.TailoringOutput` Pydantic schema (structured outputs, not regex-extracted JSON).
  Every suggestion and keyword cites fact IDs from `facts_path`. `grounding.Grounder` rejects
  uncited, unknown-ID, do_not_claim, unbacked-skill and unbacked-number suggestions, and it
  fails closed. The user's own `facts.yaml` is gitignored. main.py exits while it has no
  experience entries; the starter in the repo has only do_not_claim (AWS, Kubernetes, bug
  bounty). A job whose suggestions were all rejected is still saved, and its Resume Tweaks
  cell says so. Bump `tailor.PROMPT_VERSION` whenever the tailoring prompt changes.
- **Prompt-injection defense** (Stage 3): only `extraction.extract_requirements` sees raw
  posting text (no tools, no personal data, effort low). It returns `PostingRequirements`
  (strict Pydantic). Tailoring gets only that object, wrapped with a nonce, never
  `job.description`; keep it that way. `untrusted.py` sanitizes, wraps and flags text.
  The verifier fetches only through `safe_fetch.SafeFetcher` (allowlist in config, blocked
  job boards, public IPs, robots.txt, honest UA), and `apply_report` drops off-allowlist
  URLs. `seniority: manager` means direct reports whatever the title.
- Live tests are opt-in: `RUN_LIVE_TESTS=1 .venv/bin/python -m pytest -m live`.
- **Eval harness** (Stage 4, `evals/`): `add_label` (Greenhouse/Lever/Ashby URLs via their
  public APIs, or a pasted description) and `run_eval` (agreement, confusion matrix,
  disagreements). Runs are saved in `evals/runs/` (gitignored) with model, prompt and
  extraction versions and the git commit; see `--history` and `--diff`. The user's labels
  are `evals/labeled_postings.local.jsonl` (gitignored, run with `--mine`); the committed
  seeds are synthetic, for the sample candidate. Matchers register in
  `evals/matchers.MATCHERS`. Baseline on 2026-12-03: `llm` matcher, 4/5 on the seeds; the
  miss is Brightmoor (hybrid + manager), where the LLM listed both red flags but scored 6
  (stretch) instead of skip.
- **Deterministic scoring** (Stage 5): `scoring.score_fit(reqs, facts, cfg["scoring"])` is
  pure and fully explained by `ScoreResult.rules`, whose effects sum to the score. Weights
  live under `scoring:` in config.yaml. Fit (1-10), verdict and Red Flags come from it; the
  tailoring LLM no longer returns `fit_score` or `red_flags` (`tailor-v4-no-score`).
  `facts.years_experience` drives "N+ years" checks. Jobs scored skip get a row but no
  tailoring call (`tailor.tailor_or_skip`, `tailor_skipped_jobs: false`), as the user chose. The eval matcher is now `rules` (the
  `llm` matcher was removed; its saved run stays for `--diff`). Seeds: rules 5/5 vs llm
  4/5. The seeds are synthetic and were in view while writing the rules, so the user's
  real labels are the real test.
- Model is set in config.yaml (`claude-sonnet-5-5`). Haiku 5.5 was considered and
  rejected for now: the saving is a few dollars a month and tailoring quality matters most.

## Learned from live runs
- **JSearch** lives at `/search-v2`, and the job list is nested under `data.jobs`. The old
  `/search` path returns 404. The free plan is 200 requests/month; each search uses
  2 requests at `max_results_per_query: 20`, so a run costs about 10. v2 appears to
  ignore `remote_jobs_only`; the local `remote_only` filter still applies. City and state
  are often empty, so location falls back to `job_location`.
- **Adzuna** descriptions are truncated to about 500 characters, and its remote flag is
  just a keyword match. Its salary sometimes has min = max, probably an estimate.
- **Claude output caps**: Sonnet 5.5 thinks by default and thinking counts against
  `max_tokens`. At 1500 every tailoring reply was all thinking and no text. The caps are now
  16000 (tailoring) and 8000 (each verification step). `suggest_tweaks` raises when no
  JSON comes back, and main.py's per-job `except` then skips the job without saving it.
- **Output buffering**: main.py line-buffers stdout so progress shows when piped. The user
  runs `python main.py --limit 3 2>&1 | tee run.log` (`run.log` is gitignored); read
  `run.log` when asked to review a run.
- Many career sites render jobs with JavaScript, so "Couldn't check" is common.
- A `--limit 3` run takes about 3 minutes and costs a few cents per job.

## Status (as of 2026-10-13)
- Working end to end against the live APIs: JSearch + Adzuna → verification → tailoring
  → Google Sheet.
- The resume in Google Drive was still mostly template placeholders, which dominates
  every tailoring note and holds fit scores down. Filling it in is the user's next step.
- Four sheet rows saved before the tailoring fix have no suggestions; the user was asked
  to delete them so they get redone.
- Open ideas, not done: tighten the tailoring prompt so `red_flags` lists only real
  conflicts (it sometimes lists "no conflict" items); consider excluding Bright Vision
  Technologies (repeat posts, never verifiable); consider `max_results_per_query: 10`
  to halve JSearch usage.

- **Agent mode** (Stage 6, opt-in `main.py --agent`, `agent.py`): a manual tool-use loop
  over search_jobs, fetch_posting (official ATS APIs only, via `ats.py`), verify_posting,
  extract_requirements, score_fit, draft_resume_changes, save_job and end_run. The
  orchestrator gets job handles and wrapped, validated data only: never `job.description`,
  facts or resume text. Keep it that way. Limits are under `agent:` in config. The token
  budget is enforced on every call by `budget.BudgetedClient`. `tracker.add` happens only in
  `save_job`, behind code checks. The fixed pipeline stays the default (the user's daily
  runs). Sample run: 6 steps, about 35k tokens, same 3 rows as the pipeline.

- **Engineering quality** (Stage 7): `requirements-dev.txt` (pytest, pytest-cov, ruff, mypy,
  pip-audit). Coverage is configured in pyproject.toml: app code only, `fail_under = 70`, and
  it was 74% when set. The gaps are main.py, tracker_google.py, the Excel tracker, the
  verifier quick check and resume loading.
  ruff and mypy config are in pyproject.toml. CI is `.github/workflows/ci.yml` (read-only,
  no secrets, actions pinned to SHAs). `cache.py` caches search, ATS posting and ATS board
  JSON in `.cache/`; keys never enter cache keys. Every Claude call goes through
  `budget.BudgetedClient`, which gives per-job and per-run token and cost lines plus
  `logs/usage.jsonl`; prices are under `pricing:` in config. pypdf has a `>=6.21.4` floor
  (pip-audit).

## Conventions
- Secrets live in `.env` and `google-service-account.json`; never commit or print them.
  Pass exception text through `redact.redact()` before printing it.
- Portfolio-hardening work happens in stages on branch `portfolio-hardening`; the user
  approves each stage before the next starts and before it is committed.
- Before committing: `.venv/bin/python -m pytest -q && .venv/bin/ruff check . && .venv/bin/mypy`.
- Keep the per-job save behavior so a crash mid-run loses nothing.
- Several source files were shipped read-only; `chmod u+w` before editing.
