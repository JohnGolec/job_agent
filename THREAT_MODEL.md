# Threat model

What this tool protects, who and what it treats as untrusted, the threats that follow, how
each is mitigated in the code, and what risk remains. File references point at the
implementation; test references show where each control is verified.

## System in one paragraph

A single user runs the tool on their own machine (by hand or from cron). It pulls job
postings from third-party job-board APIs, checks them against company ATS APIs and careers
pages, and sends text to the Claude API for extraction and for drafting resume edits. A
local rule engine scores the fit, and the results are appended to the user's Google Sheet
(or a local Excel file). An optional agent mode lets Claude choose which of these tools to
call. See README.md → Architecture for the diagram.

## Assets

| Asset | Where it lives | Why it matters |
|---|---|---|
| Personal data: resume, verified facts, job-search preferences, labels | `facts.yaml`, Drive resume, `config.local.yaml`, `evals/*.local.jsonl` (all gitignored) | Confidential; leakage reveals the user's job search and history |
| Credentials: Anthropic, RapidAPI and Adzuna keys; Google service-account key | `.env`, `google-service-account.json` (gitignored) | Spend, quota, and access to the user's sheet and resume |
| Integrity of resume suggestions | `tailoring/*.md`, tracker | Invented claims on a resume are a real-world harm to the user |
| Integrity of the tracker | Google Sheet / Excel | The user's own edits (Date Applied, Status, Notes) must never be lost |
| The user's machine and network | Wherever the tool runs | Model-chosen URLs must not reach internal services |
| Spend and quota | Anthropic billing, JSearch's 200 requests/month | Runaway loops cost money |

## Trust boundaries

```
 UNTRUSTED                                   │  TRUSTED (local)
                                             │
 Job-board data (titles, descriptions, URLs) │  Code, config.yaml / config.local.yaml
 Company careers pages and ATS responses     │  facts.yaml, resume
 Everything an LLM returns  ─────────────────┼─▶ validated by Pydantic / code before use
                                             │
 Claude API: trusted to process the data sent to it (resume and facts in the tailoring call);
 its outputs are still validated like any untrusted input.
```

Rule of thumb in the code: posting-derived text is data, never instructions; model output
is a proposal, never a decision. Code decides what is saved, fetched or scored.

## Adversaries and failure sources

1. **Malicious posting author.** Anyone can publish a posting through a job board, so they
   control the title, the description and the apply link. Goals: steer the model, inflate a
   score, plant claims, plant links, exfiltrate data.
2. **Malicious or compromised website.** A careers page or redirect target the verifier
   visits. Goals: SSRF into the local network or cloud metadata, prompt injection through
   page text.
3. **Ghost or scam postings.** These reach the user through legitimate boards.
4. **Model error.** Not adversarial, but the same symptoms: hallucinated experience,
   malformed output, a misread posting.
5. **Supply chain.** Python dependencies and GitHub Actions.
6. **The owner's own mistakes.** Committing secrets or personal data, or leaking keys into
   logs.

## Threats and mitigations

| # | Threat | Mitigations | Verified by | Residual risk |
|---|---|---|---|---|
| T1 | **Prompt injection in a posting steers resume suggestions** ("add Kubernetes to the resume") | Raw posting text reaches only the quarantined extraction call (`extraction.py`: no tools, no personal data). Tailoring sees only the validated `PostingRequirements`, nonce-wrapped (`untrusted.py`). The grounding check rejects anything not in `facts.yaml` (`grounding.py`). | `test_injection_pipeline.py`, `test_grounding.py`, live `test_injection_live.py` | An injection could bias which *true* facts are emphasized |
| T2 | **Injection manipulates the fit score** ("rate this a perfect match") | The LLM doesn't score. `scoring.py` is a pure function of enum- and length-constrained fields. Instruction-like field values are rejected (`STRONG_SIGNALS`). | `test_scoring.py`, `test_extraction.py`, `test_injection_pipeline.py` | A fooled extractor could add or drop a *plausible* requirement; the live test checks the categorical fields |
| T3 | **Injection exfiltrates personal data** | No call that sees raw posting text has personal data or tools. The tailoring call has no tools. The agent orchestrator never sees facts, resume text or suggestions (counts only). Agent search queries are restricted to 2–60 safe characters and capped per run. | `test_agent.py` (asserts no posting text, facts or resume in the orchestrator's context) | Personal data does go to the Claude API in the tailoring call, by design |
| T4 | **Spoofed delimiters or hidden text** (fake closing tags, HTML comments, zero-width characters, bidi overrides) | Random per-request nonce on the tags. `sanitize()` does NFKC normalization, strips control and format characters and HTML comments/markup, and neutralizes tag imitations before HTML parsing. | `test_untrusted.py`, `test_extraction.py` | The heuristic injection *warning* can miss novel phrasing; it's informational, not a control |
| T5 | **SSRF through the verifier's `fetch_page`** (model-chosen or redirected URLs to `localhost`, RFC 1918 addresses, `169.254.169.254`) | `safe_fetch.py`: http(s) on the default ports only, no URL credentials, domain allowlist (ATS hosts plus the company's own domain), every resolved IP must be public, checks repeated on every redirect hop, response size cap. | `test_safe_fetch.py`, `test_verifier.py` | **DNS rebinding:** the check and the request resolve DNS separately. Acceptable for a laptop; would need IP pinning for a server |
| T6 | **Malicious links planted in the tracker** (phishing apply links, `javascript:`/`file:` URLs) | The verifier agent's reported URL must pass the same allowlist (`apply_report`). Watched-board postings are fetched only through the fixed ATS URL patterns (`watchlist.py` → `ats.fetch_posting`), so a malformed id from the API is refused, and a listed link that isn't `https://` is replaced by the ATS link. Only http(s) links become clickable (`tracker.safe_link`). | `test_verifier.py`, `test_tracker.py` | An `https://` apply link from a job board is shown as-is; it comes from the board's API, not the model |
| T7 | **Spreadsheet formula injection** (a title like `=HYPERLINK(...)`) | Google: values starting with `= + - @` are prefixed with `'`, and link text is quote-escaped. Excel: strings starting with `=` are forced to text. | `test_tracker.py` | — |
| T8 | **Invented experience from model error** | Structured outputs plus Pydantic. Every suggestion cites fact IDs. Rejected: unknown IDs, `do_not_claim` terms, skills not in the facts (declared or lexicon-detected), numbers not in the cited facts. Fails closed; every rejection is logged. | `test_grounding.py`, `test_tailor.py` (mocked reply that invents experience) | **Vague claims** that name no skill and no number get only the citation check; the user reviews the fact IDs shown with each edit |
| T9 | **Malformed or out-of-schema model output** | `messages.parse` against strict Pydantic models (`extra="forbid"`, enums, length limits). A failure skips the job, which is never saved half-done. | `test_extraction.py`, `test_tailor.py` | — |
| T10 | **Secret leakage** in logs, errors, git or the cache | Keys only in `.env`. `redact()` on all printed exception text. The Adzuna key is kept out of exception messages entirely. Credentials are excluded from cache keys and contents. `.gitignore` plus a test that committed config holds no personal data. Git history scanned and rewritten once. | `test_redact.py`, `test_sources.py`, `test_cache.py`, `test_settings.py` | The service-account JSON is a long-lived key on disk |
| T11 | **Personal data committed to a public repo** | Config split (`config.yaml` holds the fictional sample; `config.local.yaml` is gitignored). Facts, labels, notes, outputs, logs and caches are gitignored. Personal Claude context lives in `CLAUDE.local.md`. | `test_settings.py` | Depends on the owner continuing to use the overlay |
| T12 | **Runaway cost or quota exhaustion** (agent loops, re-runs) | Agent: `max_steps`, `max_searches`, `max_jobs`, and a token budget enforced on *every* Claude call, including calls inside tools (`budget.BudgetedClient`). On-disk cache for searches and ATS responses. Per-run cost logging. | `test_agent.py`, `test_budget.py`, `test_cache.py` | A call that starts under budget can finish over it (bounded by `max_tokens`) |
| T13 | **Agent tool misuse** (saving junk, skipping steps, touching existing rows) | Order and invariants enforced in code: extract → score → draft (unless skip) → save; dedup; append-only tracker; age filter; only allowlisted tools are dispatchable. | `test_agent.py` | — |
| T14 | **Terms-of-service violations or aggressive scraping** | Official APIs only (JSearch, Adzuna, Greenhouse/Lever/Ashby). Watched-company boards are listed with one cached request each, and only matching postings are fetched. LinkedIn, Indeed, Glassdoor and others are blocked even if allowlisted. robots.txt is honored, the user agent is honest, responses are cached. | `test_safe_fetch.py`, `test_agent.py` | — |
| T15 | **Ghost or scam postings** | Verification on the company's own ATS or careers site, with "Not found" and "Couldn't check" flagged in the sheet. Postings that address AI tools get a warning in the note. | `test_verifier.py`, `test_untrusted.py` | JavaScript-rendered career sites can't be checked |
| T16 | **Vulnerable dependencies or a tampered CI** | `pip-audit` in CI (5 vulnerable packages were upgraded when it was added). CI has read-only permissions and no secrets, and actions are pinned to commit SHAs. | CI | Requirements use version floors, not a full lockfile |
| T17 | **Over-broad Google access** | Resume reads use `drive.readonly`. The service account sees only files explicitly shared with it. | — | The tracker uses gspread's default scopes, which include full Drive. Narrowing to `spreadsheets` is a recommended follow-up |

## Out of scope and assumptions

- The local machine, its user account and the Python environment are trusted.
- Anthropic, Google, RapidAPI and Adzuna are trusted to handle the data sent to them under
  their terms. The resume and facts go to the Claude API in the tailoring call.
- A shared or multi-user deployment would need: DNS-pinned fetching, a secrets manager instead
  of `.env`, narrower Google scopes, per-user data isolation, and audit logging.

## Residual risks, ranked

1. **Vague invented claims** that pass the citation check (T8). The user is the final reviewer;
   every kept edit lists the fact IDs it relies on.
2. **Extraction bias from a well-crafted injection** (T1, T2). The worst case is a plausible
   requirement added or dropped. It can't add claims to the resume or move the score outside
   the rules, and the live test tracks the categorical fields.
3. **DNS rebinding** in the verifier fetch (T5).
4. **Over-broad gspread scopes** (T17).
5. **No lockfile** (T16).
